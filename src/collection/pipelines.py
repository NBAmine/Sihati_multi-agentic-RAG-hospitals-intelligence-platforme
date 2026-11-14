import asyncio
import hashlib
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import urlsplit

import scrapy
from scrapy.pipelines.files import FilesPipeline, FSFilesStore

from src.collection.repository import (
    find_matching_download_paths,
    record_download_event,
)


class LocalDocumentStore(FSFilesStore):
    def persist_file(self, path, buf, info, meta=None, headers=None):
        """Replace the path so refreshing a file leaves its other hard links intact."""
        destination = Path(self.basedir) / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as staging_dir:
            staged = Path(staging_dir) / "download"
            staged.write_bytes(buf.getbuffer())
            staged.replace(destination)


class DocumentFilesPipeline(FilesPipeline):
    STORE_SCHEMES = {
        **FilesPipeline.STORE_SCHEMES,
        "": LocalDocumentStore,
        "file": LocalDocumentStore,
    }
    _dedup_lock = Lock()

    def get_media_requests(self, item, info):
        for file_url in item["file_urls"]:
            yield scrapy.Request(
                file_url,
                meta={
                    "document_url": file_url,
                    "download_maxsize": item["max_bytes"],
                },
                headers={"Referer": item["source_page"]},
            )

    async def media_downloaded(self, response, request, info, *, item=None):
        # Preserve the status before Scrapy converts HTTP errors to file exceptions.
        request.meta["document_http_status"] = response.status
        return await super().media_downloaded(response, request, info, item=item)

    async def _process_request(self, request, info, item):
        try:
            result = await super()._process_request(request, info, item)
        except Exception as failure:
            status = request.meta.get("document_http_status")
            cause = failure.__context__ or failure
            error = f"HTTP {status}" if status and status != 200 else str(cause).strip()
            await self._record_event(
                request,
                info,
                item,
                outcome="failed",
                error=error or type(cause).__name__,
            )
            raise

        outcome = "skipped_existing" if result["status"] == "uptodate" else "downloaded"
        await self._record_event(
            request, info, item, outcome=outcome, local_path=result["path"]
        )
        return result

    async def _record_event(self, request, info, item, **outcome_details):
        spider = info.spider
        if spider.run_id is None:
            return

        local_path = outcome_details.get("local_path")
        if local_path and isinstance(self.store, FSFilesStore):
            path = Path(self.store.basedir) / local_path
            try:
                content_sha256, size_bytes = await asyncio.to_thread(
                    self._file_metadata, path
                )
            except OSError as error:
                spider.logger.warning(
                    "Could not read metadata for %s: %s", local_path, error
                )
            else:
                outcome_details.update(
                    content_sha256=content_sha256, size_bytes=size_bytes
                )

        event = {
            "run_id": spider.run_id,
            "url": request.meta["document_url"],
            "source_page": item["source_page"],
            "title": item.get("title"),
            "http_status": request.meta.get("document_http_status"),
            **outcome_details,
        }
        try:
            if event["outcome"] == "downloaded" and event.get("content_sha256"):
                await asyncio.to_thread(self._record_new_download, event, spider.logger)
            else:
                await asyncio.to_thread(record_download_event, **event)
        except Exception as error:
            spider.logger.warning(
                "Could not record Supabase download event for %s: %s",
                request.url,
                error,
            )

    def _record_new_download(self, event, logger):
        # Both spiders share the lock so the next lookup sees the preceding insert.
        with self._dedup_lock:
            try:
                if self._reuse_matching_file(
                    event["local_path"], event["content_sha256"], event["size_bytes"]
                ):
                    event["outcome"] = "duplicate_content"
            except Exception as error:
                logger.warning(
                    "Could not reuse a matching file for %s: %s", event["url"], error
                )

            record_download_event(**event)

    def _reuse_matching_file(
        self, local_path: str, content_sha256: str, size_bytes: int
    ) -> bool:
        """Check for a previously downloaded file with the same content hash and size, and hardlink it to the new path if found."""
        root = Path(self.store.basedir).resolve()
        destination = root / local_path
        if not destination.parent.resolve().is_relative_to(root):
            return False

        for previous_path in find_matching_download_paths(content_sha256, local_path):
            if Path(previous_path).is_absolute():
                continue
            try:
                candidate = (root / previous_path).resolve(strict=True)
                if (
                    candidate == destination
                    or not candidate.is_relative_to(root)
                    or not candidate.is_file()
                ):
                    continue
                with TemporaryDirectory(dir=destination.parent) as staging_dir:
                    staged = Path(staging_dir) / "duplicate"
                    staged.hardlink_to(candidate)
                    if self._file_metadata(staged) != (content_sha256, size_bytes):
                        continue
                    staged.replace(destination)
            except OSError:
                continue
            return True
        return False

    @staticmethod
    def _file_metadata(path: Path) -> tuple[str, int]:
        """Hash the file and count its bytes in one pass."""
        digest = hashlib.sha256()
        size_bytes = 0
        with path.open("rb") as file:
            while chunk := file.read(1024 * 1024):
                digest.update(chunk)
                size_bytes += len(chunk)
        return digest.hexdigest(), size_bytes

    def file_path(self, request, response=None, info=None, *, item=None):
        source = item["source"]

        extension = PurePosixPath(urlsplit(request.url).path).suffix.lower()
        pure_extension = extension.removeprefix(".")

        identifier = hashlib.sha256(request.url.encode()).hexdigest()
        filename = f"{identifier}{extension}"

        folder = pure_extension or "unknown"

        return f"{source}/{folder}/{filename}"
