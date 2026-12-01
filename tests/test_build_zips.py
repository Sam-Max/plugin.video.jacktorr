import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build_zips.py"
TOP = "plugin.video.jacktorr/"
SO_ARM = b"fake-arm-binary"
SO_ARM64 = b"fake-arm64-binary"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "addon"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "build_zips.py")
    (root / "addon.xml").write_text(
        '<?xml version="1.0"?>\n<addon id="plugin.video.jacktorr" version="9.9.9"/>\n'
    )
    (root / "main.py").write_text("print(1)\n")
    (root / "lib").mkdir()
    (root / "lib" / "a.py").write_text("x=1\n")
    (root / "lib" / "a.pyc").write_bytes(b"junk")
    (root / "lib" / "__pycache__").mkdir()
    (root / "lib" / "__pycache__" / "a.cpython.pyc").write_bytes(b"junk")
    (root / "odd").mkdir()
    (root / "odd" / "t.md").write_text("x")
    (root / "tests").mkdir()
    (root / "tests" / "t.py").write_text("x")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("x")
    (root / ".gitignore").write_text("x")
    (root / ".atl").mkdir()
    (root / ".atl" / "s").write_text("x")
    (root / ".codegraph").mkdir()
    (root / ".codegraph" / "db").write_text("x")
    (root / "AGENTS.md").write_text("x")
    (root / "dist").mkdir()
    (root / "dist" / "old.zip").write_bytes(b"x")
    (root / "resources" / "bin" / "android_arm").mkdir(parents=True)
    (root / "resources" / "bin" / "android_arm" / "libtorrserver.so").write_bytes(b"stale")
    (root / "resources" / "settings.xml").write_text("<settings/>")
    return root


def write_manifest(root, arm_sha, arm64_sha):
    path = root / "resources" / "torrserver_embed.json"
    path.write_text(json.dumps({
        "version": "T-1",
        "base_url": "https://example.invalid/",
        "files": {
            "android_arm": {"name": "libtorrserver-android-arm.so", "sha256": arm_sha},
            "android_arm64": {"name": "libtorrserver-android-arm64.so", "sha256": arm64_sha},
        },
    }))
    return path


def run(root, *args):
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "build_zips.py"), *args],
        cwd=root, capture_output=True, text=True,
    )


def names(zpath):
    with zipfile.ZipFile(zpath) as z:
        return z.namelist()


def test_base_zip_excludes_dev_paths(tree, tmp_path):
    write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(tmp_path / "nobin"))
    assert r.returncode == 0, r.stderr
    base = out / "plugin.video.jacktorr-9.9.9.zip"
    assert base.exists()
    assert str(base) in r.stdout
    got = names(base)
    assert all(n.startswith(TOP) for n in got)
    assert TOP + "addon.xml" in got
    assert TOP + "main.py" in got
    assert TOP + "lib/a.py" in got
    assert TOP + "resources/settings.xml" in got
    for bad in (".git", "odd/", "tests/", "scripts/", ".atl", ".codegraph", "__pycache__",
                ".pyc", "AGENTS.md", ".so", "dist/"):
        assert not any(bad in n for n in got), (bad, got)


def test_arch_zips_contain_library(tree, tmp_path):
    write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "libtorrserver-android-arm.so").write_bytes(SO_ARM)
    (bindir / "libtorrserver-android-arm64.so").write_bytes(SO_ARM64)
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))
    assert r.returncode == 0, r.stderr
    for key, data in (("android_arm", SO_ARM), ("android_arm64", SO_ARM64)):
        z = out / f"plugin.video.jacktorr-9.9.9-{key}.zip"
        assert z.exists()
        assert str(z) in r.stdout
        with zipfile.ZipFile(z) as zf:
            assert zf.read(f"{TOP}resources/bin/{key}/libtorrserver.so") == data
            assert TOP + "addon.xml" in zf.namelist()
            sos = [n for n in zf.namelist() if n.endswith(".so")]
            assert sos == [f"{TOP}resources/bin/{key}/libtorrserver.so"]


def test_linux_zip_contains_only_verified_executable(tree, tmp_path):
    manifest = write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    config = json.loads(manifest.read_text())
    data = b"linux-executable"
    config["files"]["linux_x64"] = {
        "name": "TorrServer-linux-amd64", "sha256": sha(data), "bundle_name": "TorrServer",
    }
    manifest.write_text(json.dumps(config))
    stale = tree / "resources/bin/linux_x64/TorrServer"
    stale.parent.mkdir()
    stale.write_bytes(b"stale")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "TorrServer-linux-amd64").write_bytes(data)
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))
    assert (r.returncode, r.stderr) == (0, "")
    asset = TOP + "resources/bin/linux_x64/TorrServer"
    assert asset not in names(out / "plugin.video.jacktorr-9.9.9.zip")
    with zipfile.ZipFile(out / "plugin.video.jacktorr-9.9.9-linux_x64.zip") as z:
        assert z.read(asset) == data
        assert [n for n in z.namelist() if n.startswith(TOP + "resources/bin/")] == [asset]


def test_sha_mismatch_fails(tree, tmp_path):
    write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "libtorrserver-android-arm.so").write_bytes(b"tampered")
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))
    assert r.returncode != 0
    assert "libtorrserver-android-arm.so" in r.stderr
    assert sha(SO_ARM) in r.stderr
    assert sha(b"tampered") in r.stderr
    assert not (out / "plugin.video.jacktorr-9.9.9-android_arm.zip").exists()


def test_empty_manifest_sha_refused(tree, tmp_path):
    write_manifest(tree, "", sha(SO_ARM64))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "libtorrserver-android-arm.so").write_bytes(SO_ARM)
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))
    assert r.returncode != 0
    assert "libtorrserver-android-arm.so" in r.stderr
    assert not (out / "plugin.video.jacktorr-9.9.9-android_arm.zip").exists()


def test_missing_bin_skipped(tree, tmp_path):
    write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "libtorrserver-android-arm64.so").write_bytes(SO_ARM64)
    out = tmp_path / "out"
    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))
    assert r.returncode == 0, r.stderr
    assert "android_arm" in r.stdout and "skip" in r.stdout.lower()
    assert (out / "plugin.video.jacktorr-9.9.9.zip").exists()
    assert not (out / "plugin.video.jacktorr-9.9.9-android_arm.zip").exists()
    assert (out / "plugin.video.jacktorr-9.9.9-android_arm64.zip").exists()


def test_linux_arm_zips_contain_only_their_verified_executable(tree, tmp_path):
    manifest = write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    config = json.loads(manifest.read_text())
    assets = {"linux_x64": ("TorrServer-linux-amd64", b"amd64-executable"),
              "linux_arm64": ("TorrServer-linux-arm64", b"arm64-executable"),
              "linux_armv7": ("TorrServer-linux-arm7", b"arm7-executable")}
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for key, (name, data) in assets.items():
        config["files"][key] = {"name": name, "sha256": sha(data), "bundle_name": "TorrServer"}
        (bindir / name).write_bytes(data)
        stale = tree / "resources/bin" / key / "TorrServer"  # local leftovers
        stale.parent.mkdir()
        stale.write_bytes(b"stale")
    manifest.write_text(json.dumps(config))
    out = tmp_path / "out"

    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))

    assert (r.returncode, r.stderr) == (0, "")
    base = names(out / "plugin.video.jacktorr-9.9.9.zip")
    assert [n for n in base if n.startswith(TOP + "resources/bin/")] == []
    for key, (_name, data) in assets.items():
        target = out / f"plugin.video.jacktorr-9.9.9-{key}.zip"
        assert str(target) in r.stdout
        asset = f"{TOP}resources/bin/{key}/TorrServer"
        with zipfile.ZipFile(target) as z:
            assert z.read(asset) == data
            assert [n for n in z.namelist() if n.startswith(TOP + "resources/bin/")] == [asset]


def test_windows_zips_contain_only_their_verified_exe(tree, tmp_path):
    manifest = write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    config = json.loads(manifest.read_text())
    assets = {"windows_x64": ("TorrServer-windows-amd64.exe", b"amd64-exe"),
              "windows_x86": ("TorrServer-windows-386.exe", b"386-exe")}
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for key, (name, data) in assets.items():
        config["files"][key] = {"name": name, "sha256": sha(data), "bundle_name": "TorrServer.exe"}
        (bindir / name).write_bytes(data)
        stale = tree / "resources/bin" / key / "TorrServer.exe"  # local leftovers
        stale.parent.mkdir()
        stale.write_bytes(b"stale")
    manifest.write_text(json.dumps(config))
    out = tmp_path / "out"

    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))

    assert (r.returncode, r.stderr) == (0, "")
    base = names(out / "plugin.video.jacktorr-9.9.9.zip")
    assert [n for n in base if n.startswith(TOP + "resources/bin/")] == []
    for key, (_name, data) in assets.items():
        target = out / f"plugin.video.jacktorr-9.9.9-{key}.zip"
        assert str(target) in r.stdout
        asset = f"{TOP}resources/bin/{key}/TorrServer.exe"
        with zipfile.ZipFile(target) as z:
            assert z.read(asset) == data
            assert [n for n in z.namelist() if n.startswith(TOP + "resources/bin/")] == [asset]


def test_windows_exe_with_wrong_sha_is_refused(tree, tmp_path):
    manifest = write_manifest(tree, sha(SO_ARM), sha(SO_ARM64))
    config = json.loads(manifest.read_text())
    config["files"]["windows_x64"] = {"name": "TorrServer-windows-amd64.exe",
                                      "sha256": sha(b"pinned"), "bundle_name": "TorrServer.exe"}
    manifest.write_text(json.dumps(config))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "TorrServer-windows-amd64.exe").write_bytes(b"tampered")
    out = tmp_path / "out"

    r = run(tree, "--out", str(out), "--bin-dir", str(bindir))

    assert r.returncode == 2
    assert "TorrServer-windows-amd64.exe" in r.stderr
    assert not (out / "plugin.video.jacktorr-9.9.9-windows_x64.zip").exists()
