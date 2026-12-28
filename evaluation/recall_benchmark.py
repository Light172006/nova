"""Time local recall over temporary synthetic records, without any model requests."""
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from agents.chat.memory import ConversationalMemory
from nova.recall import rank_statements


def main():
    rng = Random(7)
    with TemporaryDirectory(prefix="nova-recall-") as root:
        memory = ConversationalMemory(root)
        for count in (1000, 10000, 50000):
            for start in range(memory.count(), count, 500):
                ids = [str(i) for i in range(start, start + 500)]
                messages = [f"I packed notebook {i} for the workshop in room {i}." for i in ids]
                memory._collection.add(
                    ids=ids, documents=messages,
                    metadatas=[{"session_id": "synthetic", "user_msg": s} for s in messages],
                    embeddings=[[rng.random() for _ in range(384)] for _ in ids],
                )
            start = perf_counter()
            notes = memory.user_statements()
            read_ms = (perf_counter() - start) * 1000
            assert len(notes) == count
            samples = []
            for trial in range(5):
                question = f"What did I pack for the workshop in room {count - trial - 1}?"
                with patch("agents.chat.memory.embed", return_value=[rng.random() for _ in range(384)]):
                    start = perf_counter()
                    hits = memory.retrieve_relevant(question, top_k=16, exclude_session="new")
                    assert hits
                    ranked = rank_statements(
                        question, notes, {hit.entry_id: hit.distance for hit in hits}, None, 4
                    )
                    samples.append((perf_counter() - start) * 1000)
                    assert ranked
            print(f"benchmark: records={count} metadata_ms={read_ms:.2f} "
                  f"first_ms={samples[0]:.2f} warm_median_ms={median(samples[1:]):.2f}", flush=True)


if __name__ == "__main__":
    main()
