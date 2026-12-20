#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Download, verify and write Photon to one explicitly confirmed spare Linux USB."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

# From the attested qualification.json, not a checksum supplied by the download.
VERSION = "0.1.0"
ARCHIVE_SIZE = 1134589688
ARCHIVE_SHA = "ab24a9ec8fba56585f87191f5fe9e1ea9c9dfbd37309e01d5940447e76daf1c1"
IMAGE_SIZE = 1610612736
IMAGE_SHA = "e7c64bedb9a0f6f4e88aaacdec7b277a13fe1f27be355ca41f63ceb44f73105a"
FILENAME = f"rootjedai-photon-4gb-x86_64-uefi-v{VERSION}.img.xz"
URL = f"https://github.com/daniel6omez/portable-rootjedai/releases/download/v{VERSION}/{FILENAME}"
CHUNK = 4 * 1024 * 1024


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify_archive(path):
    check(path.is_file() and not path.is_symlink() and path.stat().st_size == ARCHIVE_SIZE,
          f"Expected the original {FILENAME} ({ARCHIVE_SIZE:,} bytes)")
    with path.open("rb") as stream:
        check(hashlib.file_digest(stream, "sha256").hexdigest() == ARCHIVE_SHA,
              "Archive checksum mismatch. Nothing was written to USB.")


def archive(local):
    path = local or Path(FILENAME)
    if local is not None or path.exists() or path.is_symlink():
        verify_archive(path)
        return path
    check(shutil.disk_usage(path.parent).free >= ARCHIVE_SIZE, "Not enough free space for the download")
    print(f"Downloading Photon v{VERSION} to {path} ...", flush=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part = Path(tmp) / "download"
        result = subprocess.run(["curl", "-q", "-fL", "--proto", "=https", "--proto-redir", "=https",
                                 "--retry", "2", "--connect-timeout", "20", "--max-filesize", str(ARCHIVE_SIZE),
                                 "--output", part, URL])
        check(result.returncode == 0, "Download failed. Check your connection and whether the release is public.")
        verify_archive(part)
        os.link(part, path)  # Never replace a file that appeared during the download.
    return path


def expand(path, raw):
    check(shutil.disk_usage(".").free >= IMAGE_SIZE, "Not enough space to stage the verified raw image")
    print("Verifying the expanded image before opening any drive ...", flush=True)
    with lzma.open(path) as stream:
        while data := stream.read(CHUNK):
            check(raw.tell() + len(data) <= IMAGE_SIZE, "Unexpected expanded image size")
            raw.write(data)
    check(raw.tell() == IMAGE_SIZE, "Incomplete image")
    raw.seek(0)
    check(hashlib.file_digest(raw, "sha256").hexdigest() == IMAGE_SHA, "Raw image checksum mismatch")
    raw.seek(0)


@dataclass(frozen=True)
class Drive:
    name: str
    number: int
    generation: int
    size: int
    model: str


def rejection(disk):
    if not re.fullmatch(r"sd[a-z]+", disk["name"]) or disk["rm"] is not True or disk["ro"] is not False:
        return "not writable removable media"
    if disk["log-sec"] != 512 or disk["size"] < max(4_000_000_000, IMAGE_SIZE):
        return "requires 4 GB or larger and 512-byte logical sectors"
    parts = disk.get("children", [])
    if any(node["mountpoints"] not in ([], [None]) for node in [disk, *parts]):
        return "in use; unmount the spare's volumes without ejecting it"
    # Never overwrite an existing whole-volume field stick, EFI disk, or complex layout.
    if disk["fstype"] or disk["pttype"] not in (None, "dos"):
        return "existing whole-drive filesystem or unsupported partition table"
    if not parts and disk["pttype"] is None:
        return None
    if len(parts) != 1 or disk["pttype"] != "dos":
        return "expected blank media or one MBR data partition"
    part = parts[0]
    if (part["type"] != "part" or part.get("children") or part["ro"] is not False or
            part["fstype"] not in ("vfat", "exfat") or not re.fullmatch(r"0x0?[1467bce]", part["parttype"] or "", re.I)):
        return "not a single FAT or exFAT data partition"
    return None


def select_drive():
    fields = "NAME,MAJ:MIN,TYPE,RM,RO,TRAN,SIZE,LOG-SEC,MODEL,MOUNTPOINTS,PTTYPE,PARTTYPE,FSTYPE"
    devices = json.loads(subprocess.check_output(["lsblk", "-Jbo", fields]))["blockdevices"]
    candidates = []
    for disk in devices:
        if disk["type"] != "disk" or disk["tran"] != "usb":
            continue
        reason = rejection(disk)
        if reason:
            print(f"Skipping /dev/{disk['name']}: {reason}.", file=sys.stderr)
            continue
        number = os.makedev(*map(int, disk["maj:min"].split(":")))
        generation = int((Path("/sys/class/block") / disk["name"] / "diskseq").read_text())
        candidates.append(Drive(disk["name"], number, generation, disk["size"], disk["model"]))
    check(len(candidates) == 1, f"Found {len(candidates)} eligible drives. Connect exactly one unmounted spare USB.")
    return candidates[0]


@contextmanager
def open_drive(drive):
    import fcntl
    try:
        import dbus
    except ImportError as error:
        raise ValueError("Install python3-dbus and udisks2 or use Raspberry Pi Imager") from error
    service = "org.freedesktop.UDisks2"
    try:
        obj = dbus.SystemBus().get_object(service, "/org/freedesktop/UDisks2/block_devices/" + drive.name)
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties").GetAll(service + ".Block")
        check(not props["HintSystem"] and not props["HintIgnore"] and not props["ReadOnly"] and
              props["DeviceNumber"] == drive.number, "System, reserved or changed device")
        flags = dbus.Int32(os.O_EXCL | os.O_SYNC | os.O_CLOEXEC)
        fd = dbus.Interface(obj, service + ".Block").OpenDevice("rw", {"flags": flags}, timeout=120).take()
    except dbus.DBusException as error:
        raise ValueError(f"UDisks could not grant exclusive device access: {error}") from error
    with os.fdopen(fd, "r+b", buffering=0) as device:
        info = os.fstat(fd)
        check(stat.S_ISBLK(info.st_mode) and info.st_rdev == drive.number, "Wrong device descriptor")
        # Linux BLKGETDISKSEQ and BLKGETSIZE64 identify the opened disk even if its name was reused.
        generation = int.from_bytes(fcntl.ioctl(fd, 0x80081280, bytes(8)), sys.byteorder)
        size = int.from_bytes(fcntl.ioctl(fd, 0x80081272, bytes(8)), sys.byteorder)
        check((generation, size) == (drive.generation, drive.size), "USB changed during authorization")
        check(select_drive() == drive, "USB layout changed during authorization")
        yield device


def transfer(raw, device):
    device.seek(0)
    written, progress = 0, -1
    while data := raw.read(CHUNK):
        check(written + len(data) <= IMAGE_SIZE, "Unexpected image size")
        check(device.write(data) == len(data), "Incomplete USB write")
        written += len(data)
        percent = written * 100 // IMAGE_SIZE
        if percent != progress:
            print(f"\rWriting: {percent}%", end="", flush=True)
            progress = percent
    check(written == IMAGE_SIZE, "Incomplete image")
    print("\nFlushing and reading back the USB ...", flush=True)
    device.flush()
    os.fsync(device.fileno())
    os.posix_fadvise(device.fileno(), 0, IMAGE_SIZE, os.POSIX_FADV_DONTNEED)
    device.seek(0)
    digest = hashlib.sha256()
    remaining = IMAGE_SIZE
    while remaining:
        data = device.read(min(remaining, CHUNK))
        check(data, "Incomplete USB readback")
        digest.update(data)
        remaining -= len(data)
    check(digest.hexdigest() == IMAGE_SHA, "USB readback checksum mismatch")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, help="Use an existing signed Photon archive instead of downloading")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--download-only", action="store_true", help="Save and verify the .img.xz without a USB")
    modes.add_argument("--check", action="store_true", help="Verify the image and check drive eligibility; never write USB")
    args = parser.parse_args(argv)
    check(sys.version_info >= (3, 11), "Python 3.11 or newer is required")
    check(sys.platform == "linux" and os.geteuid() != 0, "Use a normal Linux desktop account, not sudo")
    if args.download_only:
        print("Verified:", archive(args.image))
        return
    check(args.check or sys.stdin.isatty(), "Run interactively to confirm the USB. Unattended writes are disabled.")
    drive = select_drive()
    print(f"Spare USB: /dev/{drive.name}   {drive.model!r}   {drive.size / 1e9:.2f} GB")
    path = archive(args.image)
    with tempfile.TemporaryFile(dir=".") as raw:
        expand(path, raw)
        check(select_drive() == drive, "USB changed while preparing the image")
        if args.check:
            print("Image and drive checks passed. No USB write requested.")
            return
        confirm = f"ERASE /dev/{drive.name}"
        print(f"WARNING: This will destroy data on /dev/{drive.name} ({drive.model!r}, {drive.size / 1e9:.2f} GB).")
        check(input(f"Type {confirm} to continue: ") == confirm, "Canceled. No USB write requested.")
        check(select_drive() == drive, "USB changed during confirmation")
        with open_drive(drive) as device:
            try:
                transfer(raw, device)
            except (OSError, ValueError, KeyboardInterrupt):
                print("Write or verification failed. Do not boot this USB.", file=sys.stderr)
                raise
    print("USB verified. Eject safely, boot x86-64 UEFI and run: photon chat")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, EOFError, lzma.LZMAError, subprocess.CalledProcessError) as error:
        sys.exit(f"Photon setup stopped: {error}")
    except KeyboardInterrupt:
        sys.exit("\nPhoton setup interrupted.")
