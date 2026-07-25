"""
agents/chat/memory.py

Conversational memory for Nova's chat agent.

Stores user+assistant exchange pairs as embeddings in a persistent Chroma
collection, and retrieves the top-k most semantically similar past pairs
to inject into the prompt as context.

Design notes:
- Embedding model runs on CPU deliberately (see all-MiniLM-L6-v2 below) so it
  never competes with the 4-bit LLM for VRAM. Same rationale as voice/stt.py.
- Uses ChromaDB's PersistentClient, not the in-memory client, so memory
  survives process restarts. This module has no value with an in-memory
  client — the whole point is cross-session recall.
- Stores (user + assistant) as a single embedded document, not each message
  separately. A lone assistant reply carries little independent semantic
  signal; the pair is what's actually meaningful for retrieval.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import chromadb
from chromadb.utils import embedding_functions

logger = logging.getLogger("nova.agents.chat.memory")


@dataclass
class RetrievedTurn:
    """A single past exchange retrieved from conversational memory."""
    text: str
    timestamp: str
    session_id: str
    distance: float


class ConversationalMemory:
    """
    Persistent, semantic-search-backed memory of past conversation turns.

    Usage:
        memory = ConversationalMemory()
        memory.store_turn("What's the weather?", "It's 24C, sir.", session_id="s1")
        results = memory.retrieve_relevant("did I ask about the weather earlier?")
        context_block = memory.format_context_block(results)
    """

    # Small, CPU-friendly, 384-dim. Good enough for this scale (single-user
    # conversation history) — retrieval quality here is not the bottleneck.
    DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"
    DEFAULT_COLLECTION_NAME = "chat_history"
    DEFAULT_PERSIST_DIR = "memory/conversational_store"

    def __init__(
        self,
        persist_dir: str | Path = DEFAULT_PERSIST_DIR,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        embedding_model: str = DEFAULT_EMBEDDING_MODEL,
        embedding_device: str = "cpu",
    ) -> None:
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)

        self._embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=embedding_model,
            device=embedding_device,
        )

        self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            embedding_function=self._embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )

        logger.info(
            "ConversationalMemory ready (collection=%s, persist_dir=%s, entries=%d)",
            collection_name,
            self.persist_dir,
            self._collection.count(),
        )

    def store_turn(
        self,
        user_msg: str,
        assistant_msg: str,
        session_id: str = "default",
    ) -> Optional[str]:
        """
        Embed and persist one user+assistant exchange.

        Returns the generated entry id on success, None on failure.
        Failures are logged and swallowed here rather than raised — a failed
        memory write should never take down the conversation turn itself.
        """
        if not user_msg.strip() or not assistant_msg.strip():
            logger.warning("Skipping store_turn: empty user or assistant message.")
            return None

        entry_id = str(uuid.uuid4())
        document = f"User: {user_msg.strip()}\nNova: {assistant_msg.strip()}"
        timestamp = datetime.now(timezone.utc).isoformat()

        try:
            self._collection.add(
                ids=[entry_id],
                documents=[document],
                metadatas=[
                    {
                        "session_id": session_id,
                        "timestamp": timestamp,
                        "user_msg": user_msg.strip(),
                        "assistant_msg": assistant_msg.strip(),
                    }
                ],
            )
        except Exception:
            logger.exception("Failed to store conversation turn in memory.")
            return None

        return entry_id

    def retrieve_relevant(
        self,
        query: str,
        top_k: int = 4,
        max_distance: Optional[float] = None,
    ) -> list[RetrievedTurn]:
        """
        Return the top_k most semantically similar past exchanges to `query`.

        max_distance is an optional cutoff (cosine distance, lower = more
        similar) to filter out weak matches instead of always returning k
        results regardless of relevance. Leave as None to always return up
        to top_k results.
        """
        if not query.strip():
            return []

        # Nothing stored yet — avoid Chroma raising on an empty collection.
        if self._collection.count() == 0:
            return []

        try:
            results = self._collection.query(
                query_texts=[query.strip()],
                n_results=min(top_k, self._collection.count()),
            )
        except Exception:
            logger.exception("Memory retrieval query failed; returning no context.")
            return []

        turns: list[RetrievedTurn] = []
        documents = results.get("documents") or [[]]
        metadatas = results.get("metadatas") or [[]]
        distances = results.get("distances") or [[]]

        for doc, meta, dist in zip(documents[0], metadatas[0], distances[0]):
            if max_distance is not None and dist > max_distance:
                continue
            turns.append(
                RetrievedTurn(
                    text=doc,
                    timestamp=meta.get("timestamp", "unknown"),
                    session_id=meta.get("session_id", "unknown"),
                    distance=dist,
                )
            )

        return turns

    def format_context_block(self, turns: list[RetrievedTurn]) -> str:
        """
        Format retrieved turns as a clearly-delimited block for prompt
        injection, kept separate from live chat history so the model
        doesn't confuse "recalled" with "just said."
        """
        if not turns:
            return ""

        lines = ["# Relevant past context (recalled, not part of this live conversation)"]
        for turn in turns:
            lines.append(f"[{turn.timestamp}]\n{turn.text}")
        return "\n\n".join(lines)

    def count(self) -> int:
        """Number of stored exchange pairs."""
        return self._collection.count()