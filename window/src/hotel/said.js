// Said once: a day, and who speaks, for as long as the next line has the same.
const CLOSE_MS = 5 * 60_000;

const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());

export function dayOf(at, now = new Date()) {
  const date = new Date(at);
  const ago = Math.round((midnight(now) - midnight(date)) / 86_400_000);
  if (ago === 0) return "Today";
  if (ago === 1) return "Yesterday";
  const year = date.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return date.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year });
}

export const clock = (at) => new Date(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

// The hotel sends a room's newest lines. What was read stays, with the new ones after it. When none of it is
// among the newest, lines in between were missed, so it starts again from the newest.
export function carryOn(read, newest) {
  const sent = new Set(newest.map((line) => line.id));
  return read.some((line) => sent.has(line.id)) ? [...read.filter((line) => !sent.has(line.id)), ...newest] : newest;
}

// Each line of a chat, with its day when the day is new, and whether it goes on under the name above it.
export function saidOnce(lines) {
  let before = null;
  return lines.map((item) => {
    const day = dayOf(item.at);
    const newDay = !before || dayOf(before.at) !== day;
    const follows = !newDay && item.by === before.by && (item.to ?? "") === (before.to ?? "")
      && new Date(item.at) - new Date(before.at) < CLOSE_MS;
    before = item;
    return { item, day: newDay ? day : "", follows };
  });
}

// A guest's coin, in the chat and in the list.
export const initials = (name) => name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? "").join("") || "·";
