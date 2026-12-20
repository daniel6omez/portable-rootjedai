#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Install the unmodified upstream Copilot CLI on a mounted Photon volume. Preview by default."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

# Filled from the exact image and profile by the release builder.
PINS = None
BINARY = "copilot-linux-x64"
NOTICE = "copilot-license.txt"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(path, digest):
    check(path.is_file() and not path.is_symlink(), f"Invalid file: {path.name}")
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == digest, f"Checksum failed: {path.name}")


def inspect_disk(mount, disk, partition, pins):
    check(mount["fstype"] == "vfat" and "rw" in mount["options"].split(","), "Expected writable FAT32")
    check(mount["uuid"] == pins["uuid"], "Not this Photon release")
    check(disk["type"] == "disk" and disk["tran"] == "usb" and disk["rm"] is True and disk["ro"] is False,
          "Not a writable removable USB disk")
    check(disk["size"] >= pins["imageBytes"], "Device too small")
    check(partition["type"] == "part" and partition["ro"] is False and
          partition["maj:min"] == mount["maj:min"] and partition["mountpoints"] == [mount["target"]],
          "Unexpected or multiply mounted partition")
    # util-linux releases report an unmounted parent as [] or [null].
    check(disk["mountpoints"] in ([], [None]) and disk["children"] == [partition] and not partition.get("children"),
          "Expected a dedicated single-partition Photon drive")


def identity(volume, pins):
    check(volume not in (Path("/"), Path("/boot"), Path("/boot/efi"), Path("/efi")),
          "Refusing a system mount")
    info = subprocess.check_output(["findmnt", "-Jn", "-o", "TARGET,SOURCE,MAJ:MIN,FSTYPE,UUID,OPTIONS",
                                    "--mountpoint", volume])
    mounts = json.loads(info)["filesystems"]
    check(len(mounts) == 1, "Expected one mounted filesystem")
    mount = mounts[0]
    check(mount["target"] == str(volume) and mount["source"].startswith("/dev/"), "Not an exact device mount")
    sysdev = (Path("/sys/dev/block") / mount["maj:min"]).resolve(strict=True)
    check((sysdev / "partition").is_file(), "Not a partition")
    parent = sysdev.parent
    info = subprocess.check_output(["lsblk", "-Jbo", "NAME,MAJ:MIN,TYPE,RM,RO,TRAN,SIZE,MOUNTPOINTS",
                                    "--", "/dev/" + parent.name])
    devices = json.loads(info)["blockdevices"]
    check(len(devices) == 1 and len(devices[0].get("children", [])) == 1,
          "Expected one dedicated disk with only a Photon partition")
    disk = devices[0]
    part = disk["children"][0]
    inspect_disk(mount, disk, part, pins)
    check((volume / "console/id").read_text() == pins["build"] + "\n", "Build ID differs")
    verify(volume / "SHA256SUMS", pins["manifest"])
    for line in (volume / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name.startswith(("EFI/", "console/")):
            verify(volume / name, digest)
    return volume.stat().st_dev, (parent / "diskseq").read_text()


def download(url, dest, digest):
    subprocess.run(["curl", "-q", "-fSL", "--proto", "=https", "--proto-redir", "=https",
                    "--connect-timeout", "20", "--max-time", "1200", "-o", dest, url], check=True)
    verify(dest, digest)


def extract(archive, dest, client):
    verify(archive, client["archiveSha256"])
    with tarfile.open(archive, "r:gz") as bundle:
        member = bundle.getmember("copilot")
        check(member.isfile() and member.size == client["binarySize"], "Unexpected Copilot archive")
        with bundle.extractfile(member) as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    verify(dest, client["binarySha256"])


def install(volume, pins, confirm):
    initial = identity(volume, pins)
    client = pins["client"]
    expected = {NOTICE: client["licenseSha256"], BINARY: client["binarySha256"]}
    for name, digest in expected.items():
        dest = volume / name
        if dest.exists():
            verify(dest, digest)
    print(f"Photon {pins['version']} at {volume}: Copilot CLI {client['version']} from github.com/github/copilot-cli")
    if all((volume / name).exists() for name in expected):
        print("Already installed and verified.")
        return
    check(shutil.disk_usage(volume).free >= client["binarySize"] + 1048576, "Insufficient space")
    if not confirm:
        print("Preview only. Read GitHub's Copilot CLI license, then repeat with --install to add it.")
        return
    version = client["version"]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        download(f"https://raw.githubusercontent.com/github/copilot-cli/v{version}/LICENSE.md",
                 work / NOTICE, expected[NOTICE])
        download(f"https://github.com/github/copilot-cli/releases/download/v{version}/copilot-linux-x64.tar.gz",
                 work / "client.tar.gz", client["archiveSha256"])
        extract(work / "client.tar.gz", work / BINARY, client)
        # Hold the mount open and commit the verified executable last. Never format a disk.
        fd = os.open(volume, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            bound = Path("/proc/self/fd") / str(fd)
            check(os.fstat(fd).st_dev == initial[0], "Mount changed")
            for name, digest in expected.items():
                check(identity(volume, pins) == initial, "Drive changed")
                dest = bound / name
                if dest.exists():
                    verify(dest, digest)
                    continue
                with tempfile.NamedTemporaryFile(dir=bound, delete=False) as handle:
                    pending = Path(handle.name)
                    try:
                        with (work / name).open("rb") as src:
                            shutil.copyfileobj(src, handle)
                        handle.flush()
                        os.fsync(handle.fileno())
                        verify(pending, digest)
                        check(identity(volume, pins) == initial and not dest.exists(), "Target changed")
                        pending.rename(dest)
                    finally:
                        pending.unlink(missing_ok=True)
                os.fsync(fd)
                verify(dest, digest)
        finally:
            os.close(fd)
    check(identity(volume, pins) == initial, "Drive changed before final verification")
    print("Verified. Eject cleanly and boot Photon. GitHub sign-in happens only in the booted console.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("volume", type=Path, help="Exact mountpoint of the flashed Photon partition")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    try:
        check(PINS is not None, "Use add-copilot.py from the same release as your image")
        check(sys.platform == "linux" and os.geteuid() != 0, "Run as the Linux user who mounted the USB")
        install(args.volume.resolve(strict=True), PINS, args.install)
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError, KeyError) as error:
        sys.exit(f"Setup stopped: {error}")
