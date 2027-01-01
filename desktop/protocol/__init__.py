"""Closed v1 wire records. Only decoded, validated objects cross this boundary."""

import json
import re
import struct
from datetime import date, datetime
from pathlib import Path

SPEC = json.loads(Path(__file__).with_name("v1.json").read_bytes())
MAX = 1 << 20
UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
UTC = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"


def matches(rule, value):
    if isinstance(rule, list):
        return any(type(item) is type(value) and item == value for item in rule)
    if isinstance(rule, dict):
        if "items" in rule:
            return (
                type(value) is list
                and rule.get("min", 0) <= len(value) <= rule["max"]
                and all(matches(rule["items"], x) for x in value)
            )
        return (
            type(value) is dict
            and all(
                not k.endswith("?") and (k in rule or k + "?" in rule) for k in value
            )
            and all(
                (k.endswith("?") and k[:-1] not in value)
                or matches(t, value.get(k.rstrip("?")))
                for k, t in rule.items()
            )
        )
    if rule in SPEC["types"]:
        return matches(SPEC["types"][rule], value)
    if rule == "bool":
        return type(value) is bool
    if rule in SPEC["numbers"]:
        lo, hi = SPEC["numbers"][rule]
        return (
            type(value) is int or (rule == "ratio" and type(value) is float)
        ) and lo <= value <= hi
    if type(value) is not str:
        return False
    if rule in SPEC["limits"]:
        return (
            0 < len(value.encode()) <= SPEC["limits"][rule]
            and "\0" not in value
            and (rule != "id" or re.fullmatch("[A-Za-z0-9_-]+", value) is not None)
        )
    if rule == "uuid":
        return bool(re.fullmatch(UUID, value))
    if rule == "utc":
        return bool(re.fullmatch(UTC, value) and datetime.fromisoformat(value))
    return rule == "date" and date.fromisoformat(value).isoformat() == value


def validate(record, session=None):
    if not isinstance(record, dict) or record.get("kind") not in SPEC["kinds"]:
        raise ValueError("Invalid kind")
    kind, name = record["kind"], record.get("name")
    if (
        name not in SPEC[kind]
        or session is not None
        and record.get("sessionId") != session
    ):
        raise ValueError("Unexpected message")
    fields = {
        **SPEC["common"],
        **SPEC["kinds"][kind],
        "kind": [kind],
        "name": [name],
        "payload": SPEC[kind][name],
    }
    if name in SPEC["turn"]:
        fields["turnId"] = "uuid"
    if not matches(fields, record):
        raise ValueError("Invalid record")
    payload = record["payload"]
    if name == "runtime.snapshot" and record["sequence"] != payload["lastSequence"]:
        raise ValueError("Inconsistent snapshot")
    if name == "approval.required" and payload["page"] >= payload["pages"]:
        raise ValueError("Invalid preview page")
    return record


def exact(stream, n):
    buf = bytearray()
    while len(buf) < n:
        part = stream.read(n - len(buf))
        if not part:
            raise EOFError
        buf.extend(part)
    return bytes(buf)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def read(stream):
    (n,) = struct.unpack(">I", exact(stream, 4))
    if not 0 < n <= MAX:
        raise ValueError("Invalid length")
    data = json.loads(exact(stream, n).decode("utf-8"), object_pairs_hook=unique)
    if type(data) is not dict:
        raise ValueError("Invalid object")
    return data


def write(stream, record):
    data = json.dumps(
        record, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    if len(data) > MAX:
        raise ValueError("Frame too large")
    remaining = memoryview(struct.pack(">I", len(data)) + data)
    while remaining:
        n = stream.write(remaining)
        if not n:
            raise BrokenPipeError
        remaining = remaining[n:]
    stream.flush()
