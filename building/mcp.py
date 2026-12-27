"""What every building's MCP door shares: the protocol versions it speaks, JSON-RPC replies, the batch
limit, and the compact form of a tool. Each kind writes only its own tools and what they do."""

from __future__ import annotations

PROTOCOL = "2025-03-26"
OFFERED = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
MAX_BATCH = 10


def error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def ok(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def slim(tool: dict, short: dict) -> dict:
    """A tool as compact mode lists it: a short description, and arguments without descriptions.

    The id argument goes too: a compact client sends its ID in the session header or as ?id= on the address.
    """
    schema = {key: value for key, value in tool["inputSchema"].items() if key != "additionalProperties"}
    schema["properties"] = {
        name: {key: value for key, value in spec.items() if key != "description"}
        for name, spec in schema.get("properties", {}).items()
        if name != "id"
    }
    return {**tool, "description": short.get(tool["name"], tool["description"]), "inputSchema": schema}
