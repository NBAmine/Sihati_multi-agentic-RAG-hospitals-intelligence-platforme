from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from src.pipeline.graph_resolution.config import GraphResolutionSettings

from .paths import (
    ENV_FILE,
    SECRETS_ENV_FILE
)


class AppBaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ENV_FILE, SECRETS_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )


class Neo4jSettings(AppBaseSettings):
    uri: str = Field(alias="NEO4J_URI")
    username: str = Field(alias="NEO4J_USERNAME")
    password: str = Field(alias="NEO4J_PASSWORD")
    database: str = Field(alias="NEO4J_DATABASE")

    max_connection_pool_size: int = Field(
        default=50, alias="NEO4J_MAX_CONNECTION_POOL_SIZE"
    )
    connection_acquisition_timeout: float = Field(
        default=30, alias="NEO4J_CONNECTION_ACQUISITION_TIMEOUT"
    )
    connection_timeout: float = Field(default=30, alias="NEO4J_CONNECTION_TIMEOUT")
    max_connection_lifetime: float = Field(
        default=30, alias="NEO4J_MAX_CONNECTION_LIFETIME"
    )
    max_transaction_retry_time: float = Field(
        default=30, alias="NEO4J_MAX_TRANSACTION_RETRY_TIME"
    )
    query_timeout_ms: int = Field(default=120000, alias="NEO4J_QUERY_TIMEOUT_MS")
    max_result_limit: int = Field(default=50, alias="NEO4J_MAX_RESULT_LIMIT")

    vector_index_name: str = Field(
        default="health_chunk_embeddings", alias="NEO4J_VECTOR_INDEX_NAME"
    )
    embedding_dimension: int = Field(default=1024, alias="NEO4J_EMBEDDING_DIMENSION")
    similarity_function: str = Field(
        default="cosine", alias="NEO4J_SIMILARITY_FUNCTION"
    )

    batch_size: int = Field(default=500, alias="NEO4J_BATCH_SIZE")


class RedisSettings(AppBaseSettings):
    url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")


class OllamaSettings(AppBaseSettings):
    base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    embed_model: str = Field(default="bge-m3", alias="OLLAMA_EMBED_MODEL")


class GeminiSettings(AppBaseSettings):
    api_key: str = Field(alias="GEMINI_API_KEY")
    gemini_model_name: str = Field(
        default="gemini-2.5-flash", alias="GEMINI_MODEL_NAME"
    )
    sleep_seconds: float = Field(default=60.0, alias="GEMINI_SLEEP_SECONDS")

class APISettings(AppBaseSettings):
    host: str = Field(default="0.0.0.0", alias="API_HOST")
    port: int = Field(default=8000, alias="API_PORT")
    debug: bool = Field(default=False, alias="API_DEBUG")
    app_name: str = Field(default="Sihati Moroccan Healthcare GraphRAG API")

class SupabaseSettings(AppBaseSettings):
    url: AnyHttpUrl = Field(alias="SUPABASE_URL")
    secret_key: SecretStr = Field(alias="SUPABASE_SECRET_KEY", min_length=1)
    