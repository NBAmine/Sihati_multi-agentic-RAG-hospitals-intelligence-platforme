import logging
from src.config.logging import setup_logging
from scrapy.crawler import AsyncCrawlerProcess

from src.collection.config import CrawlConfig


def run_collection(config: CrawlConfig):

    setup_logging(
        filename="scraping.log",
        max_bytes=10 * 1024 * 1024,
        backup_count=5,
    )

    process = AsyncCrawlerProcess(
        {
            "SPIDER_MODULES": ["src.collection.spiders"],
            "LOG_LEVEL": "INFO",
            "LOG_INSTALL_ROOT_HANDLER": False,
        },
    )

    for spider in process.spider_loader.list():
        process.crawl(spider, config=config)

    process.start()


if __name__ == "__main__":
    run_collection(CrawlConfig())
