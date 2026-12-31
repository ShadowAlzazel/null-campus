"""The MCP door every building can share: it hears a request, and asks the building only who enters, what it offers and what a call does."""

from __future__ import annotations

from building import __version__
from building.mcp import OFFERED, PROTOCOL, error, ok, refused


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
    gone: dict = {}  # a tool that was here once, and what does its work now. No one tool does what batch did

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
        tool, given = params.get("name"), params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            if not isinstance(tool, str):
                raise Unknown
            if tool == "batch" or tool in self.gone:
                raise NotSaid(self._pointer(tool))
            result = self.call(tool, given)
        except Unknown:
            return error(req_id, -32602, "Unknown tool")
        except (NotSaid, *self.refusals) as exc:
            return refused(req_id, str(exc))
        if self.compact:
            # A short reply keeps its words and drops the copy of them as data.
            result.pop("structuredContent", None)
        return ok(req_id, result)

    def _pointer(self, tool: str) -> str:
        """What an agent with an old list of tools is told, so it can go on without connecting again."""
        now = "Make one call for each thing" if tool == "batch" else f"Use {self.gone[tool]}"
        return f"There is no {tool} here any more. {now}. The tools are {', '.join(listed['name'] for listed in self.tools())}."
