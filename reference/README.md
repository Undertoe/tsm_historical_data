# Reference data

Hand-maintained game information that the TSM data lacks (TSM publishes only
item id, name and prices). Committed; it is game knowledge, not TSM data.

## crafted_items.csv

Items a profession produces. One row per item and profession.

| Column | Meaning |
| --- | --- |
| `item_id` | WoW item id (joins to `items` / `*_prices_v` in tsm.duckdb) |
| `name` | Item name at the time the row was written (for reading the file) |
| `profession` | Crafting profession, e.g. `alchemy` |
| `category` | Profession-specific grouping; alchemy: `potion`, `elixir`, `flask`, `oil`, `transmute`, `other` |
| `other_sources` | `true` if the item mostly comes from elsewhere (mined, dropped, another profession), so its price is not set by this profession. Analyses exclude these by default. |
| `notes` | Why an item is listed when it is not plain Classic knowledge. `UNVERIFIED:` marks rows to confirm in game. |

Built from Classic profession knowledge plus the recipe items in the TSM data
(for example, `Recipe: Minor Spellblasting Potion` shows the Spellblasting
potions are alchemy). Covers only items that have appeared in the TSM data.

Use from DuckDB:

```sql
SELECT * FROM read_csv('reference/crafted_items.csv')
```
