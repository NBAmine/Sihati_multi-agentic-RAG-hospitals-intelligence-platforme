from pyprojroot import find_root, has_file

PROJECT_ROOT = find_root(has_file(".env"))
ENV_FILE = PROJECT_ROOT / ".env"