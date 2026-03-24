# Sihati — Data Pipeline

This directory contains a multi-stage ETL pipeline that transforms raw hospital PDF reports into a queryable Knowledge Graph with vector search capabilities. The pipeline uses Google Gemini for AI-powered extraction, Neo4j as the graph database, and Ollama for local embeddings.

## Architecture Overview

```
Raw PDFs  ──►  [Stage 01]  ──►  master_schema.json
    │          (notebook)
    │
    └──────────[Stage 02]  ──►  Markdown  ──►  [Stage 03]  ──►  JSON
                                                                    │
                                                               [Stage 04]
                                                                    │
                                                              Neo4j Graph
                                                                    │
                                                               [Stage 05]
                                                                    │
                                                          Vector Index (Chunks)
```

| Stage | Script | Input | Output |
|-------|--------|-------|--------|
| 01 | `notebooks/01_schema_lab.ipynb` | `data/raw/pdf/*.pdf` (samples) | `master_schema.json` |
| 02 | `02_pdf_to_md_extractor.py` | `data/raw/pdf/*.pdf` | `data/extracted_md/*.md` |
| 03 | `03_md_to_json_extractor.py` | `data/extracted_md/*.md` | `data/extracted_json/*.json` |
| 04 | `04_loader.py` | `data/extracted_json/*.json` | Neo4j Knowledge Graph |
| 05 | `05_vector_indexing.py` | Neo4j `Document` nodes | Neo4j `Chunk` nodes + Vector Index |

## Directory Structure

```
data_pipeline/
├── data/
│   ├── raw/                    # Input: raw PDF reports
│   ├── extracted_md/           # Stage 02 output: Markdown files
│   └── extracted_json/         # Stage 03 output: structured JSON files
├── logs /
├── notebooks/
│   └── 01_schema_lab.ipynb      # Stage 01: schema discovery and generation
├── src/
│   ├── 02_pdf_to_md_extractor.py
│   ├── 03_md_to_json_extractor.py
│   ├── 04_loader.py
│   ├── 05_vector_indexing.py
│   ├── config/
│   │   ├── paths.py            # Project root resolution
│   │   └── settings.py         # Pydantic settings (env-driven)
│   └── __init__.py
├── .env
├── environment.yml             # Conda environment definition
├── requirements.txt               
└── pyproject.toml              # project metadata and structural configuration
```

## Setup

> **Python version:** 3.11.15

### Option A — Conda

```bash
# Create the environment (Python 3.11.15 is defined in environment.yml)
conda env create -f environment.yml

# Activate the environment
conda activate moroccan-hospitals

# Install in editable mode to enable local 'src' imports
pip install -e . 
```

### Option B — Standalone Python

```bash
# Create a virtual environment (Ensure your base python is 3.11.15)
python -m venv .venv

# Activate the environment
# Windows:
.venv\Scripts\activate
# Unix/macOS:
source .venv/bin/activate

# Install dependencies and the editable local package
pip install -r requirements.txt
pip install -e .
```

### Environment Variables

Copy `.env.example` to `.env` and fill in the values:

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL_NAME` | Google Gemini model name (e.g. `gemini-2.5-flash`) |
| `GEMINI_SLEEP_SECONDS` | Delay between Gemini API calls (recommended: `65`) |
| `NEO4J_URI` | Neo4j uri |
| `NEO4J_USERNAME` | Neo4j username |
| `NEO4J_PASSWORD` | Neo4j password |
| `NEO4J_DATABASE` | Target database (e.g. `neo4j`) |
| `OLLAMA_BASE_URL` | Ollama server URL (e.g. `http://localhost:11434`) |
| `OLLAMA_EMBED_MODEL` | Embedding model (e.g. `bge-m3`) |
| `WANDB_PROJECT` | Weights & Biases project name |
| `WANDB_API_KEY` | Weights & Biases API key |


### External Services

Before running the pipeline make sure the following are running:

- **Neo4j** with the APOC plugin installed
- **Ollama** with the embedding model pulled: `ollama pull bge-m3`

## Pipeline Stages

### Stage 01 — Schema Discovery (`notebooks/01_schema_lab.ipynb`)

A one-time exploratory notebook that generates the `master_schema.json` used by all downstream stages. It uses a two-pass approach powered by `gemini-2.5-flash` to analyse a representative sample of the raw PDF corpus and synthesise a single normalised schema from the inconsistent field names found across different document types.

**Pass 1 — Key Discovery:** A stratified sample of 5 PDFs is selected (smallest, largest, median by file size, plus 2 randoms from the middle) to avoid outlier bias. Each PDF is uploaded to the Gemini Files API and prompted to return a JSON list of all data keys it can identify, with explicit instructions to flag list/array structures when a document describes multiple hospital sites.

**Pass 2 — Schema Synthesis:** All discovered key sets are aggregated and passed to Gemini in a single "Senior Data Architect" prompt, which is instructed to produce a single normalised JSON schema with snake_case keys, logical field groupings, and a mandatory `rag_metadata` root object (title, source organization, year, document type, time period, language).

The final schema is saved to `master_schema.json` at the project root and must exist before running Stage 03.

> **Note:** This notebook only needs to be run once, or when the document corpus changes significantly enough to warrant a schema revision.

### Stage 02 — PDF → Markdown (`02_pdf_to_md_extractor.py`)

Uploads each PDF to the **Gemini Files API** and uses `gemini-2.5-flash` to transcribe the document into clean, structured Markdown. The prompt instructs the model to preserve all tables in Markdown format, handle multi-page tables, describe images, and strip repetitive headers/footers.

Key behaviors:
- **Atomic saves:** writes to a `.tmp` file first, then renames to prevent partial/corrupt outputs.
- **Retry with exponential backoff:** automatically retries on rate limit (HTTP 429) and server errors (5xx) up to 3 times.
- **File cleanup:** every file uploaded to Gemini is deleted immediately after processing.
- **Skip logic:** files with a corresponding `.md` already present in `extracted_md/` are skipped.
- A 65-second sleep between files respects Gemini's rate limits.

Logs are written to `02_extraction_log.txt`.

### Stage 03 — Markdown → JSON (`03_md_to_json_extractor.py`)

Extracts structured data from each Markdown file into a JSON object conforming to `master_schema.json`, again using `gemini-2.5-flash` with `response_mime_type: application/json` enforced.

Key behaviors:
- **Adaptive file handling:** files under 0.5 MB are sent inline in the prompt; larger files are uploaded via the Gemini Files API.
- **Schema-guided extraction:** the full master schema is injected into the system prompt to constrain the model's output structure.
- **Completeness scoring:** after extraction, a `completeness_score` (0.0–1.0) is calculated as the ratio of non-null fields and logged to W&B.
- **Metadata enrichment:** `rag_metadata.filename` and `_processed_at` timestamp are injected before saving.
- Same atomic save and retry patterns as Stage 02.

Logs are written to `03_extraction_log.txt`.

### Stage 04 — JSON → Neo4j Graph (`04_loader.py`)

Loads the structured JSON documents into a **Neo4j Knowledge Graph**, mapping the master schema to a rich set of node types and relationships.

**Graph Model:**

```
(Document)-[:REPORTS_ON]──────────►(RegionalCenter)
(RegionalCenter)-[:HAS_SITE]───────►(HospitalSite)
(RegionalCenter)-[:SERVES_PROVINCE]►(Province)
(RegionalCenter)-[:LOCATED_IN]─────►(City)
(RegionalCenter)-[:HAS_REPORTED_ISSUE]►(Issue)
(Document)-[:IDENTIFIED_ISSUE]─────►(Issue)
(Document)-[:HAS_COVID_DATA]───────►(CovidStats)
(HospitalSite)-[:MENTIONED_IN]─────►(Document)
```

Key behaviors:
- **Constraints and indexes** are created on startup (`Document.filename`, `RegionalCenter.name`, `HospitalSite.name`, `Document.year`, `Province.name`) to guarantee uniqueness and query performance.
- **MERGE semantics** ensure re-running the loader is safe and does not create duplicates.
- **Raw Markdown text** is stored on the `Document` node as `full_text` for downstream RAG retrieval.
- Connection uses **tenacity** for exponential backoff retries on `ServiceUnavailable` errors.

Logs are written to `04_loader_log.txt`.

### Stage 05 — Vector Indexing (`05_vector_indexing.py`)

Reads `Document` nodes from Neo4j that have not yet been chunked, splits their full text, generates embeddings locally via **Ollama**, and stores the resulting `Chunk` nodes back in Neo4j with a vector index for similarity search.

Key behaviors:
- **Dynamic dimension detection:** embeds a dummy string at startup to automatically determine the model's vector dimension, then creates the Neo4j vector index accordingly.
- **Text splitting:** uses `RecursiveCharacterTextSplitter` (1000-char chunks, 200-char overlap) with a hierarchy of separators to keep semantic units intact.
- **Context enrichment:** each chunk's text is prefixed with `"Context: Region {region}, Year {year}"` before embedding, improving retrieval relevance.
- **Incremental indexing:** only `Document` nodes without existing `Chunk` relationships are processed, making repeated runs safe.
- The resulting `chunk_vector` index uses **cosine similarity**.
- Processing is traced with **Weave** (`@weave.op` decorator on `process_document`).

Logs are written to `05_vector_indexing_log.txt`.
