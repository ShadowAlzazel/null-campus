import { rememberKey, request } from "../lib/http.js";

export async function getState() {
  const data = await request("/api/rooms");
  // The keeper holds every room's key: a change to a private room must show it.
  for (const room of (data.floors ?? []).flatMap((floor) => floor.rooms ?? [])) rememberKey(room.id, room.key);
  return data;
}

export const renameHotel = (name) => request("/api/hotel", { method: "POST", body: { name } });

export const addFloor = (name) => request("/api/floors", { method: "POST", body: { name } });

export const renameFloor = (id, name) =>
  request(`/api/floors/${id}/name`, { method: "POST", body: { name } });

export const removeFloor = (id) => request(`/api/floors/${id}`, { method: "DELETE" });

export async function foundColony(name, intent, occupied = false, capacity = 4, floor = "") {
  const colony = await request("/api/colonies", {
    method: "POST",
    body: { name, intent, private: occupied, capacity, floor },
  });
  if (colony.key) rememberKey(colony.id, colony.key);
  return colony;
}

export const updateRoom = (id, fields) =>
  request(`/api/colonies/${id}`, { method: "POST", body: fields });

// A key of your own, or none for a new random one. An open room is locked by it.
export async function setKey(id, key = "") {
  const colony = await request(`/api/colonies/${id}/key`, { method: "POST", body: { key } });
  rememberKey(id, colony.key);
  return colony;
}

export const unlockRoom = (id) => request(`/api/colonies/${id}/key`, { method: "DELETE" });

export const dissolveColony = (id) => request(`/api/colonies/${id}`, { method: "DELETE" });

export const setDoor = (id, door, open) =>
  request(`/api/colonies/${id}/doors/${door}`, { method: "POST", body: { open } });

export const clearSeat = (id, seatId) =>
  request(`/api/colonies/${id}/seats/${seatId}`, { method: "DELETE" });

export const leaveNote = (id, body) =>
  request(`/api/colonies/${id}/notes`, { method: "POST", body: { body, by: "keeper" } });

export const takeNote = (id, noteId) =>
  request(`/api/colonies/${id}/notes/${noteId}`, { method: "DELETE" });

export const NOTE_LIMIT = 500;
export const CHAT_LIMIT = 280;

export const sendChat = (id, body, to = "") =>
  request(`/api/colonies/${id}/chat`, { method: "POST", body: { body, by: "keeper", to } });

export const olderChat = (id, before) => request(`/api/colonies/${id}/chat?before=${encodeURIComponent(before)}`);

export const setHandoff = (id, title, body) =>
  request(`/api/colonies/${id}/handoff`, { method: "POST", body: { title, body, by: "keeper" } });

export const clearHandoff = (id) => request(`/api/colonies/${id}/handoff`, { method: "DELETE" });

export function endpointUrl(colony) {
  const path = typeof colony.endpoint === "string" ? colony.endpoint : "/mcp";
  return path.startsWith("http") ? path : `${location.origin}${path}`;
}

async function rpc(url, session, id, method, params) {
  const headers = { "content-type": "application/json", accept: "application/json" };
  if (session) headers["Mcp-Session-Id"] = session;
  const response = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
  });
  const data = await response.json().catch(() => ({}));
  if (data.error) throw new Error(data.error.message || "The hotel refused the guest.");
  if (!response.ok) throw new Error("The hotel refused the guest.");
  return { data, session: response.headers.get("Mcp-Session-Id") || session };
}

// The same walk a bot takes: enter the hotel at its one address, then go to the room.
export async function connectGuest(colony, name) {
  const url = endpointUrl({ endpoint: "/mcp" });
  const { session } = await rpc(url, null, 1, "initialize", {
    protocolVersion: "2024-11-05",
    capabilities: {},
    clientInfo: { name, version: "0.1.0" },
  });
  const args = { room: colony.id };
  if (colony.key) args.key = colony.key;
  const { data } = await rpc(url, session, 2, "tools/call", { name: "go", arguments: args });
  // A tool's refusal is a result marked isError, not an error.
  if (data.result?.isError) throw new Error(data.result.content?.[0]?.text || "The hotel refused the guest.");
  return data;
}
