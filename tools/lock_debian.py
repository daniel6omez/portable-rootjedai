#!/usr/bin/env python3
"""Refresh the reviewed subset of Debian main from verified local InRelease indexes."""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import re
import subprocess

PROFILES = Path(__file__).resolve().parents[1] / "profiles"


def entries(folder, suite, kind):
    release = (folder / f"{suite}.release").read_text()
    name = "source/Sources" if kind == "Sources" else "binary-amd64/Packages"
    pattern = rf"^ ([a-f0-9]{{64}}) +[0-9]+ main/{name}\.xz$"
    digest, = re.findall(pattern, release, re.MULTILINE)
    path = folder / f"{suite}-{kind}.xz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Bad signed index digest: {path}")
    with lzma.open(path, "rt") as index:
        record = {}
        for line in index:
            if line == "\n":
                yield record
                record = {}
            elif line.startswith(" "):
                if key == "Checksums-Sha256":
                    record[key] += line
            else:
                key, value = line.rstrip().split(":", 1)
                record[key] = value.strip()
        if record:
            yield record


def main(args):
    recipe = json.loads((PROFILES / "photon.json").read_text())
    packages, sources, archives = {}, {}, {}
    for suite, snapshot in (("trixie", args.stable), ("trixie-security", args.stable), ("sid", args.inference)):
        release = args.folder / f"{suite}.release"
        subprocess.run(["gpgv", "--keyring", args.keyring.resolve(), release], check=True)
        if f"Codename: {suite}\n" not in release.read_text():
            raise ValueError(f"Unexpected suite: {release}")
        archive = "debian-security" if suite == "trixie-security" else "debian"
        archives[suite] = {"archive": archive, "snapshot": snapshot,
                           "inReleaseSha256": hashlib.sha256(release.read_bytes()).hexdigest()}
        wanted = set(recipe["inferencePackages"] if suite == "sid" else [*recipe["packages"], recipe["kernel"]])
        for row in entries(args.folder, suite, "Packages"):
            name = row["Package"]
            if name not in wanted:
                continue
            src, _, ver = row.get("Source", name).partition(" ")
            version = ver.strip("()") or row["Version"]
            if name in packages:
                # A stale advisory must not replace a newer stable build.
                result = subprocess.run(["dpkg", "--compare-versions", row["Version"], "gt", packages[name]["version"]])
                if result.returncode == 1:
                    continue
                result.check_returncode()
            packages[name] = dict(suite=suite, version=row["Version"], source=src, sourceVersion=version,
                                  path=row["Filename"], sha256=row["SHA256"])
        needed = {(item["source"], item["sourceVersion"]) for item in packages.values() if item["suite"] == suite}
        for row in entries(args.folder, suite, "Sources"):
            if (row["Package"], row["Version"]) not in needed:
                continue
            parts = [line.split() for line in row["Checksums-Sha256"].splitlines() if line.strip()]
            sources[row["Package"]] = dict(suite=suite, version=row["Version"], directory=row["Directory"],
                                           files={name: digest for digest, _, name in parts})
    if set(packages) != set(recipe["packages"] + recipe["inferencePackages"] + [recipe["kernel"]]):
        raise ValueError("Missing requested binary package")
    for item in packages.values():
        if sources[item["source"]]["version"] != item.pop("sourceVersion"):
            raise ValueError(f"Source version mismatch for {item['path']}")
    result = dict(archives=archives, packages=packages, sources=sources)
    (PROFILES / "debian.lock.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--keyring", type=Path, default=Path("/usr/share/keyrings/debian-archive-keyring.gpg"))
    parser.add_argument("--stable", required=True, help="Debian snapshot timestamp for stable and security")
    parser.add_argument("--inference", required=True, help="Snapshot timestamp for the matching inference ABI")
    main(parser.parse_args())
