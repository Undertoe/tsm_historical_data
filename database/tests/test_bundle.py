import pytest

from conftest import fixture_files, make_tar, make_zip
from tsmdb.bundle import (
    ZERO_SHA, CorruptBundle, bundle_from_artifact_zip, bundle_time, classify, read_bundle,
)

NAME = "tsm-forever-us-20261201T000000Z"


def test_read_bundle_verifies_all_files():
    files = fixture_files()
    bundle = read_bundle(make_tar(files), NAME)
    assert bundle.files == files
    assert bundle.missing == []
    assert bundle.warnings == []


def test_zero_checksum_is_missing_not_an_error():
    files = fixture_files()
    del files["realm_pvp-horde_items.csv"]
    bundle = read_bundle(make_tar(files, zero=("realm_pvp-horde_items.csv",)), NAME)
    assert bundle.missing == ["realm_pvp-horde_items.csv"]
    assert "realm_pvp-horde_items.csv" not in bundle.files


def test_hash_mismatch_is_corrupt():
    files = fixture_files()
    tar = make_tar(files, manifest_override={"region_items.csv": "ab" * 32})
    with pytest.raises(CorruptBundle, match="region_items.csv does not match"):
        read_bundle(tar, NAME)


def test_listed_but_absent_is_corrupt():
    tar = make_tar(fixture_files(), manifest_override={"realm_extra_items.csv": "ab" * 32})
    with pytest.raises(CorruptBundle, match="tar lacks it"):
        read_bundle(tar, NAME)


def test_unlisted_member_only_warns():
    tar = make_tar(fixture_files(), extra_members={"stray.csv": b"a,b\n"})
    bundle = read_bundle(tar, NAME)
    assert "stray.csv" not in bundle.files
    assert any("stray.csv" in w for w in bundle.warnings)


def test_not_a_tar_is_corrupt():
    with pytest.raises(CorruptBundle, match="unreadable"):
        read_bundle(b"not a tar", NAME)


def test_artifact_zip_must_hold_exactly_the_named_bundle():
    tar = make_tar(fixture_files())
    assert bundle_from_artifact_zip(make_zip({NAME + ".tar.xz": tar}), NAME) == tar
    with pytest.raises(CorruptBundle):
        bundle_from_artifact_zip(make_zip({"other.tar.xz": tar}), NAME)
    with pytest.raises(CorruptBundle):
        bundle_from_artifact_zip(make_zip({NAME + ".tar.xz": tar, "x.txt": b""}), NAME)
    with pytest.raises(CorruptBundle):
        bundle_from_artifact_zip(b"junk", NAME)


def test_classify():
    k = classify("realm_roleplay-pvp-horde_items.csv")
    assert (k.source, k.realm, k.realm_type, k.faction) == (
        "realm", "roleplay-pvp-horde", "roleplay-pvp", "horde",
    )
    assert classify("region_items.csv").source == "region"
    assert classify("realm_NEUTRAL_TMP_items.csv") is None


def test_bundle_time():
    t = bundle_time(NAME)
    assert (t.year, t.month, t.day, t.utcoffset().total_seconds()) == (2026, 12, 1, 0)
    assert ZERO_SHA == "0" * 64
