"""Names as the framework writes them."""

from __future__ import annotations

import re

_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    slug = _SLUG.sub("-", name.lower()).strip("-")
    return (slug or "colony")[:32]


def clip(value: str, limit: int) -> str:
    text = " ".join(value.split())
    return text[:limit].strip()
