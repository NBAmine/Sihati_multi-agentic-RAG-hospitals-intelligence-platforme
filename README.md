# Sihati · Moroccan Hospital Intelligence

Sihati is a work-in-progress project that aims to make public information about Morocco’s hospitals easier to find and trace back to its sources. The goal is to turn published reports and statistics into structured hospital data, connect that data in a knowledge graph, and answer questions with references to the original publications.

The first release covers **document collection**. Scrapy spiders discover public documents from the Haut-Commissariat au Plan (HCP) and Cour des comptes, save the original files locally, and record crawl runs and download outcomes in Supabase. The collection guide walks through source discovery, crawl limits, deduplication, and the role of each script. [Collection guide](src/collection/README.md)

## Project structure

| Path | Contents |
| --- | --- |
| `src/collection/` | Typer CLI, Scrapy spiders, download pipeline, and Supabase repository for crawl metadata. [Collection code](src/collection/) |
| `src/config/` | Shared paths, logging configuration, and environment-backed service settings. [Configuration](src/config/) |
| `data/schemas/` | Reference data for Morocco’s administrative divisions. [Administrative divisions](data/schemas/morocco_administrative_divisions.json) |
| `supabase/migrations/` | SQL migrations for tracking crawl runs and download events. [Migrations](supabase/migrations/) |
| `environment.yaml` | Conda environment definition for Python 3.13. [Environment file](environment.yaml) |

The other directories under `src/` contain placeholders for later stages, including `pipeline/`, `graph/`, and `agents/`.

## Coming next

- **More document sources.** Add spiders for additional Moroccan public sources beyond HCP and Cour des comptes.
- **PDF parsing and data validation.** Extract text and tables from collected reports, turn relevant findings into structured records, and retain links to the source documents.
- **Knowledge graph setup.** Resolve hospital names across sources and connect facilities to their locations, administrative divisions, and supporting publications.
- **Retrieval-augmented generation (RAG).** Retrieve relevant graph records and document passages to answer questions with citations a reader can follow.
- **Agent and API integration.** Make the retrieval and question-answering workflow accessible through an API and connect it to the planned agent workflows.
