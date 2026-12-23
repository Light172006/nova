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

        return ChatGoogleGenerativeAI(model=self.settings.gemini_model, api_key=key)
