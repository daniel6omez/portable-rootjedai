#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Read back the actual compressed image and both nested filesystems without mounting."""

import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import subprocess
import tempfile

from build import CLIENT, DIST, LOCK, MODEL, ROOT, STEM, inputs, require, sha, verify
from console import CONSOLE, IMAGE_BYTES, MAX_ASSET, MAX_RAW, SCRIPTS, START, identity, inventory
from tools.provision import BINARY, NOTICE

PATHS = json.loads((ROOT / "profiles/paths.json").read_text())
PUBLIC = set("""
.gitignore .github/CODEOWNERS .github/ISSUE_TEMPLATE/bug.yml .github/PULL_REQUEST_TEMPLATE.md
.github/workflows/ci.yml .github/workflows/release.yml
LICENSE LICENSES/MIT.txt README.md SECURITY.md CONTRIBUTING.md CODE_OF_CONDUCT.md CHANGELOG.md
Makefile build.py console.py verify.py release.py docs/build.md docs/release.md docs/distribution.md
profiles/photon.json profiles/debian.lock.json profiles/paths.json profiles/distribution.json
console/START-HERE.txt console/grub.cfg tests/uefi.py tests/test_contract.py
tools/lock_debian.py tools/provision.py tools/lint.py tools/flash.py
""".split()) | {"console/" + x for x in SCRIPTS}
PRIVATE = re.compile(rb"(?:gh[pousr]_[a-zA-Z0-9]{24,}|github_pat_[\w]{24,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                     rb"|AGE-SECRET-KEY-1[A-Z0-9]+|/home/[^/\s]+/\.copilot/|ghapp://sessions/[0-9a-f]{8}-|age-encryption\.org/v1\n)")


def allowlist(kind, names):
    expected = PUBLIC if kind == "source" else set(PATHS[kind])
    actual = set(names)
    require(len(names) == len(actual) and expected == actual,
            f"{kind}: unexpected, duplicate or missing paths ({len(actual-expected)} extra, {len(expected-actual)} missing)")


def check_source():
    if (ROOT / ".git").exists():
        raw = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT)
        names = raw.decode().rstrip("\0").split("\0")
    else:
        names = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and
                 not {"dist", "cache", "__pycache__"}.intersection(p.relative_to(ROOT).parts)]
    allowlist("source", names)
    for name in names:
        path = ROOT / name
        require(path.is_file() and path.resolve() == path and path.stat().st_size < 256 * 1024,
                "Unexpected source file type or size")
        data = path.read_bytes()
        require(b"\0" not in data and not PRIVATE.search(data), f"Review source contents: {name}")
        data.decode("utf-8")
    policy = json.loads((ROOT / "profiles/distribution.json").read_text())
    require(policy["lockSha256"] == sha(ROOT / "profiles/debian.lock.json"), "Review the changed package lock")
    require(set(policy["sources"]) == set(LOCK["sources"]), "Incomplete redistribution decisions")
    require(all(row["decision"] == "bundle" and row["license"] for row in policy["sources"].values()),
            "Uncleared component in the image")
    require(policy["model"] == MODEL["sha256"] and policy["modelLicense"] == MODEL["licenseSha256"],
            "Review the changed model")
    list(inputs())
    print("Public source and reviewed inputs match the allowlists.")


def check_archive(raw, packed, sums):
    require(raw.is_file() and not raw.is_symlink() and raw.stat().st_size == IMAGE_BYTES <= MAX_RAW,
            "Wrong disk size or file type")
    require(packed.stat().st_size < MAX_ASSET, "Compressed image exceeds the release limit")
    for path in (packed, raw):
        verify(path, sums[path.name])
    total = 0
    digest = hashlib.sha256()
    with lzma.open(packed) as stream:
        while chunk := stream.read(4 << 20):
            total += len(chunk)
            require(total <= IMAGE_BYTES, "Unexpected expanded image size")
            digest.update(chunk)
    require(total == IMAGE_BYTES and digest.hexdigest() == sums[raw.name], "Archive is not the tested image")


def check_layout(raw):
    table = json.loads(subprocess.check_output(["sfdisk", "--json", raw]))["partitiontable"]
    part, = table["partitions"]
    require(table["label"] == "dos" and table["sectorsize"] == 512 and part["type"] == "ef" and
            part["start"] == START and (part["start"] + part["size"]) * 512 == IMAGE_BYTES,
            "Expected one aligned UEFI system partition")
    kind = subprocess.check_output(["blkid", "-p", "-O", str(START * 512), "-s", "VERSION", "-o", "value", raw],
                                   text=True).strip()
    require(kind == "FAT32", "Expected FAT32")


def check_payload(raw, manifest):
    require(manifest["id"] == identity(), "Stale build; rebuild Photon")
    fat = f"{raw}@@{START * 512}"
    lines = subprocess.check_output(["mdir", "-i", fat, "-ab", "-s", "::/"], text=True).splitlines()
    allowlist("fat", [n.removeprefix("::/").rstrip("/") for n in lines])
    with tempfile.TemporaryDirectory(dir=raw.parent) as tmp:
        root = Path(tmp)
        media, ram = root / "usb", root / "ram"
        media.mkdir()
        ram.mkdir()
        subprocess.run(["mcopy", "-i", fat, "-s", "::/*", media], check=True)
        require(inventory(media) == manifest["fat"], "FAT readback mismatch")
        verify(media / "models" / MODEL["filename"], MODEL["sha256"])
        verify(media / "licenses/Qwen.txt", MODEL["licenseSha256"])
        require((media / "console/id").read_text().strip() == identity(), "Wrong medium identity")
        subprocess.run(["sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"], cwd=media, check=True)
        archive = root / "ram.cpio"
        subprocess.run(["zstd", "-qd", media / "console/initrd.zst", "-o", archive], check=True)
        names = subprocess.check_output(["cpio", "--quiet", "-it", "-F", archive], text=True).splitlines()
        allowlist("ram", names)
        subprocess.run(["cpio", "--quiet", "-id", "--no-absolute-filenames", "-F", archive], cwd=ram, check=True)
        require(inventory(ram) == manifest["ram"], "Initramfs readback mismatch")
        for name in SCRIPTS:
            dest = ram / ("init" if name == "init" else "usr/bin/" + name)
            verify(dest, sha(CONSOLE / name))
            require(os.access(dest, os.X_OK), "Launcher not executable")
        require((ram / "usr/bin/copilot").stat().st_size == 0, "Unexpected client payload")
        require((ram / "etc/client").read_text().split() == [
            CLIENT["binarySha256"], f"/media/usb/{BINARY}", CLIENT["licenseSha256"], f"/media/usb/{NOTICE}"
        ], "Client or license pin mismatch")
        require((ram / "etc/medium").read_bytes() == (media / "console/id").read_bytes(), "Wrong initramfs")
        require((ram / "etc/passwd").read_text().splitlines() == ["root:!:0:0:root:/root:/bin/sh"],
                "Unexpected runtime accounts")
        print(f"Verified {len(lines)} FAT paths and {len(names)} initramfs paths.")


def check_image():
    require(os.geteuid() != 0, "Inspect images unprivileged")
    image = DIST / f"{STEM}.img"
    sums = {line[66:]: line[:64] for line in (DIST / "image.sha256").read_text().splitlines()}
    check_archive(image, image.with_suffix(".img.xz"), sums)
    check_layout(image)
    check_payload(image, json.loads((DIST / "inventory.json").read_text()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="store_true", help="Check the public import only")
    if parser.parse_args().source:
        check_source()
    else:
        check_image()
