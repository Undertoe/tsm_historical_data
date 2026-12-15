"""The update command end to end, with GitHub faked."""

import json

import duckdb
import pytest

import tsmdb
from conftest import fixture_files, make_tar, make_zip, realm_csv
from tsmdb import github, schema, update

B1 = "tsm-forever-us-20261201T000000Z"
B2 = "tsm-forever-us-20261201T060000Z"
PVP = "realm_pvp-horde_items.csv"


def artifact(id_, name, expired=False):
    return {
        "id": id_, "name": name, "expired": expired,
        "archive_download_url": f"https://example.invalid/{id_}/zip",
        "created_at": "2026-12-01T00:00:00Z", "expires_at": "2027-01-06T00:00:00Z",
        "workflow_run": {"id": 1000 + id_},
    }


@pytest.fixture
def fake_github(monkeypatch):
    """Artifacts served from a dict: {artifact dict, zip bytes}."""
    state = {"artifacts": [], "zips": {}, "downloads": []}

    def list_artifacts(repo, token, api=github.API):
        return state["artifacts"]

    def download_artifact(a, token):
        state["downloads"].append(a["name"])
        return state["zips"][a["id"]]

    monkeypatch.setattr(github, "list_artifacts", list_artifacts)
    monkeypatch.setattr(github, "download_artifact", download_artifact)

    def add(id_, name, files=None, expired=False, zip_bytes=None):
        state["artifacts"].append(artifact(id_, name, expired))
        tar = make_tar(files or fixture_files())
        state["zips"][id_] = zip_bytes if zip_bytes is not None else make_zip({name + ".tar.xz": tar})

    state["add"] = add
    return state


def run(data_dir, **kw):
    return update.run(str(data_dir), download=kw.get("download", True), rebuild=kw.get("rebuild", False))


def db_count(data_dir, table):
    with duckdb.connect(str(data_dir / "tsm.duckdb"), read_only=True) as c:
        return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_downloads_all_missing_and_loads(data_dir, fake_github, capsys):
    fake_github["add"](1, B1)
    fake_github["add"](2, B2, {PVP: realm_csv(["1,X,1,1,1,1"])})
    assert run(data_dir) == 0
    bundles = data_dir / "bundles"
    assert sorted(p.name for p in bundles.iterdir()) == sorted([
        B1 + ".tar.xz", B1 + ".meta.json", B2 + ".tar.xz", B2 + ".meta.json",
    ])
    assert json.loads((bundles / (B1 + ".meta.json")).read_text())["workflow_run"]["id"] == 1001
    assert db_count(data_dir, "bundles") == 2
    assert "Result: ok" in capsys.readouterr().out


def test_rerun_is_a_no_op(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    rows = db_count(data_dir, "realm_prices")
    assert run(data_dir) == 0
    assert fake_github["downloads"] == [B1]
    assert db_count(data_dir, "realm_prices") == rows


def test_expired_skipped_quietly(data_dir, fake_github, capsys):
    fake_github["add"](1, B1, expired=True)
    assert run(data_dir) == 0
    assert fake_github["downloads"] == []
    out = capsys.readouterr().out
    assert "WARNING" not in out and "FAILED" not in out


def test_corrupt_download_not_kept_and_retried(data_dir, fake_github):
    fake_github["add"](1, B1, zip_bytes=make_zip({"wrong.tar.xz": b"x"}))
    assert run(data_dir) == 1
    assert list((data_dir / "bundles").iterdir()) == []
    # Fixed upstream: the next run picks it up.
    fake_github["zips"][1] = make_zip({B1 + ".tar.xz": make_tar(fixture_files())})
    assert run(data_dir) == 0
    assert db_count(data_dir, "bundles") == 1


def test_failed_load_does_not_block_others_and_retries(data_dir, fake_github):
    bad = {PVP: realm_csv(["1,X,1,1,1"], header="itemId,name,marketValue,minBuyout,recent,updatedAt")}
    fake_github["add"](1, B1, bad)
    fake_github["add"](2, B2)
    assert run(data_dir) == 1
    assert db_count(data_dir, "bundles") == 1  # B2 loaded, B1 not
    assert run(data_dir, download=False) == 1  # still fails, still retried


def test_rebuild_keeps_analysis_db(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    con = tsmdb.connect(data_dir)
    con.execute("CREATE TABLE my_feature AS SELECT 1 AS x")
    con.close()
    assert run(data_dir, download=False, rebuild=True) == 0
    assert db_count(data_dir, "bundles") == 1
    con = tsmdb.connect(data_dir)
    assert con.execute("SELECT x FROM my_feature").fetchone() == (1,)
    con.close()


def test_schema_mismatch_asks_for_rebuild(data_dir, fake_github, capsys):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    with duckdb.connect(str(data_dir / "tsm.duckdb")) as c:
        c.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    assert run(data_dir, download=False) == 1
    assert "--rebuild" in capsys.readouterr().out
    assert run(data_dir, download=False, rebuild=True) == 0
    with duckdb.connect(str(data_dir / "tsm.duckdb"), read_only=True) as c:
        assert schema.version(c) == schema.SCHEMA_VERSION


def test_connect_reads_tsm_and_writes_analysis(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    con = tsmdb.connect(data_dir)
    assert con.execute("SELECT count(*) FROM realm_prices_v").fetchone()[0] > 0
    con.execute("CREATE TABLE t AS SELECT 1")
    with pytest.raises(duckdb.Error):
        con.execute("DELETE FROM tsm.realm_prices")
    con.close()
    assert (data_dir / "analysis.duckdb").exists()


def test_missing_token_reported(data_dir, fake_github, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    monkeypatch.setattr("tsmdb.config.load_dotenv", lambda *a, **k: None)
    assert run(data_dir) == 1
    assert "GITHUB_TOKEN" in capsys.readouterr().out


def test_listing_must_match_total_count(monkeypatch):
    pages = {
        1: {"total_count": 3, "artifacts": [{"id": 1}, {"id": 2}]},
        2: {"total_count": 3, "artifacts": []},
    }

    def get(url, token, timeout=120):
        page = int(url.rsplit("page=", 1)[1])
        return json.dumps(pages[page]).encode()

    monkeypatch.setattr(github, "get", get)
    with pytest.raises(github.GitHubError, match="2 of 3"):
        github.list_artifacts("o/r", "t")
    pages[2] = {"total_count": 3, "artifacts": [{"id": 2}, {"id": 3}]}  # shifted page repeats id 2
    assert sorted(a["id"] for a in github.list_artifacts("o/r", "t")) == [1, 2, 3]


def test_connect_displays_utc(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    con = tsmdb.connect(data_dir)
    assert con.execute("SELECT current_setting('TimeZone')").fetchone() == ("UTC",)
    con.close()


def test_connect_read_only_creates_missing_analysis_db(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    con = tsmdb.connect(data_dir, analysis_read_only=True)
    assert con.execute("SELECT count(*) FROM realm_prices_v").fetchone()[0] > 0
    con.close()


def test_connect_twice_in_one_process(data_dir, fake_github):
    # A notebook re-running its setup cell: DuckDB shares the instance per file.
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    first = tsmdb.connect(data_dir, analysis_read_only=True)
    second = tsmdb.connect(data_dir, analysis_read_only=True)
    assert second.execute("SELECT count(*) FROM realm_prices_v").fetchone()[0] > 0
    assert first.execute("SELECT current_setting('TimeZone')").fetchone() == ("UTC",)
    first.close()
    second.close()


def test_connect_mode_switch_in_one_process_is_explained(data_dir, fake_github):
    fake_github["add"](1, B1)
    assert run(data_dir) == 0
    first = tsmdb.connect(data_dir)
    with pytest.raises(RuntimeError, match="Restart the kernel"):
        tsmdb.connect(data_dir, analysis_read_only=True)
    first.close()
