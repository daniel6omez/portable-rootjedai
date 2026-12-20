#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Qualify a clean commit and stage only distributable assets. Never publish."""

import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

from build import CLIENT, DIST, LOCK, MODEL, PROFILE, ROOT, STEM, download, require, sha, verify
from console import IMAGE_BYTES, MAX_ASSET, identity
from verify import PUBLIC, check_image, check_source


def helper(manifest):
    serial = identity()[:8].upper()
    pins = dict(version=PROFILE["version"], client=CLIENT, imageBytes=IMAGE_BYTES, build=identity(),
                uuid=serial[:4] + "-" + serial[4:], manifest=manifest["fat"]["SHA256SUMS"])
    template = (ROOT / "tools/provision.py").read_text()
    require(template.count("PINS = None") == 1, "Unexpected provisioning template")
    return template.replace("PINS = None", f"PINS = {pins!r}")


def sources(output, revision):
    # Preserve Debian's original .dsc, original tarballs, signatures and packaging changes.
    source_files = download(sources=True)
    snapshot = subprocess.check_output(["git", "archive", "--format=tar", "--prefix=rootjedai/", revision], cwd=ROOT)
    with tarfile.open(output, "w") as archive, tarfile.open(fileobj=io.BytesIO(snapshot)) as tree:
        for item in tree:
            if item.isfile():
                archive.addfile(item, tree.extractfile(item))
        for path in source_files:
            info = tarfile.TarInfo("debian/" + path.name)
            info.size = path.stat().st_size
            info.mtime = PROFILE["epoch"]
            with path.open("rb") as stream:
                archive.addfile(info, stream)
    expected = {"rootjedai/" + name: ROOT / name for name in PUBLIC}
    expected.update({"debian/" + path.name: path for path in source_files})
    with tarfile.open(output) as archive:
        require(sorted(archive.getnames()) == sorted(expected), "Unexpected, missing or duplicate source files")
        for item in archive:
            require(item.isfile(), "Only regular files belong in the source bundle")
            with archive.extractfile(item) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == sha(expected[item.name]),
                        "Source readback mismatch")


def sbom(raw_digest):
    policy = json.loads((ROOT / "profiles/distribution.json").read_text())
    parts = []
    for name, item in LOCK["packages"].items():
        origin = item["source"]
        rule = policy["sources"][origin]
        repo = LOCK["archives"][item["suite"]]
        url = f'https://snapshot.debian.org/archive/{repo["archive"]}/{repo["snapshot"]}/{item["path"]}'
        parts.append({
            "type": "library", "name": name, "version": item["version"],
            "hashes": [{"alg": "SHA-256", "content": item["sha256"]}],
            "externalReferences": [{"type": "distribution", "url": url}],
            "licenses": [{"license": {"name": rule["license"]}}],
            "properties": [{"name": "photon:source", "value": origin},
                           {"name": "photon:use", "value": rule["use"]},
                           {"name": "photon:notice", "value": f"licenses/debian/{name}.txt"}],
        })
    parts.append({
        "type": "machine-learning-model", "name": MODEL["repo"], "version": MODEL["revision"],
        "hashes": [{"alg": "SHA-256", "content": MODEL["sha256"]}],
        "licenses": [{"license": {"id": "Apache-2.0"}}],
        "externalReferences": [{"type": "distribution",
                                "url": f'https://huggingface.co/{MODEL["repo"]}/resolve/{MODEL["revision"]}/{MODEL["filename"]}'}],
    })
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "metadata": {"component": {"type": "operating-system", "name": "RootJedAI Photon Base",
                                       "version": PROFILE["version"],
                                       "hashes": [{"alg": "SHA-256", "content": raw_digest}]}},
            "components": parts}


def qualify(raw, digest):
    checks = []
    for case in ("recovery", "low-memory", "corrupt", "bad-client", "chat", "copilot"):
        start = time.monotonic()
        subprocess.run([sys.executable, "-B", ROOT / "tests/uefi.py", raw, "--case", case, "--require-kvm"],
                       check=True)
        checks.append({"case": case, "passed": True, "elapsedSeconds": round(time.monotonic() - start, 1)})
    verify(raw, digest)
    return checks


def stage():
    check_source()
    require(not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT), "Commit reviewed source first")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    check_image()
    raw, packed = DIST / f"{STEM}.img", DIST / f"{STEM}.img.xz"
    digest, archive_digest = sha(raw), sha(packed)
    checks = qualify(raw, digest)
    manifest = json.loads((DIST / "inventory.json").read_text())
    report = dict(commit=revision, edition=PROFILE["edition"], target=PROFILE["target"],
                  version=PROFILE["version"], build=identity(), imageSha256=digest, xzSha256=archive_digest,
                  imageBytes=raw.stat().st_size, archiveBytes=packed.stat().st_size, checks=checks, accelerator="kvm",
                  client="separate download, tested on a disposable copy", hardwareApproval="required")
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        out = Path(tmp)
        shutil.copyfile(packed, out / packed.name)
        verify(out / packed.name, archive_digest)
        sources(out / f"{STEM}-sources.tar", revision)
        (out / "add-copilot.py").write_text(helper(manifest))
        (out / "add-copilot.py").chmod(0o755)
        (out / "qualification.json").write_text(json.dumps(report, indent=2) + "\n")
        (out / "sbom.cdx.json").write_text(json.dumps(sbom(digest), indent=2) + "\n")
        shutil.copyfile(DIST / "inventory.json", out / "inventory.json")
        shutil.copyfile(ROOT / "docs/distribution.md", out / "NOTICES.md")
        assets = sorted(out.iterdir())
        require(all(0 < path.stat().st_size < MAX_ASSET for path in assets), "Release asset size out of range")
        (out / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in assets))
        target = DIST / "release"
        require(not target.exists(), "Move the previous dist/release aside before staging a new candidate")
        out.rename(target)
    print(f"Qualified {archive_digest} from {revision}. Awaiting hardware verification; nothing published.")


if __name__ == "__main__":
    stage()
