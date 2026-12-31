"""Lazy, per-process model ownership. Each role has one explicit provider."""
import os
from functools import cached_property

from .contracts import ChatModel
from .ollama import LocalChat, ModelError
from .settings import Settings


class ModelManager:
    def __init__(self, settings: Settings):
        self.settings = settings

    @cached_property
    def chat(self) -> ChatModel:
        return LocalChat(self.settings)

    @cached_property
    def web(self):
        if not (self.settings.allow_web and self.settings.allow_cloud):
            raise ModelError("Web research requires allow_web and allow_cloud in config/config.yaml.")
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise ModelError("Set GEMINI_API_KEY in .env for web research.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        from .outbound import GEMINI, GeminiModel, GeminiTransport

        # The Developer API adapter must never initialize cloud credentials or
        # let the SDK select an environment-provided endpoint or HTTP backend.
        for name in ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE"):
            if os.getenv(name, "").lower() in {"1", "true"}:
                raise ModelError("Gemini research requires the Gemini Developer API.")
        if os.getenv("GOOGLE_GENAI_HTTP_CLIENT", "").strip().lower() not in {"", "auto", "httpx"}:
            raise ModelError("Gemini research requires the guarded HTTPX transport.")
        if not {"client_args", "use_interactions_api"} <= ChatGoogleGenerativeAI.model_fields.keys():
            raise ModelError("The installed Gemini adapter does not support guarded research.")
        return GeminiModel(ChatGoogleGenerativeAI(
            model=self.settings.gemini_model, api_key=key, vertexai=False,
            base_url=GEMINI, api_version="v1beta", use_interactions_api=False,
            max_retries=1, timeout=30, include_thoughts=False, cache=False,
            client_args={"transport": GeminiTransport(), "trust_env": False},
        ))
