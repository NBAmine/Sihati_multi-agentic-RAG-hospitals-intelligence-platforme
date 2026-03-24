# Sihati - Moroccan Hospitals Intelligence Platforme

**Sihati** (Arabic for "My Health") is an AI-powered platform designed to transform fragmented Moroccan hospital reports into an interactive, high-fidelity Knowledge Graph. 

By combining **GraphRAG** (Knowledge Graph + Vector Search) with a **Multi-Agent Orchestration** layer, the platform provides precise, context-aware insights into hospital infrastructure, capacities, and regional healthcare trends.

## Repository Structure

```
Moroccan_hospitals_project/
├── data_pipeline/   # ETL pipeline: PDF → Markdown → JSON → Neo4j + Vector Index
├── backend/         # API server 
└── frontend/        # User interface
```

Each subdirectory has its own `README.md` with detailed setup and usage instructions.

The `data_pipeline` is the foundation — it must be run first to populate the database before the backend and frontend are functional.

## Quick Start

1. **Data Pipeline** — follow `data_pipeline/README.md` to set up the Conda / Python venv environment, configure `.env`, and run the pipeline stages in order.
2. **Backend** — see `backend/README.md` *(coming soon)*.
3. **Frontend** — see `frontend/README.md` *(coming soon)*.
