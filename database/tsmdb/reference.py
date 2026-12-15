"""Hand-maintained item reference data: reference/items.json.

A JSON list of item records sorted by item_id, one record per line. Only
item_id, name and tags are required; every other field is present only when
known. Facts are stored, not derived (e.g. used_by and produced_by are written
down even once recipes are known).

    {"item_id": 13446, "name": "Major Healing Potion", "tags": ["potion"],
     "produced_by": ["alchemy"], "required_level": 45,
     "crafted_by": [{"profession": "alchemy", "skill": 275, "yields": 1,
                     "reagents": [{"item_id": 13464, "count": 2}]}],
     "gathered_by": {"profession": "herbalism", "skill": 260},
     "other_sources": true, "used_by": ["alchemy"], "notes": "..."}
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import REPO_ROOT

ITEMS_FILE = REPO_ROOT / "reference" / "items.json"


class ReferenceError(ValueError):
    """items.json does not match the schema; the message names the record."""


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x for x in v)


def _check_reagents(v) -> bool:
    return isinstance(v, list) and all(
        isinstance(r, dict) and set(r) == {"item_id", "count"}
        and _is_int(r["item_id"]) and _is_int(r["count"]) and r["count"] >= 1
        for r in v
    )


def _check_crafted_by(v) -> bool:
    if not isinstance(v, list):
        return False
    for c in v:
        if not isinstance(c, dict) or "profession" not in c:
            return False
        if set(c) - {"profession", "skill", "yields", "reagents"}:
            return False
        if not isinstance(c["profession"], str) or not c["profession"]:
            return False
        if "skill" in c and not (_is_int(c["skill"]) and c["skill"] >= 0):
            return False
        if "yields" in c and not (_is_int(c["yields"]) and c["yields"] >= 1):
            return False
        if "reagents" in c and not _check_reagents(c["reagents"]):
            return False
    return True


def _check_gathered_by(v) -> bool:
    return (
        isinstance(v, dict) and "profession" in v and not set(v) - {"profession", "skill"}
        and isinstance(v["profession"], str) and bool(v["profession"])
        and ("skill" not in v or (_is_int(v["skill"]) and v["skill"] >= 0))
    )


FIELDS = {
    "item_id": lambda v: _is_int(v) and v > 0,
    "name": lambda v: isinstance(v, str) and bool(v),
    "tags": _str_list,
    "produced_by": _str_list,
    "used_by": _str_list,
    "required_level": lambda v: _is_int(v) and v >= 1,
    "other_sources": lambda v: isinstance(v, bool),
    "gathered_by": _check_gathered_by,
    "crafted_by": _check_crafted_by,
    "notes": lambda v: isinstance(v, str),
}
REQUIRED = ("item_id", "name", "tags")


def validate(records) -> None:
    if not isinstance(records, list):
        raise ReferenceError("items.json must be a JSON list of records")
    previous = 0
    for i, rec in enumerate(records):
        where = f"record {i}" + (f" (item_id {rec.get('item_id')})" if isinstance(rec, dict) else "")
        if not isinstance(rec, dict):
            raise ReferenceError(f"{where}: not an object")
        missing = [k for k in REQUIRED if k not in rec]
        if missing:
            raise ReferenceError(f"{where}: missing {', '.join(missing)}")
        unknown = sorted(set(rec) - set(FIELDS))
        if unknown:
            raise ReferenceError(f"{where}: unknown field(s) {', '.join(unknown)}")
        for key, value in rec.items():
            if not FIELDS[key](value):
                raise ReferenceError(f"{where}: bad value for {key}: {value!r}")
        if rec["item_id"] <= previous:
            raise ReferenceError(f"{where}: item_ids must be unique and ascending")
        previous = rec["item_id"]


def items(path: str | Path | None = None) -> list[dict]:
    """All item records, validated."""
    records = json.loads(Path(path or ITEMS_FILE).read_text(encoding="utf-8"))
    validate(records)
    return records


def save(records: list[dict], path: str | Path | None = None) -> None:
    """Validate and write records in the canonical layout (sorted, one per line)."""
    records = sorted(records, key=lambda r: r["item_id"])
    validate(records)
    body = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in records)
    Path(path or ITEMS_FILE).write_text("[\n" + body + "\n]\n", encoding="utf-8")
