"""Reading and verifying snapshot bundles (see collector/tsm_snapshot.py).

A bundle is `tsm-forever-us-YYYYMMDDTHHMMSSZ.tar.xz`: flat CSVs plus
`manifest.json` (filename -> sha256 of raw bytes, 64 zeros = missing upstream).
GitHub wraps each bundle artifact in a zip.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import tarfile
import zipfile
from dataclasses import dataclass, field

BUNDLE_PREFIX = "tsm-forever-us-"
BUNDLE_SUFFIX = ".tar.xz"
MANIFEST_NAME = "manifest.json"
ZERO_SHA = "0" * 64

REALMS = (
    "normal-horde",
    "normal-alliance",
    "pvp-horde",
    "pvp-alliance",
    "roleplay-horde",
    "roleplay-alliance",
    "roleplay-pvp-horde",
    "roleplay-pvp-alliance",
)

REALM_COLUMNS = ("itemId", "name", "marketValue", "minBuyout", "recent", "historical", "updatedAt")
REGION_COLUMNS = (
    "itemId", "name", "marketValue", "historical",
    "avgSalePrice", "saleRate", "soldPerDay", "updatedAt",
)


class CorruptBundle(ValueError):
    """The bundle does not match its own manifest (or is unreadable)."""


@dataclass(frozen=True)
class FileKind:
    source: str  # "realm" | "region"
    columns: tuple[str, ...]
    realm: str | None = None  # e.g. "roleplay-pvp-horde"
    realm_type: str | None = None  # e.g. "roleplay-pvp"
    faction: str | None = None  # e.g. "horde"


def classify(filename: str) -> FileKind | None:
    """What a bundle CSV holds, or None for a file the loader does not know."""
    if filename == "region_items.csv":
        return FileKind("region", REGION_COLUMNS)
    for realm in REALMS:
        if filename == f"realm_{realm}_items.csv":
            realm_type, faction = realm.rsplit("-", 1)
            return FileKind("realm", REALM_COLUMNS, realm, realm_type, faction)
    return None


def is_bundle_name(name: str) -> bool:
    return name.startswith(BUNDLE_PREFIX)


def bundle_time(name: str) -> dt.datetime:
    """UTC time embedded in a bundle name (the snapshot workflow's start time)."""
    stamp = name.removeprefix(BUNDLE_PREFIX).removesuffix(BUNDLE_SUFFIX)
    return dt.datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Bundle:
    name: str
    manifest: dict[str, str]
    files: dict[str, bytes]  # every non-zero manifest entry, hash-verified
    warnings: list[str] = field(default_factory=list)

    @property
    def missing(self) -> list[str]:
        """Files the manifest lists with a zero checksum (missing upstream)."""
        return sorted(n for n, d in self.manifest.items() if d == ZERO_SHA)


def read_bundle(data: bytes, name: str) -> Bundle:
    """Open a `.tar.xz` bundle and verify every file against its manifest.

    Raises CorruptBundle when a listed file is absent or its hash differs.
    A file in the tar that the manifest does not list only adds a warning.
    """
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as tar:
            members = {}
            for info in tar.getmembers():
                if info.isfile():
                    members[info.name] = tar.extractfile(info).read()
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise CorruptBundle(f"{name}: unreadable tar.xz: {exc}") from exc

    if MANIFEST_NAME not in members:
        raise CorruptBundle(f"{name}: no {MANIFEST_NAME}")
    try:
        manifest = json.loads(members.pop(MANIFEST_NAME))
    except ValueError as exc:
        raise CorruptBundle(f"{name}: {MANIFEST_NAME} is not JSON: {exc}") from exc
    if not isinstance(manifest, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in manifest.items()
    ):
        raise CorruptBundle(f"{name}: {MANIFEST_NAME} is not a filename -> sha256 mapping")

    bundle = Bundle(name, manifest, {})
    for filename, digest in sorted(manifest.items()):
        if digest == ZERO_SHA:
            continue
        if filename not in members:
            raise CorruptBundle(f"{name}: manifest lists {filename} but the tar lacks it")
        if sha256(members[filename]) != digest:
            raise CorruptBundle(f"{name}: {filename} does not match its manifest checksum")
        bundle.files[filename] = members[filename]
    for filename in sorted(set(members) - set(manifest)):
        bundle.warnings.append(f"{name}: {filename} is in the tar but not the manifest (ignored)")
    return bundle


def bundle_from_artifact_zip(data: bytes, name: str) -> bytes:
    """The `.tar.xz` bytes inside a GitHub artifact zip, checked by name."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            entries = [n for n in zf.namelist() if not n.endswith("/")]
            if entries != [name + BUNDLE_SUFFIX]:
                raise CorruptBundle(
                    f"{name}: artifact zip should hold only {name}{BUNDLE_SUFFIX}, has {entries}"
                )
            return zf.read(entries[0])
    except zipfile.BadZipFile as exc:
        raise CorruptBundle(f"{name}: artifact is not a valid zip: {exc}") from exc
