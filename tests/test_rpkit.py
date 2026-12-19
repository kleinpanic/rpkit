"""Offline tests: build tiny resource packs in a temp dir and run the CLI on them.

upload-github is never exercised here (it talks to the GitHub API).
"""

import hashlib
import json
import uuid
import zipfile

import pytest

import rpkit


def make_pack(path, files, pack_format=15, description="test pack", extra=None):
    mcmeta = {"pack": {"pack_format": pack_format, "description": description}}
    if extra:
        mcmeta.update(extra)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("pack.mcmeta", json.dumps(mcmeta))
        z.writestr("assets/", "")  # directory entry, should be ignored
        for name, data in files.items():
            z.writestr(name, data)
    return str(path)


@pytest.fixture
def pack_a(tmp_path):
    return make_pack(
        tmp_path / "a.zip",
        {"assets/minecraft/textures/x.png": b"A", "assets/alpha/sounds.json": b"{}"},
        pack_format=15,
        description="Pack A",
        extra={"author": "someone"},
    )


@pytest.fixture
def pack_b(tmp_path):
    return make_pack(
        tmp_path / "b.zip",
        {"assets/minecraft/textures/x.png": b"B", "assets/beta/lang/en_us.json": b"{}"},
        pack_format=22,
        description="Pack B",
    )


def test_analyze_pack(pack_a):
    info = rpkit.analyze_pack(pack_a)
    assert info.has_mcmeta
    assert info.pack_format == 15
    assert info.description == "Pack A"
    assert info.file_count == 3  # mcmeta + 2 assets, directory entry skipped
    assert info.assets_dirs == ["alpha", "minecraft"]
    assert info.extras == {"author": "someone"}
    with open(pack_a, "rb") as f:
        assert info.sha1 == hashlib.sha1(f.read()).hexdigest()


def test_analyze_cli_writes_log(pack_a, tmp_path, capsys):
    log = tmp_path / "analysis.log"
    rpkit.main(["analyze", pack_a, "--log", str(log), "--dump-mcmeta-in-log"])
    out = capsys.readouterr().out
    assert "Analysis" in out and "1.20 – 1.20.1" in out
    data = json.loads(log.read_text(encoding="utf-8"))
    assert data["pack_format"] == 15
    assert data["namespaces"] == ["alpha", "minecraft"]
    assert data["raw_mcmeta"]["pack"]["description"] == "Pack A"


def test_analyze_rejects_non_zip(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_text("not a zip")
    with pytest.raises(SystemExit):
        rpkit.analyze_pack(str(bad))


@pytest.mark.parametrize("priority,expected", [("first-wins", b"A"), ("last-wins", b"B")])
def test_merge_precedence(pack_a, pack_b, tmp_path, priority, expected):
    out = tmp_path / "merged.zip"
    log = tmp_path / "merge.log"
    rpkit.main(["merge", pack_a, pack_b, "-o", str(out), "--priority", priority, "--log", str(log)])
    with zipfile.ZipFile(out) as z:
        names = [i.filename for i in z.infolist()]
        assert len(names) == len(set(names)), "merged zip must not contain duplicate entries"
        assert z.read("assets/minecraft/textures/x.png") == expected
        assert "assets/alpha/sounds.json" in names
        assert "assets/beta/lang/en_us.json" in names
        mc = json.loads(z.read("pack.mcmeta"))
    assert mc["pack"]["pack_format"] == 22  # highest of inputs
    report = json.loads(log.read_text(encoding="utf-8"))
    assert len(report["conflicts"]) == 1
    conflict = report["conflicts"][0]
    winner = pack_a if priority == "first-wins" else pack_b
    loser = pack_b if priority == "first-wins" else pack_a
    assert conflict == {"file": "assets/minecraft/textures/x.png", "winner": winner, "loser": loser}


def test_merge_overrides(pack_a, pack_b, tmp_path):
    out = tmp_path / "merged.zip"
    rpkit.main(["merge", pack_a, pack_b, "-o", str(out), "--pack-format", "34", "--description", "Mine"])
    info = rpkit.analyze_pack(str(out))
    assert info.pack_format == 34
    assert info.description == "Mine"


def test_merge_refuses_to_overwrite_input(pack_a, pack_b):
    before = open(pack_a, "rb").read()
    with pytest.raises(SystemExit):
        rpkit.main(["merge", pack_a, pack_b, "-o", pack_a])
    assert open(pack_a, "rb").read() == before


def test_edit_in_place_keeps_files(pack_a):
    rpkit.main(["edit", pack_a, "--description", "New", "--pack-format", "34", "--set", "pack.contact.discord=\"me\""])
    info = rpkit.analyze_pack(pack_a)
    assert info.description == "New"
    assert info.pack_format == 34
    assert info.raw_mcmeta["pack"]["contact"] == {"discord": "me"}
    assert info.file_count == 3
    with zipfile.ZipFile(pack_a) as z:
        assert z.read("assets/minecraft/textures/x.png") == b"A"


def test_edit_to_output(pack_a, tmp_path):
    out = tmp_path / "edited.zip"
    before = open(pack_a, "rb").read()
    rpkit.main(["edit", pack_a, "-o", str(out), "--set", "pack.custom={\"foo\": 123}"])
    assert open(pack_a, "rb").read() == before
    assert rpkit.analyze_pack(str(out)).raw_mcmeta["pack"]["custom"] == {"foo": 123}


def test_sha1_and_id(pack_a, capsys):
    rpkit.main(["sha1", pack_a])
    with open(pack_a, "rb") as f:
        assert capsys.readouterr().out.strip() == hashlib.sha1(f.read()).hexdigest()
    url = "https://example.com/pack.zip"
    rpkit.main(["id", "--url", url])
    assert capsys.readouterr().out.strip() == str(uuid.uuid5(uuid.NAMESPACE_URL, url))


def test_serverprops(pack_a, capsys):
    url = "https://example.com/pack.zip"
    rpkit.main(["serverprops", "--url", url, "--pack", pack_a, "--require"])
    out = capsys.readouterr().out
    assert "resource-pack=https\\://example.com/pack.zip" in out
    assert f"resource-pack-id={uuid.uuid5(uuid.NAMESPACE_URL, url)}" in out
    assert f"resource-pack-sha1={rpkit.sha1_file(pack_a)}" in out
    assert "require-resource-pack=true" in out


def test_serverprops_rejects_bad_sha1():
    with pytest.raises(SystemExit):
        rpkit.main(["serverprops", "--url", "https://example.com/p.zip", "--sha1", "nothex"])


def test_version_guess():
    assert rpkit.guess_mc_version_from_pack_format(32, None) == "1.20.5 – 1.20.6"
    assert rpkit.guess_mc_version_from_pack_format(None, {"min": 15, "max": 22}) == "1.20 – 1.20.1 … 1.20.3 – 1.20.4"
    assert rpkit.guess_mc_version_from_pack_format(999, None) == "pf=999?"
