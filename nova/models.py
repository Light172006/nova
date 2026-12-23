"""Lazy, per-process model ownership. Each role has one explicit provider."""
import os
from functools import cached_property

from .contracts import ChatModel, Message
from .settings import Settings


class ModelError(RuntimeError):
    """A user-facing error that contains no prompts or credentials."""


class LocalChat:
    def __init__(self, settings: Settings):
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        except ImportError as exc:
            raise ModelError("Install requirements-local.txt to generate replies.") from exc
        if not torch.cuda.is_available():
            raise ModelError("Local NF4 chat requires CUDA. Check your GPU and PyTorch build.")

        self.max_new_tokens = settings.max_new_tokens
        options = {"local_files_only": not settings.allow_downloads}
        self.tokenizer = AutoTokenizer.from_pretrained(settings.local_model, **options)
        quantization = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
            bnb_4bit_quant_type="nf4",
        )
        self.model = AutoModelForCausalLM.from_pretrained(
            settings.local_model, quantization_config=quantization, device_map="auto", **options
        ).eval()

    def generate(self, messages: list[Message]) -> str:
        import torch

        inputs = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=True,
            return_tensors="pt", return_dict=True,
        ).to(self.model.device)
        with torch.inference_mode():
            output = self.model.generate(
                **inputs, max_new_tokens=self.max_new_tokens, do_sample=True,
                temperature=0.8, top_p=0.9, pad_token_id=self.tokenizer.eos_token_id,
            )
        new_tokens = output[0, inputs["input_ids"].shape[1]:]
        return self.tokenizer.decode(new_tokens, skip_special_tokens=True).strip()


class ModelManager:
    def __init__(self, settings: Settings):
        self.settings = settings

    @cached_property
    def chat(self) -> ChatModel:
        try:
            return LocalChat(self.settings)
        except ModelError:
            raise
        except Exception as exc:
            raise ModelError(
                "Cannot load the local model. Check the cache, Gemma access, "
                "allow_downloads and CUDA setup in docs/setup.md."
            ) from exc

    @cached_property
    def web(self):
        if not (self.settings.allow_web and self.settings.allow_cloud):
            raise ModelError("Web research requires allow_web and allow_cloud in config/config.yaml.")
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise ModelError("Set GEMINI_API_KEY in .env for web research.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=self.settings.gemini_model, api_key=key)
