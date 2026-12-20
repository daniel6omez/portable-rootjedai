#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Assemble Photon in a new regular file. Never partition or mount a host device."""

import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from build import CLIENT, DIST, LOCK, MODEL, PROFILE, ROOT, STEM, require, sha, unpack, weights
from tools.provision import BINARY, NOTICE


CONSOLE = ROOT / "console"
SCRIPTS = ("init", "menu", "medium", "photon", "network", "assistant")
LIB = "usr/lib/x86_64-linux-gnu"
LIBRARIES = """
ld-linux-x86-64.so.2 libblkid.so.1 libc.so.6 libcap-ng.so.0 libcap.so.2 libcrypto.so.3
libdbus-1.so.3 libdl.so.2 libgcc_s.so.1 libggml-base.so.0 libggml.so.0 libgomp.so.1
libm.so.6 libmount.so.1 libnl-3.so.200 libnl-genl-3.so.200 libnl-route-3.so.200
libnss_dns.so.2 libnss_files.so.2 libpcre2-8.so.0 libpcsclite.so.1 libpthread.so.0
librt.so.1 libselinux.so.1 libsmartcols.so.1 libssl.so.3 libstdc++.so.6 libsystemd.so.0
libtinfo.so.6 libudev.so.1 libutil.so.1 libz.so.1 libzstd.so.1
llama/libllama.so.0 llama/libmtmd.so.0
""".split()
DRIVERS = {
    "boot": "xhci_pci ehci_pci uhci_hcd ohci_pci usb_storage uas sd_mod vfat nls_cp437 nls_ascii "
            "nls_iso8859-1 nls_utf8 hid_apple hid_generic usbhid hid_logitech_dj hid_logitech_hidpp "
            "intel_lpss_pci intel_lpss_acpi spi_pxa2xx_platform applespi nvme ahci ext4 exfat",
    "net": "r8152 cdc_ether cdc_ncm ax88179_178a asix rndis_host e1000e igb realtek r8169 ath9k",
}
START = 2048
IMAGE_BYTES = PROFILE["imageMiB"] * 1048576
MAX_RAW = 3_800_000_000
MAX_ASSET = 2 ** 31


def target(folder, name):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def copy(system, dest, name, output=None):
    path = (system / name).resolve(strict=True)
    require(path.is_relative_to(system) and path.is_file(), f"Not a regular package file: {name}")
    shutil.copyfile(path, target(dest, output or name))


def identity():
    files = [ROOT / "console.py", ROOT / "build.py", ROOT / "tools/provision.py", ROOT / "profiles/photon.json",
             ROOT / "profiles/debian.lock.json", ROOT / "LICENSE", ROOT / "LICENSES/MIT.txt",
             CONSOLE / "START-HERE.txt", CONSOLE / "grub.cfg", *(CONSOLE / f for f in SCRIPTS)]
    return hashlib.sha256("".join(map(sha, files)).encode()).hexdigest()


def drivers(system, root):
    kernel, = (system / "usr/lib/modules").iterdir()
    subprocess.run(["depmod", "-b", system, kernel.name], check=True)
    copied = set()
    for group, modules in DRIVERS.items():
        for name in modules.split():
            result = subprocess.check_output(["modprobe", "-C", "/dev/null", "-d", system,
                                              "-S", kernel.name, "--show-depends", name], text=True)
            for line in result.splitlines():
                if line.startswith("builtin "):
                    continue
                action, filename, *_ = line.split()
                path = Path(filename).resolve(strict=True)
                require(action == "insmod" and path.is_relative_to(kernel) and path.name.endswith(".ko.xz"),
                        f"Unexpected module dependency: {line}")
                if path in copied:
                    continue
                copied.add(path)
                # insmod runs in dependency order; no kernel module database in the guest.
                dest = target(root, f"modules/{group}/{len(copied):03}-{path.stem}")
                dest.write_bytes(lzma.decompress(path.read_bytes()))
    return kernel.name


def inventory(directory):
    return {str(p.relative_to(directory)): ("link:" + str(p.readlink()) if p.is_symlink() else sha(p))
            for p in sorted(directory.rglob("*")) if p.is_symlink() or p.is_file()}


def normalize(directory):
    for path in directory.rglob("*"):
        os.utime(path, (PROFILE["epoch"], PROFILE["epoch"]), follow_symlinks=False)


def ramdisk(system, work, media, build_id):
    root = work / "root"
    for name in ("bin", "sbin", "usr/bin", "usr/sbin", "lib64", "proc", "sys", "dev", "tmp",
                 "run", "root", "media/usb", "etc"):
        (root / name).mkdir(parents=True, exist_ok=True)
    version = drivers(system, root)
    copy(system, media, "boot/vmlinuz-" + version, "console/vmlinuz")
    copy(system, media, "boot/config-" + version, "licenses/kernel.config")
    for name in ("bin/busybox", "bin/bash", "bin/setpriv", "bin/setfont", "bin/lsblk", "bin/wpa_passphrase",
                 "bin/llama-server", "bin/llama-cli", "sbin/blkid", "sbin/wpa_supplicant"):
        path = Path("usr") / name
        copy(system, root, path)
        (root / path).chmod(0o755)
    for name in LIBRARIES:
        copy(system, root, f"{LIB}/{name}")
    (root / LIB / "ld-linux-x86-64.so.2").chmod(0o755)
    backends = list((system / LIB / "ggml/backends0").glob("libggml-cpu-*.so"))
    require("libggml-cpu-x64.so" in {p.name for p in backends}, "Missing baseline CPU backend")
    for path in backends:
        copy(system, root, path.relative_to(system))
    for path in (system / "usr/lib/locale/C.utf8").rglob("*"):
        if path.is_file():
            copy(system, root, path.relative_to(system))
    copy(system, root, "usr/share/terminfo/l/linux")
    copy(system, root, "etc/ssl/openssl.cnf")
    certs = sorted((system / "usr/share/ca-certificates/mozilla").glob("*.crt"))
    require(certs, "Missing trusted roots")
    target(root, "etc/ssl/certs/ca-certificates.crt").write_bytes(b"\n".join(p.read_bytes() for p in certs))
    font = system / "usr/share/consolefonts/Lat15-TerminusBold24x12.psf.gz"
    (root / "etc/photon.psf").write_bytes(gzip.decompress(font.read_bytes()))
    (root / "lib").symlink_to("usr/lib")
    (root / "lib64/ld-linux-x86-64.so.2").symlink_to("../lib/x86_64-linux-gnu/ld-linux-x86-64.so.2")
    (root / "bin/sh").symlink_to("../usr/bin/busybox")
    (root / "bin/bash").symlink_to("../usr/bin/bash")
    (root / "usr/bin/copilot").touch()
    (root / "etc/resolv.conf").symlink_to("/run/resolv.conf")
    fat = build_id[:8].upper()
    configs = {
        "passwd": "root:!:0:0:root:/root:/bin/sh",
        "group": "root:x:0:\ntty:x:5:",
        "hosts": "127.0.0.1 localhost photon\n::1 localhost",
        "inittab": "tty1::respawn:/usr/bin/menu\n::ctrlaltdel:/bin/reboot\n::shutdown:/bin/sync",
        "model": f'{MODEL["sha256"]}  {MODEL["filename"]}',
        "client": (f'{CLIENT["binarySha256"]}  /media/usb/{BINARY}\n'
                   f'{CLIENT["licenseSha256"]}  /media/usb/{NOTICE}'),
        "medium": build_id, "fat-id": f"{fat[:4]}-{fat[4:]}",
    }
    for name, text in configs.items():
        (root / "etc" / name).write_text(text + "\n")
    for name in SCRIPTS:
        dest = root / ("init" if name == "init" else f"usr/bin/{name}")
        shutil.copyfile(CONSOLE / name, dest)
        dest.chmod(0o755)
    normalize(root)
    paths = "".join(f"{p.relative_to(root)}\n" for p in sorted(root.rglob("*")))
    archive = work / "ram.cpio"
    with archive.open("wb") as output:
        subprocess.run(["cpio", "--quiet", "--reproducible", "--owner=0:0", "-o", "-H", "newc"],
                       input=paths.encode(), cwd=root, stdout=output, check=True)
    subprocess.run(["zstd", "-q", "-9", archive, "-o", media / "console/initrd.zst"], check=True)
    return inventory(root)


def assemble(work):
    system, media = work / "debian", work / "media"
    system.mkdir()
    unpack(system)
    model, notice = weights()
    build_id = identity()
    copy(system, media, "usr/lib/grub/x86_64-efi/monolithic/grubx64.efi", "EFI/BOOT/BOOTX64.EFI")
    shutil.copyfile(CONSOLE / "grub.cfg", target(media, "EFI/debian/grub.cfg"))
    target(media, "console/id").write_text(build_id + "\n")
    target(media, "console/format").write_text("rootjedai-photon-v1\n")
    shutil.copyfile(CONSOLE / "START-HERE.txt", media / "START-HERE.txt")
    shutil.copyfile(model, target(media, f"models/{model.name}"))
    ram = ramdisk(system, work, media, build_id)
    legal = media / "licenses"
    shutil.copyfile(notice, legal / "Qwen.txt")
    shutil.copyfile(ROOT / "LICENSE", legal / "0BSD.txt")
    shutil.copyfile(ROOT / "LICENSES/MIT.txt", legal / "MIT.txt")
    for name in LOCK["packages"]:
        copy(system, legal, f"usr/share/doc/{name}/copyright", f"debian/{name}.txt")
    fonts = system / "usr/share/doc/keyboard-configuration/copyright.fonts.gz"
    (legal / "fonts.txt").write_bytes(gzip.decompress(fonts.read_bytes()))
    for path in sorted((system / "usr/share/common-licenses").iterdir()):
        copy(system, legal, path.relative_to(system), f"common-licenses/{path.name}")
    contents = inventory(media)
    (media / "SHA256SUMS").write_text("".join(f"{v}  {k}\n" for k, v in contents.items()))
    contents["SHA256SUMS"] = sha(media / "SHA256SUMS")
    normalize(media)
    return {"id": build_id, "fat": contents, "ram": ram}


def disk(media, image, build_id):
    require(IMAGE_BYTES <= MAX_RAW, "Image exceeds the 4 GB edition budget")
    with image.open("xb") as stream:
        stream.truncate(IMAGE_BYTES)
    sectors = IMAGE_BYTES // 512 - START
    layout = f"label: dos\nlabel-id: 0x{build_id[:8]}\nunit: sectors\n\nstart={START}, size={sectors}, type=ef\n"
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--quiet", "--wipe", "never",
                    "--wipe-partitions", "never", image], input=layout, text=True, check=True)
    fat = f"{image}@@{START * 512}"
    subprocess.run(["mformat", "-i", fat, "-F", "-N", "0x" + build_id[:8],
                    "-H", str(START), "-T", str(sectors), "-v", "PHOTON", "::"], check=True)
    subprocess.run(["mcopy", "-i", fat, "-sm", *sorted(media.iterdir()), "::/"], check=True)
    return fat


def build():
    require(os.geteuid() != 0, "Build as an ordinary user, not root.")
    os.umask(0o022)
    os.environ.update(TZ="UTC", SOURCE_DATE_EPOCH=str(PROFILE["epoch"]), LC_ALL="C")
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        work = Path(tmp).resolve()
        contents = assemble(work)
        image = work / f"{STEM}.img"
        disk(work / "media", image, contents["id"])
        subprocess.run(["xz", "-0", "--threads=2", "--keep", image], check=True)
        packed = image.with_suffix(".img.xz")
        require(packed.stat().st_size < MAX_ASSET, "Image too large for GitHub Releases")
        report = work / "inventory.json"
        report.write_text(json.dumps(contents, indent=2, sort_keys=True) + "\n")
        sums = work / "image.sha256"
        sums.write_text("".join(f"{sha(p)}  {p.name}\n" for p in (image, packed)))
        for file in (image, packed, report, sums):
            file.replace(DIST / file.name)
        print(f"Built {STEM}.img.xz ({(DIST / packed.name).stat().st_size:,} bytes). No USB written.")


if __name__ == "__main__":
    try:
        build()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Build stopped: {error}")
