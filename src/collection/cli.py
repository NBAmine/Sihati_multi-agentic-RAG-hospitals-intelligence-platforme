from typing import Annotated
from src.collection.runner import run_collection
import typer

from src.collection.config import CrawlConfig

app = typer.Typer(help="Collect documents from configured sources.")
config_defaults = CrawlConfig()

@app.command()
def crawl(
    max_pages: Annotated[
        int, typer.Option(min=-1, help="Maximum pages to crawl per spider. Use -1 for unlimited.")
    ] = config_defaults.max_pages,
    max_documents: Annotated[
        int, typer.Option(min=-1, help="Maximum document URLs to accept per spider. Use -1 for unlimited.")
    ] = config_defaults.max_documents,
    max_depth: Annotated[
        int, typer.Option(min=-1, help="Maximum link depth. Use -1 for unlimited or 0 for seed pages only.")
    ] = config_defaults.max_depth,
    max_mb: Annotated[float, typer.Option(min= 1, help="Maximum response size in MiB.")] = config_defaults.max_bytes / (1024 * 1024),
    refresh: Annotated[bool, typer.Option(help="Whether to refresh existing documents.")] = config_defaults.refresh,
    discover_only: Annotated[bool, typer.Option(help="Whether to only discover links without downloading content.")] = config_defaults.discover_only    
):
    """
    Crawl the configured sources and collect documents.
    """
    config = CrawlConfig(
        max_pages=max_pages,
        max_documents=max_documents,
        max_depth=max_depth,
        max_bytes=int(max_mb * 1024 * 1024),
        refresh=refresh,
        discover_only=discover_only
    )

    run_collection(config)
