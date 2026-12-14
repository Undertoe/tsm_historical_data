import pytest

from conftest import fixture_files, make_tar, realm_csv
from tsmdb.bundle import read_bundle
from tsmdb.loader import LoadError, load_bundle

B1 = "tsm-forever-us-20261201T000000Z"
B2 = "tsm-forever-us-20261201T060000Z"
B3 = "tsm-forever-us-20261201T120000Z"
PVP = "realm_pvp-horde_items.csv"


def load(con, name, files, **kw):
    return load_bundle(con, read_bundle(make_tar(files, **kw), name))


def count(con, table):
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_full_bundle_loads(con):
    files = fixture_files()
    r = load(con, B1, files)
    data_rows = {n: d.count(b"\n") - 1 for n, d in files.items()}
    assert r.new_scans == 9 and r.reused_scans == 0
    assert count(con, "scans") == 9
    assert count(con, "realm_prices") == sum(v for n, v in data_rows.items() if n.startswith("realm_"))
    assert count(con, "region_prices") == data_rows["region_items.csv"]
    assert count(con, "realm_prices_v") == count(con, "realm_prices")
    assert count(con, "region_prices_v") == count(con, "region_prices")
    realm, realm_type, faction = con.execute(
        f"SELECT realm, realm_type, faction FROM scans WHERE file = '{PVP}'"
    ).fetchone()
    assert (realm, realm_type, faction) == ("pvp-horde", "pvp", "horde")
    # Upstream scan time, not bundle time.
    assert str(con.execute(
        f"SELECT updated_at AT TIME ZONE 'UTC' FROM scans WHERE file = '{PVP}'"
    ).fetchone()[0]) == "2026-11-19 21:25:05"


def test_repeated_files_are_linked_not_reloaded(con):
    files = fixture_files()
    load(con, B1, files)
    rows_before = count(con, "realm_prices")
    changed = dict(files)
    changed[PVP] = realm_csv(["2589,Linen Cloth,10,9,9,8"], "2026-12-02T00:00:00Z")
    r = load(con, B2, changed)
    assert (r.new_scans, r.reused_scans) == (1, 8)
    assert count(con, "scans") == 10
    assert count(con, "realm_prices") == rows_before + 1
    # bundle_files links both bundles to the shared scans.
    assert count(con, "bundle_files") == 18
    assert con.execute(
        "SELECT count(*) FROM bundle_files WHERE bundle = ? AND scan_id IS NOT NULL", [B2]
    ).fetchone()[0] == 9


def test_quoted_names_with_commas_and_quotes(con):
    files = {PVP: realm_csv([
        '1,"Hammer, of Doom",1,1,1,1',
        '2,"BKP 42 ""Ultra""",2,2,2,2',
        "3,,3,0,0,3",
    ])}
    load(con, B1, files)
    names = dict(con.execute("SELECT item_id, name FROM items").fetchall())
    assert names == {1: "Hammer, of Doom", 2: 'BKP 42 "Ultra"'}  # empty name not stored
    # Zeros stored as-is.
    assert con.execute("SELECT min_buyout, recent FROM realm_prices WHERE item_id = 3").fetchone() == (0, 0)
    # Item without a name still appears in the view.
    assert count(con, "realm_prices_v") == 3


def test_missing_column_fails_and_rolls_back(con):
    files = fixture_files()
    files[PVP] = realm_csv(["1,X,1,1,1"], header="itemId,name,marketValue,minBuyout,recent,updatedAt")
    with pytest.raises(LoadError, match="missing: historical"):
        load(con, B1, files)
    for table in ("bundles", "scans", "bundle_files", "realm_prices", "region_prices", "items"):
        assert count(con, table) == 0, table


def test_extra_column_warns_and_loads(con):
    files = {PVP: realm_csv(
        ["1,X,1,1,1,1,99"], header="itemId,name,marketValue,minBuyout,recent,historical,newThing,updatedAt",
    )}
    r = load(con, B1, files)
    assert any("newThing" in w for w in r.warnings)
    assert count(con, "realm_prices") == 1


def test_unknown_file_skipped_with_warning(con):
    files = {PVP: realm_csv(["1,X,1,1,1,1"]), "realm_NEUTRAL_TMP_items.csv": realm_csv(["1,X,1,1,1,1"])}
    r = load(con, B1, files)
    assert any("NEUTRAL_TMP" in w for w in r.warnings)
    assert count(con, "scans") == 1
    assert con.execute(
        "SELECT scan_id FROM bundle_files WHERE file = 'realm_NEUTRAL_TMP_items.csv'"
    ).fetchone() == (None,)


def test_zero_checksum_recorded(con):
    files = {PVP: realm_csv(["1,X,1,1,1,1"])}
    load(con, B1, files, zero=("region_items.csv",))
    assert con.execute(
        "SELECT scan_id FROM bundle_files WHERE file = 'region_items.csv'"
    ).fetchone() == (None,)


def test_mixed_updated_at_fails(con):
    data = b"itemId,name,marketValue,minBuyout,recent,historical,updatedAt\n" \
           b"1,A,1,1,1,1,2026-12-01T00:00:00Z\n2,B,1,1,1,1,2026-12-01T01:00:00Z\n"
    with pytest.raises(LoadError, match="one updatedAt"):
        load(con, B1, {PVP: data})


def test_bad_number_fails(con):
    with pytest.raises(LoadError):
        load(con, B1, {PVP: realm_csv(["1,X,lots,1,1,1"])})
    assert count(con, "bundles") == 0


def test_same_time_different_contents_keeps_both_view_uses_newer(con):
    load(con, B1, {PVP: realm_csv(["1,X,100,1,1,1"])})
    r = load(con, B2, {PVP: realm_csv(["1,X,200,1,1,1"])})
    assert any("same updatedAt" in w for w in r.warnings)
    assert count(con, "scans") == 2
    assert con.execute("SELECT market_value FROM realm_prices_v").fetchall() == [(200,)]


def test_item_name_follows_scan_time_not_load_order(con):
    load(con, B2, {PVP: realm_csv(["1,New Name,1,1,1,1"], "2026-12-02T00:00:00Z")})
    load(con, B1, {PVP: realm_csv(["1,Old Name,1,1,1,1"], "2026-12-01T00:00:00Z")})
    load(con, B3, {PVP: realm_csv(["1,,1,1,1,1"], "2026-12-03T00:00:00Z")})
    assert con.execute("SELECT name FROM items WHERE item_id = 1").fetchone() == ("New Name",)


def test_bundle_meta_recorded(con):
    meta = {
        "id": 42, "created_at": "2026-12-01T00:00:05Z",
        "expires_at": "2027-01-06T00:00:05Z", "workflow_run": {"id": 7},
    }
    load_bundle(con, read_bundle(make_tar({PVP: realm_csv(["1,X,1,1,1,1"])}), B1), meta)
    assert con.execute(
        "SELECT artifact_id, workflow_run_id, artifact_expires_at IS NOT NULL FROM bundles"
    ).fetchone() == (42, 7, True)


def region_csv(rows, updated_at="2026-12-01T08:00:00Z"):
    header = "itemId,name,marketValue,historical,avgSalePrice,saleRate,soldPerDay,updatedAt"
    return ("\n".join([header] + [f"{r},{updated_at}" for r in rows]) + "\n").encode()


def test_region_republish_same_time_keeps_both_timed_by_bundle(con):
    load(con, B1, {"region_items.csv": region_csv(["1,X,100,90,80,0.5,2.0"])})
    r = load(con, B2, {"region_items.csv": region_csv(["1,X,120,90,80,0.5,3.0"])})
    assert not any("same updatedAt" in w for w in r.warnings)  # routine for region
    rows = con.execute(
        "SELECT strftime(observed_at AT TIME ZONE 'UTC', '%H'), market_value, sold_per_day "
        "FROM region_prices_v ORDER BY observed_at"
    ).fetchall()
    assert rows == [("00", 100, 2.0), ("06", 120, 3.0)]


def test_observed_at_is_first_bundle_even_if_loaded_out_of_order(con):
    files = {"region_items.csv": region_csv(["1,X,100,90,80,0.5,2.0"])}
    load(con, B2, files)
    load(con, B1, files)  # older bundle, same file, loaded later
    assert con.execute(
        "SELECT strftime(observed_at AT TIME ZONE 'UTC', '%H') FROM region_prices_v"
    ).fetchall() == [("00",)]
