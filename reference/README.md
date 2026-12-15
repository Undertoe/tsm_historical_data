# Reference data

Hand-maintained game information that the TSM data lacks (TSM publishes only
item id, name and prices). Committed; it is game knowledge, not TSM data.

## items.json

A JSON list of item records, sorted by `item_id`, one record per line. Only
`item_id`, `name` and `tags` are required; every other field appears only when
known. Facts are stored, never derived by code: `used_by` and `produced_by`
are written down even where a recipe would imply them.

| Field | Meaning |
| --- | --- |
| `item_id` | WoW item id (joins to `items` / `*_prices_v` in tsm.duckdb) |
| `name` | Item name when the record was written (for reading the file) |
| `tags` | What the item is; the first tag is its category, e.g. `potion`, `elixir`, `flask`, `oil`, `transmute`, `other`, `herb` |
| `produced_by` | Professions that make the item, e.g. `["alchemy"]` |
| `used_by` | Professions that consume the item, e.g. herbs: `["alchemy"]` |
| `required_level` | Character level needed to use the item. So far only potions and elixirs at about level 30 and up (from saved WoW Forever item database pages, 2026-12-14) |
| `other_sources` | `true` if the item mostly comes from elsewhere (mined, dropped, another profession), so its price is not set by the producing profession. Analyses exclude these by default |
| `gathered_by` | `{"profession": "herbalism", "skill": 260}`: how it is gathered and the skill needed |
| `crafted_by` | Recipes, once verified: `[{"profession", "skill", "yields", "reagents": [{"item_id", "count"}]}]` |
| `notes` | Provenance. `UNVERIFIED:` marks rows still to confirm |

Example:

```json
{"item_id": 13464, "name": "Golden Sansam", "tags": ["herb"], "used_by": ["alchemy"], "gathered_by": {"profession": "herbalism", "skill": 260}}
```

The schema is checked by `tsmdb.reference` (and by the test suite in CI):
unknown fields, wrong types and unsorted or duplicate ids are errors.

```python
from tsmdb import reference
records = reference.items()           # validated list of dicts
reference.save(records)               # validate and write back in the canonical layout
```

Herb `gathered_by` skills come from Classic herbalism knowledge and are not yet
verified against a Forever source; Forever-only herbs are not in the file yet.
