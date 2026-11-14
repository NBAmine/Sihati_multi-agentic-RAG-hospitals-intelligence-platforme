"""Shared paths with application settings loaded only when requested.

Importing src.config.paths must not initialize service settings: standalone
pipelines also depend on paths and may supply their own configuration.
"""
from importlib import import_module

from .paths import (
    PROJECT_ROOT,
    DATA_DIR,
    SCHEMAS_DIR,
    TERRITORIAL_DATASET_PATH,
    MASTER_SCHEMA_PATH,
)

__all__ = ["settings", "PROJECT_ROOT", "DATA_DIR", "SCHEMAS_DIR", "TERRITORIAL_DATASET_PATH", "MASTER_SCHEMA_PATH"]


def __getattr__(name):
    if name == "settings":
        application_settings = import_module(".settings", __name__).settings
        globals()["settings"] = application_settings
        return application_settings
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
