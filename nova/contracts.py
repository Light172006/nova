from typing import Generic, Literal, Protocol, TypeVar, TypedDict

from pydantic import BaseModel, ConfigDict


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatModel(Protocol):
    def generate(self, messages: list[Message]) -> str: ...


Result = TypeVar("Result")


class AgentResponse(BaseModel, Generic[Result]):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    status: Literal["success", "partial", "error"]
    result: Result
    needs_followup: bool
