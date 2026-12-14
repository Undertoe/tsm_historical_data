"""Builders for fake bundles, using the collector's fixture CSVs."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import duckdb
import pytest

from tsmdb import schema
from tsmdb.bundle import REALMS, ZERO_SHA

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "collector" / "tests" / "fixtures" / "site"


def fixture_files() -> dict[str, bytes]:
    """The 9 required bundle files, named as in a bundle."""
    files = {
        f"realm_{realm}_items.csv": (SITE / "realm" / realm / "items.csv").read_bytes()
        for realm in REALMS
    }
    files["region_items.csv"] = (SITE / "region" / "items.csv").read_bytes()
    return files


def make_tar(
    files: dict[str, bytes],
    zero: tuple[str, ...] = (),
    manifest_override: dict[str, str] | None = None,
    extra_members: dict[str, bytes] | None = None,
) -> bytes:
    """A bundle .tar.xz: `files` plus a manifest of their hashes.

    `zero` adds zero-checksum manifest entries (missing upstream);
    `manifest_override` replaces manifest entries; `extra_members` adds tar
    members the manifest does not list.
    """
    manifest = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
    manifest.update({n: ZERO_SHA for n in zero})
    manifest.update(manifest_override or {})
    members = dict(files)
    members.update(extra_members or {})
    members["manifest.json"] = json.dumps(dict(sorted(manifest.items()))).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tar:
        for name, data in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def realm_csv(rows: list[str], updated_at: str = "2026-12-01T00:00:00Z", header: str | None = None) -> bytes:
    header = header or "itemId,name,marketValue,minBuyout,recent,historical,updatedAt"
    lines = [header] + [f"{r},{updated_at}" for r in rows]
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def con():
    c = duckdb.connect()
    schema.create(c)
    yield c
    c.close()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "data"
    (d / "bundles").mkdir(parents=True)
    # Never let a developer's real .env leak into tests.
    monkeypatch.delenv("TSM_DATA_DIR", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    return d
