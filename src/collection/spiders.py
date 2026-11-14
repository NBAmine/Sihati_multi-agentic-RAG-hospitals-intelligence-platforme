from src.config.paths import RAW_DOCUMENTS_DIR
from src.collection.config import SEEDS
from src.collection.config import CrawlConfig
from urllib.parse import urlencode
from urllib.parse import urlunsplit
from urllib.parse import parse_qsl
from urllib.parse import urlsplit
import asyncio
import scrapy
from scrapy.exceptions import IgnoreRequest
import re
import unicodedata

from src.collection.repository import start_run
from src.collection.repository import finish_run

def normalize_url(url):

    parts = urlsplit(url)

    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    ]

    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path,
            urlencode(query),
            "",
        )
    )


def host_allowed(url, domains):

    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme in {"http", "https"} and any(
        host == d or host.endswith("." + d) for d in domains
    )


class ScopeMiddleware:
    """Apply scope again after redirects, including attachment redirects."""

    @classmethod
    def from_crawler(cls, crawler):
        instance = cls()
        instance.crawler = crawler
        return instance

    def process_request(self, request):
        spider = self.crawler.spider
        domains = (
            spider.document_domains
            if (
                request.meta.get("document_url")
                or urlsplit(request.url).path == "/robots.txt"
            )
            else spider.page_domains
        )
        if not host_allowed(request.url, domains):
            raise IgnoreRequest("URL is outside configured source scope")


class DocumentSpider(scrapy.Spider):
    page_domains = []
    document_domains = []

    def __init__(self, config=None, seeds=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.config = config or CrawlConfig()
        self.seeds = seeds or SEEDS[self.name]
        self.pages = set()
        self.documents = set()
        self.pages_crawled = 0
        self.run_id: str | None = None

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        crawler.signals.connect(spider.spider_opened, signal=scrapy.signals.spider_opened)
        crawler.signals.connect(spider.spider_closed, signal=scrapy.signals.spider_closed)
        return spider

    async def spider_opened(self):
        try:
            self.run_id = await asyncio.to_thread(start_run, self.name)
        except Exception as error:
            self.logger.warning("Could not start Supabase crawl run: %s", error)

    async def spider_closed(self, reason):
        if self.run_id is None:
            return

        try:
            await asyncio.to_thread(finish_run, self.run_id, reason, self.pages_crawled)
        except Exception as error:
            self.logger.warning("Could not finish Supabase crawl run %s: %s", self.run_id, error)

    @classmethod
    def update_settings(cls, settings):
        super().update_settings(settings)
        settings.setdict(
            {
                "ROBOTSTXT_OBEY": True,
                "USER_AGENT": "MoroccanHospitalResearch/1.0",
                "CONCURRENT_REQUESTS": 4,
                "CONCURRENT_REQUESTS_PER_DOMAIN": 2,
                "DOWNLOAD_DELAY": 1.0,
                "AUTOTHROTTLE_ENABLED": True,
                "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
                "DOWNLOAD_TIMEOUT": 60,
                "DOWNLOAD_WARNSIZE": 100 * 1024 * 1024,  # 100 MiB
                "RETRY_TIMES": 3,
                "COOKIES_ENABLED": False,
                "TELNETCONSOLE_ENABLED": False,
                "EXTENSIONS": {"scrapy.extensions.remote_control.RemoteControl": None},
                "DOWNLOADER_MIDDLEWARES": {
                    "src.collection.spiders.ScopeMiddleware": 40
                },
                # Explicit selector parsing uses a separate page-depth budget.
                "DEPTH_LIMIT": 0,
                "ITEM_PIPELINES": {
                    "src.collection.pipelines.DocumentFilesPipeline": 100,
                },
                "FILES_STORE": str(RAW_DOCUMENTS_DIR),
                "MEDIA_ALLOW_REDIRECTS": True,
            },
            priority="spider",
        )

    async def start(self):
        for seed in self.seeds:
            request = self.page_request(seed, 0)
            if request:
                yield request

    def page_request(self, url, depth):
        url = normalize_url(url)

        if (
            not host_allowed(url, self.page_domains)
            or url in self.pages
            or (self.config.max_depth >= 0 and depth > self.config.max_depth)
            or (self.config.max_pages > 0 and len(self.pages) >= self.config.max_pages)
        ):
            return None

        self.pages.add(url)
        return scrapy.Request(
            url,
            callback=self.parse,
            # errback=self.failed,
            meta={"page_depth": depth, "download_maxsize": self.config.max_bytes},
        )

    def is_document(self, url):
        path = urlsplit(url).path.lower()
        return bool(
            re.search(r"\.(pdf|zip|xlsx?|docx?)(?:/|$)", path)
            or (self.name == "hcp" and re.search(r"/(file|attachment)/\d+", path))
        )

    def follow_page(self, url, title):
        raise NotImplementedError

    def parse(self, response):
        if not isinstance(response, scrapy.http.TextResponse):
            self.logger.warning("Non-HTML discovery page: %s", response.url)
            return

        self.pages_crawled += 1
        for element in response.xpath(
            "//*[@href or @data-url or @data-href or @data-download]"
        ):
            title = (
                element.attrib.get("title")
                or "".join(element.xpath(".//text()").getall()).strip()
            )

            for attribute in ("href", "data-url", "data-href", "data-download"):
                raw = element.attrib.get(attribute)

                if not raw:
                    continue

                url = normalize_url(response.urljoin(raw))

                if self.is_document(url) and host_allowed(url, self.document_domains):
                    if (
                        url in self.documents
                        or (
                            self.config.max_documents > 0
                            and len(self.documents) >= self.config.max_documents
                        )
                    ):
                        continue
                    
                    self.documents.add(url)
                    
                    if self.config.discover_only:
                        self.logger.info("Discovered document: %s | %s", title, url)
                        continue
                                        
                    yield {
                        "file_urls": [url],
                        "source": self.name,
                        "source_page": response.url,
                        "title": title,
                        "max_bytes": self.config.max_bytes,
                    }

                elif host_allowed(url, self.page_domains) and self.follow_page(
                    url, title
                ):
                    request = self.page_request(
                        url, response.meta.get("page_depth", 0) + 1
                    )
                    if request:
                        yield request


class HCPSpider(DocumentSpider):
    name = "hcp"
    page_domains = document_domains = allowed_domains = ["hcp.ma"]

    def follow_page(self, url, title):
        path = urlsplit(url).path.lower()
        text = (
            unicodedata.normalize("NFKD", url + " " + title)
            .encode("ascii", "ignore")
            .decode()
            .lower()
        )
        return path.startswith("/downloads/") or (
            bool(re.search(r"/(region-|reg-)", path))
            and any(
                word in text
                for word in ("annuaire", "monograph", "publication", "sante")
            )
        )


class CourDesComptesSpider(DocumentSpider):
    name = "courdescomptes"
    page_domains = ["courdescomptes.ma"]
    document_domains = allowed_domains = ["courdescomptes.ma", "sgg.gov.ma"]

    def follow_page(self, url, title):
        return urlsplit(url).path.startswith(
            ("/publications", "/publication/", "/categorie_tax/")
        )
