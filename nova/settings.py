"""Settings for source checkouts. Environment variables win over .env."""
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "config.yaml"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, str_strip_whitespace=True)

    local_model: str = Field(default="google/gemma-2-2b-it", min_length=1)
    max_new_tokens: int = Field(default=200, ge=1, le=2048)
    allow_downloads: bool = False
    allow_cloud: bool = False
    allow_web: bool = False
    gemini_model: str = Field(default="gemini-3.1-flash-lite", pattern=r"^gemini-[\w.-]+$")


def load_settings(path: Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    if path is None and not DEFAULT_CONFIG.exists():
        return Settings()
    data = yaml.safe_load((path or DEFAULT_CONFIG).read_text(encoding="utf-8"))
    return Settings.model_validate({} if data is None else data)
