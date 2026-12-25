"""Turn a raw webhook body into messages and status updates."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

# How far a message has got. Timestamps have one-second precision, so two updates can tie;
# rank cannot. "failed" beats "sent" but loses to proof that the message arrived.
STATUS_RANK = {"sent": 1, "failed": 2, "delivered": 3, "read": 4, "played": 5}


class InvalidPayload(ValueError):
    """The body can never be processed, so retrying is pointless."""


@dataclass(frozen=True)
class Message:
    id: str
    sender: str | None
    type: str
    occurred_at: datetime
    content: dict


@dataclass(frozen=True)
class Status:
    message_id: str
    status: str
    occurred_at: datetime


def parse(body: bytes) -> tuple[list[Message], list[Status]]:
    messages: list[Message] = []
    statuses: list[Status] = []
    try:
        for entry in json.loads(body).get("entry", []):
            for change in entry.get("changes", []):
                if change.get("field") != "messages":
                    continue
                value = change["value"]
                messages += [_message(m) for m in value.get("messages", [])]
                statuses += [_status(s) for s in value.get("statuses", []) if s["status"] in STATUS_RANK]
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError) as e:
        raise InvalidPayload(type(e).__name__) from e
    return messages, statuses


def _message(raw: dict) -> Message:
    return Message(_id(raw), raw.get("from"), raw["type"], _time(raw), raw)


def _status(raw: dict) -> Status:
    return Status(_id(raw), raw["status"], _time(raw))


def _id(raw: dict) -> str:
    if not isinstance(raw["id"], str) or not raw["id"]:
        raise ValueError("id")
    return raw["id"]


def _time(raw: dict) -> datetime:
    return datetime.fromtimestamp(int(raw["timestamp"]), UTC)
