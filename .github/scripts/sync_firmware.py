"""Add stable THZoria firmware releases to the existing flat AIO MOD catalog."""
import hashlib
import json
import os
import re
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = "THZoria/NX_Firmware"
CATALOG = Path("nx-links.json")
VERSION = r"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}"
PREFIX = "[OFICIAL] Firmware "
BASELINE = (23, 0, 1)  # Preserve the manually selected history through this release.


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


def number(tag):
    return tuple(map(int, tag.split(".")))


def releases():
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "archives-nx-firmware"}
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for page in range(1, 11):
        url = f"https://api.github.com/repos/{REPO}/releases?per_page=100&page={page}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            rows = json.load(response)
        if not isinstance(rows, list):
            raise ValueError("Invalid GitHub response")
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError("Too many release pages")


def verify(asset):
    # No credentials on release downloads. Never extract or execute firmware.
    digest = hashlib.sha256()
    with tempfile.TemporaryFile() as tmp:
        with urllib.request.urlopen(asset["browser_download_url"], timeout=90) as stream:
            while chunk := stream.read(1024 * 1024):
                if tmp.tell() + len(chunk) > asset["size"]:
                    raise ValueError("Unexpected download size")
                digest.update(chunk)
                tmp.write(chunk)
        if tmp.tell() != asset["size"] or "sha256:" + digest.hexdigest() != asset["digest"]:
            raise ValueError("Download size or SHA-256 mismatch")
        with zipfile.ZipFile(tmp) as archive:
            files = archive.infolist()
            if not any(f.filename.lower().endswith(".nca") and f.file_size for f in files):
                raise ValueError("No firmware content in ZIP")
            if any(".." in f.filename.split("/") or f.filename.startswith("/") or
                   "\\" in f.filename or ":" in f.filename for f in files):
                raise ValueError("Unsafe archive path")


def update(current, rows, validate=verify):
    if not isinstance(current, dict) or not current or not all(isinstance(v, str) for v in current.values()):
        raise ValueError("Unexpected nx-links.json format")
    def managed(k):
        return k.startswith(PREFIX) and re.fullmatch(VERSION, k[len(PREFIX):]) and number(k[len(PREFIX):]) > BASELINE
    recent = {k: v for k, v in current.items() if managed(k)}
    added = 0
    for row in rows:
        tag = row["tag_name"]
        if row["draft"] or row["prerelease"] or not re.fullmatch(VERSION, tag):
            continue
        key = PREFIX + tag
        if number(tag) <= BASELINE or key in current:
            continue
        name = f"Firmware.{tag}.zip"
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        assets = [a for a in row["assets"] if a["name"] == name and a["state"] == "uploaded"]
        if len(assets) != 1:
            print(f"::warning::Firmware {tag} has no unique published ZIP yet")
            continue
        asset = assets[0]
        if (asset["browser_download_url"] != url or not 0 < asset["size"] <= 1024**3 or
                not re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or "")):
            raise ValueError(f"Invalid release metadata for {tag}")
        validate(asset)
        recent[key] = url
        print(f"Firmware {tag} verified")
        added += 1
    if not added:
        return current
    ordered = sorted(recent, key=lambda k: number(k[len(PREFIX):]), reverse=True)
    return {**{k: recent[k] for k in ordered}, **{k: v for k, v in current.items() if k not in recent}}


if __name__ == "__main__":
    original = json.loads(CATALOG.read_bytes(), object_pairs_hook=unique)
    result = update(original, releases())
    if result != original:
        CATALOG.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        print("No new firmware")
