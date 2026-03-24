from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from .paths import ENV_FILE, PROJECT_ROOT


class AppBaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )


class Neo4jSettings(AppBaseSettings):
    uri: str = Field(alias="NEO4J_URI")
    username: str = Field(alias="NEO4J_USERNAME")
    password: str = Field(alias="NEO4J_PASSWORD")
    database: str = Field(alias="NEO4J_DATABASE")


class OllamaSettings(AppBaseSettings):
    base_url: str = Field(alias="OLLAMA_BASE_URL", default="http://localhost:11434")
    embed_model: str = Field(alias="OLLAMA_EMBED_MODEL", default="bge-m3")


class WandbSettings(AppBaseSettings):
    project_name: str = Field(alias="WANDB_PROJECT", default="project")
    api_key: str = Field(alias="WANDB_API_KEY")


class GeminiSettings(AppBaseSettings):
    api_key: str = Field(alias="GEMINI_API_KEY")
    gemini_model_name: str = Field(alias="GEMINI_MODEL_NAME")
    sleep_seconds: float = Field(alias="GEMINI_SLEEP_SECONDS", default=60)


class Settings(AppBaseSettings):

    neo4j: Neo4jSettings = Field(default_factory=Neo4jSettings)  # type: ignore
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    wandb: WandbSettings = Field(default_factory=WandbSettings) # type: ignore
    gemini: GeminiSettings = Field(default_factory=GeminiSettings) # type: ignore

    project_root: Path = Field(default=PROJECT_ROOT, exclude=True)


@lru_cache
def get_settings():
    return Settings()


settings = get_settings()
