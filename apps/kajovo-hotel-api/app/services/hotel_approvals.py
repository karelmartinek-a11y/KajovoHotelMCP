"""One-shot transfer between the owner's ChatGPT grant and their signed CML session.

There is deliberately no background executor. Only a separate, signed owner
request can run the exact SDK handler, under its own current CML permissions.
"""
import asyncio
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from jsonschema import Draft202012Validator
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, UUID4
from typing import Literal

GUARDED = frozenset({
    "hotel_process_log_get", "hotel_breakfast_sync_get", "hotel_breakfast_imports_list",
    "hotel_whatsapp_get", "hotel_whatsapp_preview", "hotel_whatsapp_set",
    "hotel_smtp_get", "hotel_smtp_status", "hotel_smtp_sender_set", "hotel_smtp_configure",
    "hotel_smtp_test", "breakfast_lighting_get", "breakfast_lighting_set",
})
REVIEW = "hotel_cml_request_review"
TTL = 300
CAPACITY = 32


class Pending(BaseModel):
    status: Literal["hotel_cml_approval_required"]
    ref: UUID4
    performed: Literal[False]
    instructions: str


def with_pending(schema: dict) -> dict:
    # Preserve the SDK's root references while describing both legal outcomes.
    direct = dict(schema)
    definitions = direct.pop("$defs", {})
    return {"type": "object", "$defs": definitions, "anyOf": [direct, Pending.model_json_schema()]}


@dataclass(repr=False)
class Request:
    digest: str
    name: str
    encoded: str
    id: UUID = field(default_factory=uuid4)
    expires: float = field(default_factory=lambda: monotonic() + TTL)
    state: str = "pending"
    confirmation: UUID | None = None
    result: Any = None


@lru_cache(maxsize=32)
def _validator(schema: str):
    return Draft202012Validator({**json.loads(schema), "additionalProperties": False},
                                format_checker=Draft202012Validator.FORMAT_CHECKER)


class Approvals:
    def __init__(self):
        self.items: dict[UUID, Request] = {}
        self.lock = Lock()

    def expire(self):
        with self.lock:
            for ref in list(self.items):
                if self.items[ref].expires <= monotonic():
                    del self.items[ref]

    def submit(self, digest, name, args, schema):
        if not digest or name not in GUARDED:
            raise ToolError("hotel_scope_denied")
        encoded = json.dumps(args, sort_keys=True, ensure_ascii=False, allow_nan=False)
        # Do not let a request change how the signed review displays argument order.
        if (len(encoded.encode()) > 8192 or re.search(r"[\u202a-\u202e\u2066-\u2069]", encoded)
                or not _validator(json.dumps(schema)).is_valid(args)):
            raise ToolError("hotel_invalid_arguments")
        self.expire()
        with self.lock:
            for item in self.items.values():
                if (item.digest, item.name, item.encoded) == (digest, name, encoded):
                    if item.state == "completed":
                        del self.items[item.id]
                        return item.result
                    if item.state != "pending":
                        raise ToolError(f"hotel_cml_{item.state} {item.id}. Neopakuj zápis. Ověř účtenku.")
                    break
            else:
                if len(self.items) >= CAPACITY:
                    raise ToolError("hotel_cml_busy")
                item = Request(digest, name, encoded)
                self.items[item.id] = item
                asyncio.get_running_loop().call_later(TTL + 1, self.expire)
            pending = Pending(
                status="hotel_cml_approval_required", ref=item.id, performed=False,
                instructions="Neprovedeno. Vlastník musí do pěti minut od zadání osobně zkontrolovat a povolit "
                "požadavek v KájovoCML → Hotel → Přehled → Nástroje MCP → ChatGPT. Až po potvrzení "
                "vyzvedni výsledek stejným nástrojem s totožnými argumenty.",
            )
            return CallToolResult(
                content=[TextContent(type="text", text=pending.model_dump_json())],
                structuredContent=pending.model_dump(mode="json"),
            )

    def lookup(self, ref):
        self.expire()
        with self.lock:
            if ref not in self.items:
                raise ToolError("hotel_cml_request_unavailable")
            return self.items[ref]

    def review(self, item, action, confirmation):
        with self.lock:
            if self.items.get(item.id) is not item or item.expires <= monotonic() or item.state != "pending":
                raise ToolError("hotel_cml_request_unavailable")
            if action == "inspect":
                item.confirmation = uuid4()
                return {"state": item.state, "tool": item.name, "arguments": json.loads(item.encoded),
                        "confirmation": str(item.confirmation)}
            if not confirmation or item.confirmation != confirmation:
                raise ToolError("hotel_cml_review_required")
            item.confirmation = None
            if action == "cancel":
                item.state = "cancelled"
                return {"state": item.state}
            if action != "execute":
                raise ToolError("hotel_cml_invalid_action")
            item.state = "running"
            return None

    def finish(self, item, result=None):
        with self.lock:
            item.result = result
            item.state = "completed" if result is not None else "unconfirmed"
