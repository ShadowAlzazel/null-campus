"""What every building's MCP door shares: the protocol versions it speaks, JSON-RPC replies, refusals, the
batch limit, and the short form of a tool. Each kind writes only its own tools and what they do."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

PROTOCOL = "2025-03-26"
OFFERED = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
MAX_BATCH = 10

# Apps read these to decide which calls to ask their person about.
READS = {"readOnlyHint": True}
ADDS = {"readOnlyHint": False, "destructiveHint": False}
ERASES = {"readOnlyHint": False, "destructiveHint": True}


def error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def ok(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def refused(req_id, message: str) -> dict:
    """A tool's no, as MCP asks for it: a result the model is shown. A protocol error may never reach it."""
    return ok(req_id, {"content": [{"type": "text", "text": message}], "isError": True})


def turned_away(req_id, method, code: int, message: str) -> dict:
    """A no to any request: a result when a tool was called, a protocol error for the rest."""
    return refused(req_id, message) if method == "tools/call" else error(req_id, code, message)


def why_failed(reply: dict | None) -> str:
    """What a tool call's reply says went wrong, or "" when nothing did."""
    if reply is None:
        return "No reply."
    if "error" in reply:
        return reply["error"]["message"]
    if reply["result"].get("isError"):
        return "\n".join(part["text"] for part in reply["result"]["content"])
    return ""


def is_short(path: str) -> bool:
    """Short tool lists and replies, unless the address says ?compact=0."""
    asked = parse_qs(urlparse(path).query).get("compact") or [""]
    return asked[0].strip().lower() not in ("0", "false", "no")


def marked(tools: list[dict], marks: dict) -> list[dict]:
    """The tools with their marks. A tool without one is a mistake, so it fails at start."""
    return [{**tool, "annotations": marks[tool["name"]]} for tool in tools]


def slim(tool: dict, short: dict) -> dict:
    """A tool as short mode lists it: a short description, and arguments without descriptions."""
    schema = {key: value for key, value in tool["inputSchema"].items() if key != "additionalProperties"}
    schema["properties"] = {
        name: {key: value for key, value in spec.items() if key != "description"}
        for name, spec in schema.get("properties", {}).items()
    }
    return {**tool, "description": short.get(tool["name"], tool["description"]), "inputSchema": schema}
