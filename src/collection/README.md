# Sihati · Document collection

Sihati’s collection stage gathers public documents from Morocco’s Haut-Commissariat au Plan (HCP) and Cour des comptes. Scrapy discovers and downloads the original publications. The crawler stores the files locally and records their provenance in Supabase, so a saved file can be traced back to its source page, download URL, and crawl run.

## From a publication page to a local file

```mermaid
flowchart LR
    CLI[Typer CLI] --> Config[Pydantic crawl configuration]
    Config --> Runner[Scrapy runner]
    Runner --> Spiders[HCP and Cour des comptes spiders]
    Spiders -->|Document links| Pipeline[Scrapy file pipeline]
    Spiders -->|Run lifecycle| Runs[(Supabase crawl_runs)]
    Spiders -->|Discovery-only mode| Logs[Discovery log]
    Pipeline -->|Downloaded files| Local[(Local document store)]
    Pipeline -->|Download outcomes| Events[(Supabase download_events)]
```

1. **Start a crawl.** The CLI validates the crawl options and passes the configuration to the runner. The runner starts both spiders with the seed URLs defined for their sources. Each spider attempts to open a run record in Supabase.
2. **Discover documents.** The spiders look for links in `href`, `data-url`, `data-href`, and `data-download`. They resolve relative URLs, remove fragments and common tracking parameters, and keep separate sets of page URLs and document URLs to avoid revisiting them. Page and document limits apply per spider.
3. **Enforce crawl scope.** Each spider decides which listing pages to follow and which domains can serve attachments. Downloader middleware checks scope again when requests are redirected. Scrapy respects `robots.txt`, applies a download delay, and uses AutoThrottle to adjust pacing.
4. **Store original files.** The file pipeline downloads each candidate under the configured response-size limit and stores it by source and URL extension. It keeps the source page and document title with the download event.
5. **Close the run.** Download events distinguish saved files, existing files reused by Scrapy, duplicate content, and failures. When a spider closes, it records the finish reason and the number of discovery pages it processed.

## Source-specific discovery

| Source | Pages the spider follows | Attachment handling |
| --- | --- | --- |
| **Haut-Commissariat au Plan** | Download listings and selected regional pages for yearbooks, monographs, publications, and health-related material. | Accepts documents hosted on `hcp.ma`, including numbered `/file/` and `/attachment/` routes without a file extension. |
| **Cour des comptes** | Publication listings, individual publication pages, and category pages. | Accepts document links on `courdescomptes.ma` and `sgg.gov.ma`. |

The spiders recognize PDF, ZIP, Excel, and Word document links. With `--discover-only`, they log each candidate’s title and URL and skip the file pipeline.

## File identity and provenance

```text
data/raw/documents/<source>/<extension>/<url-sha256>.<extension>
```

The **URL hash** gives each download URL a deterministic local path. For a URL without an extension, the file goes into the source’s `unknown/` directory. The **content hash** identifies identical bytes across URLs. For a new download, the pipeline queries previously recorded SHA-256 matches, checks that a matching local file is still present and has the expected hash and size, and can use a hard link so both URL paths share one copy of the bytes. Writes use a temporary file and replace the destination, so writing to one path leaves any other hard-linked path intact.

Supabase stores the metadata used to trace a file and investigate collection failures.

| Table | What it records |
| --- | --- |
| `crawl_runs` | One row per spider run, with start and finish times, finish reason, and page count. |
| `download_events` | A run ID, document URL, source page, title, outcome, and where available the local path, file size, content hash, HTTP status, or error. |

Download event outcomes are `downloaded`, `skipped_existing`, `duplicate_content`, and `failed`. Supabase write errors are logged as warnings so metadata failures can be diagnosed alongside the crawl.

## Crawl controls

In the full project, this command previews document links with smaller limits.

```sh
python -m src.collection --discover-only --max-pages 20 --max-documents 10 --max-depth 2
```

Set any of the three limits to `-1` to remove its cap. This command removes all three caps and downloads the discovered documents.

```sh
python -m src.collection --max-pages -1 --max-documents -1 --max-depth -1
```

| Option | Default | What it controls |
| --- | --- | --- |
| `--max-pages` | `200` | Maximum discovery pages scheduled per spider. `-1` is unlimited. |
| `--max-documents` | `100` | Maximum unique document URLs accepted per spider. `-1` is unlimited. |
| `--max-depth` | `5` | Maximum link depth from a seed page. `-1` is unlimited and `0` visits seed pages only. |
| `--max-mb` | `100` | Maximum response size in MiB for pages and document downloads. |
| `--discover-only` | Off | Log document candidates without downloading them. |

`--max-pages 0` and `--max-documents 0` also mean unlimited for compatibility with existing commands.

This source snapshot is for code review. Running it requires the full project’s shared code and Python dependencies. Supabase tracking uses the shared client and the `crawl_runs` and `download_events` tables.

## Code guide

| File | Responsibility |
| --- | --- |
| [`__init__.py`](__init__.py) | Marks `collection` as a Python package. |
| [`__main__.py`](__main__.py) | Invokes the Typer app for `python -m src.collection`. |
| [`cli.py`](cli.py) | Defines the command-line options, converts MiB to bytes, and passes a `CrawlConfig` to the runner. |
| [`config.py`](config.py) | Defines validated crawl limits and the seed URLs for each source. |
| [`runner.py`](runner.py) | Sets up `logs/scraping.log`, discovers the spiders, and schedules them through `AsyncCrawlerProcess`. |
| [`spiders.py`](spiders.py) | Implements shared document discovery, the source-specific link rules, domain enforcement, and crawl-run lifecycle hooks. |
| [`pipelines.py`](pipelines.py) | Builds download requests, writes files, computes content hashes, reuses matching files, and reports download outcomes. |
| [`repository.py`](repository.py) | Encapsulates the Supabase operations for opening and closing runs, recording events, and looking up files by content hash. |
