const KEYS = "nuly.keys";

function heldKeys() {
  try {
    return JSON.parse(sessionStorage.getItem(KEYS) || "{}");
  } catch {
    return {};
  }
}

export function rememberKey(id, key) {
  if (!id || !key) return;
  sessionStorage.setItem(KEYS, JSON.stringify({ ...heldKeys(), [id]: key }));
}

export async function request(path, options = {}) {
  const headers = { "content-type": "application/json", accept: "application/json" };
  const room = path.match(/\/api\/colonies\/([^/?]+)/);
  const key = room ? heldKeys()[room[1]] : "";
  if (key) headers["X-Colony-Key"] = key;
  const keeper = sessionStorage.getItem("nuly.keeper");
  if (keeper) headers["X-Keeper-Key"] = keeper;
  const response = await fetch(path, {
    method: options.method || "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  }).catch(() => {
    throw new Error("The hotel could not be reached.");
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const refused = new Error(data.error || "The hotel refused that.");
    refused.status = response.status;
    throw refused;
  }
  return data;
}
