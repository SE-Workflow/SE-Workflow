import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


class Settings:
    def __init__(self):
        self.storage = Path(os.getenv("STORAGE_DIR") or ROOT / "storage").resolve()
        self.database_url = os.getenv("DATABASE_URL") or f"sqlite:///{self.storage / 'workspace.db'}"
        if not os.getenv("DATABASE_URL") and os.getenv("POSTGRES_HOST"):
            self.database_url = URL.create("postgresql+psycopg", username=os.getenv("POSTGRES_USER", "taskplan"),
                password=os.environ["POSTGRES_PASSWORD"], host=os.environ["POSTGRES_HOST"],
                database=os.getenv("POSTGRES_DB", "taskplan"))
        self.production = os.getenv("APP_ENV") == "production"
        self.origins = {s.strip().rstrip("/") for s in os.getenv("SOURCE_ALLOWED_ORIGINS", "").split(",") if s.strip()}
        self.source_url = os.getenv("SOURCE_BASE_URL", "").rstrip("/")
        self.source_token = os.getenv("SOURCE_API_TOKEN", "")
        self.encryption_key = os.getenv("CONNECTION_ENCRYPTION_KEY", "")
        model_file = os.getenv("LLM_ENV_FILE")
        shared = dotenv_values(model_file, interpolate=False) if model_file and Path(model_file).is_file() else {}

        def model_setting(name: str, legacy_name: str) -> str:
            return os.getenv(name) or os.getenv(legacy_name) or shared.get(name) or shared.get(legacy_name) or ""

        self.model_url = model_setting("LLM_BASE_URL", "MODEL_BASE_URL").rstrip("/")
        self.model = model_setting("LLM_MODEL", "MODEL_NAME")
        self.model_key = model_setting("LLM_API_KEY", "MODEL_API_KEY")
        self.timeout = float(os.getenv("SOURCE_TIMEOUT_SECONDS", "15"))
        self.model_timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "180"))
        self.max_tokens = int(os.getenv("LLM_MAX_TOKENS", "14000"))
        self.json_mode = os.getenv("LLM_JSON_MODE", "true").lower() == "true"

    @property
    def model_ready(self):
        return bool(self.model_url and self.model and self.model_key)
