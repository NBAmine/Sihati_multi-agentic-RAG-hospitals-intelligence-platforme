from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
SECRETS_ENV_FILE = PROJECT_ROOT / ".secrets.env"

# Data directories
DATA_DIR = PROJECT_ROOT / "data"
RAW_DOCUMENTS_DIR = DATA_DIR / "raw" / "documents"
RAW_SAMPLES_DIR = DATA_DIR / "raw" / "samples"
SCHEMAS_DIR = DATA_DIR / "schemas"

# Territory and schema paths
TERRITORIAL_DATASET_PATH = SCHEMAS_DIR / "morocco_administrative_divisions.json"
MASTER_SCHEMA_PATH = SCHEMAS_DIR / "master_schema.json"

