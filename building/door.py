"""The MCP door every building can share: it hears a request, and asks the building only who enters, what it offers and what a call does."""

from __future__ import annotations

from building import __version__
from building.mcp import MAX_BATCH, OFFERED, PROTOCOL, error, ok, refused


class Unknown(Exception):
    """No tool by that name."""


class NotSaid(Exception):
    """A call that is not written right, in words for whoever made it."""


def said(text: str, result: dict | None = None) -> dict:
    """What a call gives back: the words, and the same as data for a program that asks for it."""
    return {"content": [{"type": "text", "text": text}], "structuredContent": result or {}}


class Door:
    """One request at a building's door. A kind writes enter, tools and call."""

    server = "NullColony"
    refusals: tuple = ()  # what the kind raises when it says no

    def __init__(self, compact: bool = False):
        self.compact = compact

    def enter(self, name: str) -> tuple[str, dict]:
        """(their ID, what the welcome says: instructions, and any key of the kind's own)."""
        raise NotImplementedError

    def tools(self) -> list[dict]:
        raise NotImplementedError

    def call(self, tool: str, given: dict) -> dict:
        """said(...), or raises one of refusals, or Unknown."""
        raise NotImplementedError

    def end(self, result: dict) -> None:
        """Once for each request, however many calls it held."""

    def answer(self, message) -> tuple[dict | None, str | None]:
        """(reply, ID to set as the session). A notification gets no reply."""
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            return error(None, -32600, "Invalid request"), None
        req_id, method = message.get("id"), message["method"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if method.startswith("notifications/"):
            return None, None
        if method == "ping":
            return ok(req_id, {}), None
        if method in ("resources/list", "prompts/list"):
            return ok(req_id, {method.split("/")[0]: []}), None
        if method == "tools/call":
            return self._called(req_id, params), None
        try:
            if method == "initialize":
                info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
                asked = str(params.get("protocolVersion") or "")
                ident, welcome = self.enter(str(info.get("name") or "guest"))
                return ok(req_id, {
                    "protocolVersion": asked if asked in OFFERED else PROTOCOL,
                    "capabilities": {"tools": {"listChanged": True}},
                    "serverInfo": {"name": self.server, "version": __version__},
                    **welcome,
                }), ident
            if method == "tools/list":
                return ok(req_id, {"tools": self.tools()}), None
        except self.refusals as exc:
            return error(req_id, getattr(exc, "code", -32001), str(exc)), None
        return error(req_id, -32601, "Method not found"), None

    def _called(self, req_id, params: dict) -> dict:
        given = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            result = self._batch(given) if params.get("name") == "batch" else self.call(params.get("name"), given)
        except Unknown:
            return error(req_id, -32602, "Unknown tool")
        except (NotSaid, *self.refusals) as exc:
            return refused(req_id, str(exc))
        self.end(result)
        if self.compact:
            # A short reply keeps its words and drops the copy of them as data.
            result.pop("structuredContent", None)
        return ok(req_id, result)

    def _batch(self, given: dict) -> dict:
        """Several calls in one, in order. It stops at the first that fails."""
        calls = given.get("calls")
        if not isinstance(calls, list) or not 1 <= len(calls) <= MAX_BATCH:
            raise NotSaid(f"Pass calls: a list of 1 to {MAX_BATCH} tool calls.")
        done, lines = [], []
        for index, call in enumerate(calls, start=1):
            tool = call.get("tool") if isinstance(call, dict) else None
            inner = call.get("arguments") if isinstance(call, dict) and isinstance(call.get("arguments"), dict) else {}
            if given.get("id") and "id" not in inner:
                inner = {**inner, "id": given["id"]}
            try:
                if not isinstance(tool, str) or tool == "batch":
                    raise NotSaid("Each call needs a tool, and a batch cannot hold a batch.")
                result = self.call(tool, inner)
            except (Unknown, NotSaid, *self.refusals) as exc:
                why = str(exc) or "Unknown tool."
                done.append({"tool": tool, "error": why})
                lines.append(f"{index}. {tool} failed: {why} Stopped here.")
                break
            done.append({"tool": tool, "result": result["structuredContent"]})
            lines.append(f"{index}. {tool}: " + "\n".join(part["text"] for part in result["content"]))
        return said("\n".join(lines), {"calls": done})
