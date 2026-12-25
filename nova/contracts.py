from typing import Generic, Literal, Protocol, TypedDict, TypeVar

from pydantic import BaseModel, ConfigDict


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatModel(Protocol):
    def generate(self, messages: list[Message]) -> str: ...
    def propose_code(self, messages: list[Message]) -> str: ...
    def is_conversational(self, text: str) -> bool: ...
    def select_source(self, prompt: str, count: int) -> int: ...


Result = TypeVar("Result")


class AgentResponse(BaseModel, Generic[Result]):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    status: Literal["success", "partial", "error"]
    result: Result
    needs_followup: bool
