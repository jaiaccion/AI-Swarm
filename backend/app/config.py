"""Application settings. Loaded from environment and ../.env or .env (never logged or returned by the API)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR.parent / ".env"), str(BACKEND_DIR / ".env")),
        extra="ignore",
        case_sensitive=False,
    )

    groq_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    openai_model: str = "gpt-5"
    # Azure OpenAI: when the endpoint is set, OPENAI_API_KEY is the Azure key and OPENAI_MODEL the deployment name
    azure_openai_endpoint: str = ""
    azure_openai_api_version: str = "2025-04-01-preview"
    azure_openai_embedding_deployment: str = ""
    azure_openai_embedding_api_version: str = "2023-05-15"
    anthropic_daily_token_budget: int = 1000000
    openai_daily_token_budget: int = 1000000
    admin_username: str = "admin"
    admin_password: str = "pass@123"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 720

    database_url: str = "postgresql+asyncpg://swarm:swarm@localhost:5432/swarm"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    groq_model: str = "llama-3.3-70b-versatile"
    gemini_model: str = "gemini-3.5-flash"
    speech_engine: str = "local"
    whisper_model: str = "base"
    whisper_language: str = "en"  # "" = auto-detect
    groq_daily_token_budget: int = 500000
    gemini_daily_token_budget: int = 1000000

    bot_service_url: str = ""
    bot_shared_secret: str = ""
    bot_vad_silence_ms: int = 700
    bot_vad_max_ms: int = 8000
    bot_vad_rms: int = 500
    teams_frame_ancestors: str = ("https://teams.microsoft.com https://*.teams.microsoft.com https://*.office.com "
                                  "https://*.cloud.microsoft https://*.skype.com")
    public_host: str = ""

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    packs_dir: str = str(BACKEND_DIR / "packs")
    eval_char_budget: int = 16000  # max chars of Q&A turns sent to the evaluator (long answers trimmed)
    rag_min_score: float = 0.35
    data_dir: str = str(BACKEND_DIR / "data")  # uploaded recordings (temporary), created on demand
    max_recording_mb: int = 500
    max_recording_minutes: int = 180

    @property
    def groq_configured(self) -> bool:
        return bool(self.groq_api_key.strip()) and not self.groq_api_key.startswith("REPLACE_WITH")

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.strip()) and not self.gemini_api_key.startswith("REPLACE_WITH")

    @property
    def anthropic_configured(self) -> bool:
        return bool(self.anthropic_api_key.strip()) and not self.anthropic_api_key.startswith("REPLACE_WITH")

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key.strip()) and not self.openai_api_key.startswith("REPLACE_WITH")

    @property
    def cors_list(self) -> list[str]:
        out = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        host = self.public_host.strip().removeprefix("https://").removeprefix("http://").strip("/")
        if host and f"https://{host}" not in out:
            out.append(f"https://{host}")
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
