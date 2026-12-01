#!/usr/bin/env python3
"""Build JackTorr distribution zips.

Produces the base zip (no binaries) and one zip per platform whose
TorrServer artifact is present in --bin-dir and matches the SHA256 pinned in
resources/torrserver_embed.json.
"""
import argparse
import fnmatch
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ADDON_DIR_NAME = "plugin.video.jacktorr"
EXCLUDE_NAMES = {"odd", "tests", "scripts", ".atl", "__pycache__", "dist", "AGENTS.md", "special:"}
# Hidden entries (.git*, .codegraph, .pytest_cache, ...) are local tooling.
EXCLUDE_PATTERNS = (".*", "*.pyc")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_excluded(rel, out_dir, root):
    parts = rel.parts
    if any(p in EXCLUDE_NAMES for p in parts):
        return True
    if any(fnmatch.fnmatch(p, pat) for p in parts for pat in EXCLUDE_PATTERNS):
        return True
    # Binaries are added per platform zip from --bin-dir only; local copies
    # under resources/bin never ship.
    if parts[:2] == ("resources", "bin"):
        return True
    full = (root / rel).resolve()
    return full == out_dir or out_dir in full.parents


def addon_files(root, out_dir):
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(root)
        if not is_excluded(rel, out_dir, root):
            yield path, rel


def write_zip(target, root, out_dir, extra=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in addon_files(root, out_dir):
            z.write(path, f"{ADDON_DIR_NAME}/{rel.as_posix()}")
        for src, arcname in (extra or []):
            z.write(src, f"{ADDON_DIR_NAME}/{arcname}")


def main(argv=None):
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bin-dir", default=str(root / "dist"))
    ap.add_argument("--out", default=str(root / "dist"))
    ap.add_argument("--manifest", default=str(root / "resources" / "torrserver_embed.json"))
    args = ap.parse_args(argv)

    bin_dir = Path(args.bin_dir)
    out_dir = Path(args.out).resolve()
    addon = ET.parse(root / "addon.xml").getroot()
    addon_id, version = addon.get("id"), addon.get("version")
    if addon_id != ADDON_DIR_NAME or not version:
        print(f"error: unexpected addon.xml id/version: {addon_id}/{version}", file=sys.stderr)
        return 1
    with open(args.manifest, encoding="utf-8") as f:
        files = json.load(f)["files"]

    # Validate every available binary before producing any per-platform zip.
    builds = []
    for key, info in files.items():
        binary = bin_dir / info["name"]
        if not binary.is_file():
            print(f"skip {key}: {binary} not found")
            continue
        expected, actual = (info.get("sha256") or "").lower(), sha256_of(binary)
        if not expected:
            print(f"error: manifest has no sha256 for {info['name']} ({key}); "
                  f"refusing to bundle (actual {actual})", file=sys.stderr)
            return 2
        if expected != actual:
            print(f"error: SHA256 mismatch for {info['name']} ({key}): "
                  f"manifest {expected}, actual {actual}", file=sys.stderr)
            return 2
        builds.append((key, binary, info.get("bundle_name", "libtorrserver.so")))

    produced = []
    base = out_dir / f"{addon_id}-{version}.zip"
    write_zip(base, root, out_dir)
    produced.append(base)
    for key, binary, bundle_name in builds:
        target = out_dir / f"{addon_id}-{version}-{key}.zip"
        write_zip(target, root, out_dir, [(binary, f"resources/bin/{key}/{bundle_name}")])
        produced.append(target)
    for p in produced:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
