#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verified inputs shared by Photon builds and source distribution."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
PROFILE = json.loads((ROOT / "profiles/photon.json").read_text())
LOCK = json.loads((ROOT / "profiles/debian.lock.json").read_text())
CACHE = Path(os.environ.get("PHOTON_CACHE", ROOT / "cache")).resolve()
DIST = ROOT / "dist"
STEM = f'rootjedai-photon-4gb-{PROFILE["target"]}-v{PROFILE["version"]}'
MODEL = PROFILE["model"]
CLIENT = PROFILE["copilot"]
EXPECTED = {*PROFILE["packages"], *PROFILE["inferencePackages"], PROFILE["kernel"]}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    require(path.is_file() and not path.is_symlink() and sha(path) == expected,
            f"Missing or changed file: {path.name}")


def fetch(filename, expected, *urls):
    require(Path(filename).name == filename, "Invalid input filename")
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / filename
    if target.exists() or target.is_symlink():
        verify(target, expected)
        return target
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        part = Path(tmp) / "input"
        for url in urls:
            result = subprocess.run(["curl", "-q", "-fsSL", "--retry", "3", "--connect-timeout", "20",
                                     "--max-time", "1200", "--proto", "=https", "--proto-redir", "=https",
                                     "--output", part, url])
            if result.returncode == 0:
                verify(part, expected)
                part.replace(target)
                return target
        raise OSError(f"Download failed for {filename} from all pinned locations")


def debian(suite, path, checksum):
    archive = LOCK["archives"][suite]
    name, timestamp = archive["archive"], archive["snapshot"]
    suffix = quote(path, safe="/+.-_~")
    urls = [f"https://snapshot.debian.org/archive/{name}/{timestamp}/{suffix}"]
    if suite != "sid":
        urls.insert(0, f"https://deb.debian.org/{name}/{suffix}")
    return fetch(Path(path).name, checksum, *urls)


def inputs(sources=False):
    require(EXPECTED == set(LOCK["packages"]), "Package lock and profile disagree")
    require({item["source"] for item in LOCK["packages"].values()} == set(LOCK["sources"]),
            "Source package coverage mismatch")
    require(CLIENT["distribution"] == "fetch", "The optional client is not a distribution input")
    if sources:
        for source in LOCK["sources"].values():
            require(any(name.endswith(".dsc") for name in source["files"]), "Missing source description")
            for filename, checksum in source["files"].items():
                yield source["suite"], source["directory"] + "/" + filename, checksum
    else:
        for item in LOCK["packages"].values():
            yield item["suite"], item["path"], item["sha256"]


def download(sources=False):
    rows = list(inputs(sources))
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(lambda row: debian(*row), rows))
    print(f"Verified {len(paths)} Debian {'source files' if sources else 'packages'}.", flush=True)
    return paths


def weights():
    prefix = f'https://huggingface.co/{MODEL["repo"]}/resolve/{MODEL["revision"]}'
    notice = fetch("qwen.LICENSE", MODEL["licenseSha256"], prefix + "/LICENSE")
    model = fetch(MODEL["filename"], MODEL["sha256"], prefix + "/" + MODEL["filename"])
    require(model.stat().st_size == MODEL["size"], "Unexpected model size")
    return model, notice


def unpack(destination):
    for file in download():
        subprocess.run(["dpkg-deb", "--extract", file, destination], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true")
    args = parser.parse_args()
    download(args.sources)
    if not args.sources:
        weights()
