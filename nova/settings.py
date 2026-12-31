"""Settings for source checkouts. Environment variables win over .env."""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .automation_config import AutomationSettings
from .authorization import Rejected
from .local_paths import require_local_path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "config.yaml"


def config_revision(path: Path = DEFAULT_CONFIG) -> Callable[[], str]:
    path = path.absolute()

    def stamp() -> str:
        try:
            require_local_path(path)
            return sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            return "missing"

    initial = stamp()

    def current() -> str:
        try:
            value = stamp()
        except OSError:
            raise Rejected("Cannot verify settings. Check the configuration and restart Nova.") from None
        if value != initial:
            raise Rejected("The config file changed. Restart Nova before approving operations.")
        return value

    return current


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, str_strip_whitespace=True)

    local_model: str = Field(default="gemma2:2b", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_./:-]*$")
    max_new_tokens: int = Field(default=200, ge=1, le=2048)
    context_tokens: int = Field(default=8192, ge=512, le=131072)
    memory_enabled: bool = False
    memory_top_k: int = Field(default=4, ge=1, le=20)
    memory_max_distance: float = Field(default=0.55, ge=0, le=2)
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    coding_workspace: str | None = Field(default=None, min_length=1)
    coding_max_new_tokens: int = Field(default=1024, ge=1, le=8192)
    activity_enabled: bool = False
    activity_retention_days: int = Field(default=90, ge=1, le=3650)
    activity_summary_months: int = Field(default=24, ge=1, le=120)
    profile_enabled: bool = False
    allow_cloud: bool = False
    allow_web: bool = False
    gemini_model: str = Field(default="gemini-3.1-flash-lite", pattern=r"^gemini-[\w.-]+$")

    @model_validator(mode="after")
    def check_budget(self):
        if self.context_tokens <= self.max_new_tokens + 160:
            raise ValueError("context_tokens must leave space for the prompt and reply")
        return self


def load_settings(path: Path | None = None) -> Settings:
    target = (path or DEFAULT_CONFIG).absolute()
    require_local_path(target)
    require_local_path(ROOT / ".env")
    load_dotenv(ROOT / ".env")
    if path is None and not target.exists():
        return Settings()
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        # Existing private Phase 1 configs should work without edits.
        data.pop("allow_downloads", None)
        if data.get("local_model") == "google/gemma-2-2b-it":
            data["local_model"] = "gemma2:2b"
    return Settings.model_validate({} if data is None else data)
