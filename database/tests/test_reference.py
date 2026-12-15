import json

import pytest

from tsmdb import reference
from tsmdb.reference import ReferenceError, validate


def test_committed_items_file_is_valid_and_canonical():
    records = reference.items()
    assert len(records) > 0
    # save() layout round-trips byte for byte, so hand edits stay in that layout.
    text = reference.ITEMS_FILE.read_text(encoding="utf-8")
    body = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in records)
    assert text == "[\n" + body + "\n]\n"


GOOD = {"item_id": 2, "name": "B", "tags": ["herb"]}


@pytest.mark.parametrize("bad, message", [
    ({"item_id": 2, "name": "B"}, "missing tags"),
    ({**GOOD, "colour": "red"}, "unknown field"),
    ({**GOOD, "required_level": "45"}, "required_level"),
    ({**GOOD, "other_sources": "true"}, "other_sources"),
    ({**GOOD, "used_by": "alchemy"}, "used_by"),
    ({**GOOD, "gathered_by": {"skill": 10}}, "gathered_by"),
    ({**GOOD, "crafted_by": [{"profession": "alchemy", "reagents": [{"item_id": 5}]}]}, "crafted_by"),
    ({**GOOD, "crafted_by": [{"profession": "alchemy", "yields": 0}]}, "crafted_by"),
])
def test_schema_errors(bad, message):
    with pytest.raises(ReferenceError, match=message):
        validate([{"item_id": 1, "name": "A", "tags": []}, bad])


def test_ids_unique_and_sorted():
    with pytest.raises(ReferenceError, match="ascending"):
        validate([GOOD, {"item_id": 1, "name": "A", "tags": []}])
    with pytest.raises(ReferenceError, match="ascending"):
        validate([GOOD, GOOD])


def test_full_record_and_save_round_trip(tmp_path):
    rec = {
        "item_id": 13446, "name": "Major Healing Potion", "tags": ["potion"],
        "produced_by": ["alchemy"], "required_level": 45,
        "crafted_by": [{"profession": "alchemy", "skill": 275, "yields": 1,
                        "reagents": [{"item_id": 13464, "count": 2}]}],
        "notes": "x",
    }
    path = tmp_path / "items.json"
    reference.save([rec, GOOD], path)
    assert reference.items(path) == [GOOD, rec]
