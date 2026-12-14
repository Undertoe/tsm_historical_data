"""`tsmdb update`: GitHub artifacts -> raw archive -> tsm.duckdb."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from . import config, github, schema
from .bundle import (
    BUNDLE_SUFFIX, CorruptBundle, bundle_from_artifact_zip, is_bundle_name, read_bundle,
)
from .loader import LoadError, load_bundle

META_SUFFIX = ".meta.json"
PART_SUFFIX = ".part"


def log(msg: str = "") -> None:
    print(msg, flush=True)


@dataclass
class Summary:
    downloaded: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)
    new_scans: int = 0
    reused_scans: int = 0
    rows: int = 0
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def print(self) -> None:
        log()
        log(f"Downloaded: {len(self.downloaded)} bundle(s)")
        log(
            f"Loaded:     {len(self.loaded)} bundle(s), {self.new_scans} new scan(s) "
            f"({self.rows:,} rows), {self.reused_scans} repeated scan(s) linked"
        )
        for w in self.warnings:
            log(f"WARNING: {w}")
        for f in self.failures:
            log(f"FAILED: {f}")
        log("Result: " + ("FAILED (rerun retries what failed)" if self.failures else "ok"))


# --------------------------------------------------------------------------
# GitHub -> bundles/


def bundle_path(bundles: Path, name: str) -> Path:
    return bundles / (name + BUNDLE_SUFFIX)


def local_bundles(bundles: Path) -> list[str]:
    return sorted(
        p.name.removesuffix(BUNDLE_SUFFIX)
        for p in bundles.glob("*" + BUNDLE_SUFFIX)
        if is_bundle_name(p.name)
    )


def wanted_artifacts(artifacts: list[dict], summary: Summary) -> dict[str, dict]:
    """Downloadable bundle artifacts by name. Expired ones are dropped quietly:
    nothing can be done about them."""
    wanted: dict[str, dict] = {}
    for a in artifacts:
        if not is_bundle_name(a["name"]) or a.get("expired"):
            continue
        other = wanted.get(a["name"])
        if other is not None:
            summary.warnings.append(f"two artifacts named {a['name']}; using the newer id")
            if other["id"] > a["id"]:
                continue
        wanted[a["name"]] = a
    return wanted


def save_bundle(bundles: Path, name: str, tar_bytes: bytes, artifact: dict) -> None:
    """Write metadata, then the bundle via a temp file. A bundle file only ever
    appears complete, so its presence means 'downloaded and verified'."""
    (bundles / (name + META_SUFFIX)).write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    final = bundle_path(bundles, name)
    part = final.with_name(final.name + PART_SUFFIX)
    part.write_bytes(tar_bytes)
    os.replace(part, final)


def download_new(paths: config.Paths, summary: Summary) -> None:
    token = config.github_token()
    repo = config.github_repo()
    log(f"Listing artifacts in {repo} ...")
    wanted = wanted_artifacts(github.list_artifacts(repo, token), summary)
    have = set(local_bundles(paths.bundles))
    todo = sorted(set(wanted) - have)
    log(f"{len(wanted)} live bundle artifact(s), {len(todo)} not yet downloaded")
    for name in todo:
        artifact = wanted[name]
        try:
            tar_bytes = bundle_from_artifact_zip(github.download_artifact(artifact, token), name)
            bundle = read_bundle(tar_bytes, name)  # verify before keeping it
            save_bundle(paths.bundles, name, tar_bytes, artifact)
        except (github.GitHubError, CorruptBundle, OSError) as exc:
            summary.failures.append(
                f"download {name} (expires {artifact.get('expires_at')}): {exc}"
            )
            continue
        summary.warnings += bundle.warnings
        summary.downloaded.append(name)
        log(f"  downloaded {name}")


# --------------------------------------------------------------------------
# bundles/ -> tsm.duckdb


def open_db(path: Path) -> duckdb.DuckDBPyConnection:
    try:
        return duckdb.connect(str(path))
    except duckdb.IOException as exc:
        raise RuntimeError(
            f"Cannot open {path} for writing ({exc}). Close notebooks or other "
            "processes using it, then rerun."
        ) from exc


def remove_db(path: Path) -> None:
    for p in (path, path.with_name(path.name + ".wal")):
        if p.exists():
            p.unlink()


def load_new(paths: config.Paths, summary: Summary, rebuild: bool) -> None:
    if rebuild:
        log(f"Rebuilding {paths.db} from {paths.bundles}")
        remove_db(paths.db)
    fresh = not paths.db.exists()
    con = open_db(paths.db)
    try:
        if fresh:
            schema.create(con)
        else:
            schema.check(con)
        loaded = {r[0] for r in con.execute("SELECT bundle FROM bundles").fetchall()}
        todo = [n for n in local_bundles(paths.bundles) if n not in loaded]
        log(f"{len(todo)} bundle(s) to load into {paths.db.name}")
        for name in todo:
            try:
                bundle = read_bundle(bundle_path(paths.bundles, name).read_bytes(), name)
                meta_file = paths.bundles / (name + META_SUFFIX)
                meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else None
                result = load_bundle(con, bundle, meta)
            except (CorruptBundle, LoadError, OSError, ValueError) as exc:
                summary.failures.append(f"load {name}: {exc}")
                continue
            summary.loaded.append(name)
            summary.new_scans += result.new_scans
            summary.reused_scans += result.reused_scans
            summary.rows += result.rows
            summary.warnings += result.warnings
            log(f"  loaded {name}: {result.new_scans} new, {result.reused_scans} repeated scan(s)")
        con.execute("CHECKPOINT")
    finally:
        con.close()


def run(data_dir: str | None, download: bool, rebuild: bool) -> int:
    summary = Summary()
    try:
        paths = config.paths(data_dir)
        paths.bundles.mkdir(parents=True, exist_ok=True)
        log(f"Data dir: {paths.data_dir}")
        if download:
            try:
                download_new(paths, summary)
            except github.GitHubError as exc:
                # Listing failed: still load whatever is already archived.
                summary.failures.append(f"artifact listing: {exc}")
        load_new(paths, summary, rebuild)
    except (config.ConfigError, schema.SchemaMismatch, RuntimeError) as exc:
        summary.failures.append(str(exc))
    summary.print()
    return 1 if summary.failures else 0
