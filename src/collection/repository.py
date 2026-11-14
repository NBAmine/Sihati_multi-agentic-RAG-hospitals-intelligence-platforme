"""Store crawl runs and download events in Supabase."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Literal

from src.core.supabase import get_supabase_client


def start_run(spider: str) -> str:
    """Insert an open run and return its database-generated ID."""
    client = get_supabase_client()
    result = (
        client.table("crawl_runs").insert({"spider": spider}).select("id").execute()
    )
    if not result.data:
        raise RuntimeError("Supabase did not return the new crawl run ID")
    return result.data[0]["id"]


def finish_run(run_id: str, finish_reason: str, pages_crawled: int) -> None:
    """Record completion for an open run identified by its ID."""
    client = get_supabase_client()
    result = (
        client.table("crawl_runs")
        .update(
            {
                "finished_at": datetime.now(UTC).isoformat(),
                "finish_reason": finish_reason,
                "pages_crawled": pages_crawled,
            }
        )
        .eq("id", run_id)
        .is_("finished_at", None)
        .select("id")
        .execute()
    )
    if not result.data:
        raise LookupError(f"No open crawl run found for ID {run_id}")


def record_download_event(
    *,
    run_id: str,
    url: str,
    source_page: str,
    outcome: Literal["downloaded", "skipped_existing", "duplicate_content", "failed"],
    title: str | None = None,
    local_path: str | None = None,
    content_sha256: str | None = None,
    size_bytes: int | None = None,
    http_status: int | None = None,
    error: str | None = None,
) -> None:
    """Insert one document outcome linked to its crawl run."""
    event = {
        "run_id": run_id,
        "url": url,
        "source_page": source_page,
        "outcome": outcome,
        "title": title,
        "local_path": local_path,
        "content_sha256": content_sha256,
        "size_bytes": size_bytes,
        "http_status": http_status,
        "error": error,
    }
    client = get_supabase_client()
    client.table("download_events").insert(event, returning="minimal").execute()


def find_matching_download_paths(content_sha256: str, local_path: str) -> Iterator[str]:
    """Yield previously recorded paths with the same hash, oldest first."""
    client = get_supabase_client()
    page_size = 100
    offset = 0
    seen_paths: set[str] = set()
    while True:
        rows = (
            client.table("download_events")
            .select("local_path")
            .eq("content_sha256", content_sha256)
            .neq("local_path", local_path)
            .order("recorded_at")
            .order("id")
            .range(offset, offset + page_size - 1)
            .execute()
            .data
        )
        if not rows:
            return
        for row in rows:
            path = row["local_path"]
            if path not in seen_paths:
                seen_paths.add(path)
                yield path
        offset += len(rows)
