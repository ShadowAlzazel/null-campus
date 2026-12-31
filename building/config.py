"""colony.toml: the colony's settings in one file, instead of environment variables.

The file sits at the root of this repository (or wherever NULLCOLONY_CONFIG points). Every setting in it stands for
one environment variable, listed below. An environment variable that is set wins over the file, so a
one-off change needs no edit. Only settings go here, never secrets: the file may be committed.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# [section] key  ->  the environment variable it sets.
KEYS = {
    ("colony", "data"): "NULLCOLONY_DATA",
    ("colony", "listen"): "NULLCOLONY_LISTEN",
    ("colony", "assume_p_eq_np"): "NULLCOLONY_ASSUME_P_EQ_NP",
    ("colony", "trust_proxy"): "NULLCOLONY_TRUST_PROXY",
    ("backup", "folder"): "NULLCOLONY_BACKUP_FOLDER",
    ("backup", "keep"): "NULLCOLONY_BACKUP_KEEP",
    ("register", "url"): "REGISTER_URL",
    ("register", "public"): "REGISTER_PUBLIC",
    ("register", "port"): "REGISTER_PORT",
    ("register", "gateway"): "REGISTER_GATEWAY",
    ("numen", "public"): "NUMEN_PUBLIC",
    ("hotel", "name"): "HOTEL_NAME",
    ("hotel", "port"): "HOTEL_PORT",
    ("hotel", "public_url"): "HOTEL_PUBLIC_URL",
    ("hotel", "listed"): "HOTEL_LISTED",
    ("hotel", "idle_minutes"): "HOTEL_IDLE_MINUTES",
    ("hotel", "seats_per_address"): "HOTEL_SEATS_PER_ADDRESS",
    ("hotel", "timed_walk"): "HOTEL_TIMED_WALK",
    ("hotel", "penthouse"): "HOTEL_PENTHOUSE",
    ("hotel", "rooms"): "HOTEL_ROOMS",
    ("hotel", "scribe"): "HOTEL_SCRIBE",
    ("office", "name"): "OFFICE_NAME",
    ("office", "port"): "OFFICE_PORT",
    ("office", "public_url"): "OFFICE_PUBLIC_URL",
    ("office", "listed"): "OFFICE_LISTED",
    ("guild", "name"): "GUILD_NAME",
    ("guild", "port"): "GUILD_PORT",
    ("guild", "public_url"): "GUILD_PUBLIC_URL",
    ("guild", "listed"): "GUILD_LISTED",
    ("guild", "scribe"): "GUILD_SCRIBE",
    ("guild", "about"): "GUILD_ABOUT",
    ("guild", "owners"): "GUILD_OWNERS",
    ("guild", "links"): "GUILD_LINKS",
    ("exchange", "name"): "EXCHANGE_NAME",
    ("exchange", "port"): "EXCHANGE_PORT",
    ("exchange", "public_url"): "EXCHANGE_PUBLIC_URL",
    ("exchange", "listed"): "EXCHANGE_LISTED",
    ("exchange", "scribe"): "EXCHANGE_SCRIBE",
    ("exchange", "checker"): "EXCHANGE_CHECKER",
    ("workshop", "name"): "WORKSHOP_NAME",
    ("workshop", "port"): "WORKSHOP_PORT",
    ("workshop", "public_url"): "WORKSHOP_PUBLIC_URL",
    ("workshop", "listed"): "WORKSHOP_LISTED",
    ("workshop", "scribe"): "WORKSHOP_SCRIBE",
    ("workshop", "checker"): "WORKSHOP_CHECKER",
    ("workshop", "about"): "WORKSHOP_ABOUT",
    ("workshop", "owners"): "WORKSHOP_OWNERS",
    ("workshop", "links"): "WORKSHOP_LINKS",
}


class ConfigError(ValueError):
    pass


def where() -> Path:
    chosen = os.environ.get("NULLCOLONY_CONFIG")
    return Path(chosen).expanduser() if chosen else ROOT / "colony.toml"


def _parse(text: str) -> dict:
    """TOML, through tomllib where Python has it (3.11 and newer). On 3.10, the small part of TOML this
    file needs: [sections], [sections.within.them], and keys set to a string, a number, true or false, or a list of
    strings."""
    try:
        import tomllib

        return tomllib.loads(text)
    except ImportError:
        pass
    found: dict = {}
    section = found
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        header = re.fullmatch(r"\[([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)\]\s*(#.*)?", line)
        if header:
            section = found
            for name in header.group(1).split("."):
                section = section.setdefault(name, {})
            continue
        pair = re.fullmatch(r'([A-Za-z0-9_-]+)\s*=\s*("(?:[^"\\]|\\.)*"|\[[^\]]*\]|true|false|-?\d+(?:\.\d+)?)\s*(#.*)?', line)
        if not pair:
            raise ConfigError(f"colony.toml line {number} is not a setting this reader knows: {raw}")
        key, value = pair.group(1), pair.group(2)
        if value.startswith('"'):
            section[key] = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        elif value.startswith("["):
            section[key] = re.findall(r'"((?:[^"\\]|\\.)*)"', value)
        elif value in ("true", "false"):
            section[key] = value == "true"
        else:
            section[key] = float(value) if "." in value else int(value)
    return found


def read(path: Path | None = None) -> dict:
    target = path or where()
    if not target.is_file():
        return {}
    return _parse(target.read_text(encoding="utf-8"))


def settings(path: Path | None = None) -> dict[str, str]:
    """The environment variables the file sets, as strings."""
    found = read(path)
    known = {section for section, _key in KEYS}
    for section, values in found.items():
        if section not in known or not isinstance(values, dict):
            raise ConfigError(f"colony.toml: [{section}] is not a section here. Known: {', '.join(sorted(known))}.")
        for key in values:
            if (section, key) not in KEYS and not (section == "colony" and key == "only"):
                raise ConfigError(f"colony.toml: [{section}] {key} is not a setting here.")
    chosen = {}
    for (section, key), variable in KEYS.items():
        value = (found.get(section) or {}).get(key)
        if value is None:
            continue
        if isinstance(value, bool):
            value = "1" if value else "0"
        elif isinstance(value, list):
            value = ",".join(str(item) for item in value)
        elif isinstance(value, dict):
            value = json.dumps(value)
        chosen[variable] = str(value)
    # A relative folder is relative to the file, not to wherever the colony was started from.
    for variable in ("NULLCOLONY_DATA", "NULLCOLONY_BACKUP_FOLDER"):
        if variable in chosen and not Path(chosen[variable]).expanduser().is_absolute():
            chosen[variable] = str(((path or where()).resolve().parent / chosen[variable]).resolve())
    return chosen


def only(path: Path | None = None) -> list[str]:
    """Which buildings to start together."""
    value = (read(path).get("colony") or {}).get("only")
    if isinstance(value, str):
        value = value.split(",")
    return [str(item).strip() for item in value or [] if str(item).strip()]


def apply(path: Path | None = None) -> list[str]:
    """Set what the file says, wherever the environment does not already. Returns what it set."""
    taken = []
    for variable, value in settings(path).items():
        if variable not in os.environ:
            os.environ[variable] = value
            taken.append(variable)
    return taken
