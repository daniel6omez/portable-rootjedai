#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Drive real UEFI, GRUB and the Linux console from outside a disposable VM."""

import argparse
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build import CLIENT, MODEL, fetch
from console import START
from tools.provision import BINARY, NOTICE, extract


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


class Guest:
    def __init__(self, proc, tmp):
        self.proc = proc
        self.path = tmp / "frame.ppm"
        with gzip.open("/usr/share/consolefonts/Lat15-TerminusBold24x12.psf.gz") as font:
            data = font.read()
        _, _, offset, _, _, length, self.h, self.w = struct.unpack_from("<8I", data)
        self.glyphs = {data[offset+i*length:offset+(i+1)*length]: chr(i) for i in range(32, 127)}
        require("QMP" in self.receive(), "QMP did not initialize")
        self.qmp("qmp_capabilities")

    def receive(self):
        line = self.proc.stdout.readline()
        require(line, "QEMU stopped unexpectedly")
        return json.loads(line)

    def qmp(self, command, **args):
        self.proc.stdin.write(json.dumps({"execute": command, "arguments": args}).encode() + b"\n")
        self.proc.stdin.flush()
        while True:
            result = self.receive()
            if "event" not in result:
                require("return" in result, str(result))
                return result["return"]

    def press(self, *keys):
        self.qmp("send-key", keys=[{"type": "qcode", "data": k} for k in keys], **{"hold-time": 30})
        time.sleep(0.09)

    def line(self, text):
        names = {" ": "spc", "/": "slash", ".": "dot", "-": "minus", "!": "1", "$": "4",
                 "(": "9", ")": "0", "^": "6", ",": "comma", "<": "comma",
                 "_": "minus", ">": "dot", "&": "7", "|": "backslash", ";": "semicolon",
                 ":": "semicolon", "=": "equal", "*": "8", "'": "apostrophe"}
        for char in text:
            modifiers = ["shift"] if char.isupper() or char in "!$_>&|:*()^<" else []
            self.press(*modifiers, names.get(char, char.lower()))
        self.press("ret")

    def frame(self):
        self.qmp("screendump", filename=str(self.path))
        with Image.open(self.path) as image:
            return image.copy()

    def read(self):
        # Match the exact PSF glyphs, not OCR guesses or in-guest success strings.
        frame = self.frame().convert("L").point([0] + [255]*255, mode="1")
        w, h = self.w, self.h
        rows = []
        for y in range(0, frame.height-h+1, h):
            line = frame.crop((0, y, frame.width, y+h))
            bounds = line.getbbox()
            cols = range(0, bounds[2], w) if bounds else ()
            rows.append("".join(self.glyphs.get(line.crop((x, 0, x+w, h)).tobytes(), "?")
                                for x in cols).rstrip())
        return "\n".join(rows).rstrip(" \n?")

    def wait(self, *markers, last=None, timeout=55):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            text = self.read()
            if all(m in text for m in markers) and (not last or text.endswith(last)):
                return text
            if any(error in text for error in ("Automatic start stopped.", "Kernel panic", "Out of memory:")):
                raise RuntimeError("Guest startup failed; test the local image for details")
            time.sleep(0.6)
        raise RuntimeError(f"Missing guest output: {markers} / {last}")

    def shell(self, command, *markers):
        self.line(command)
        prompt = "# " + command + "\n"
        result = "\n" + self.wait(prompt, *markers, last="#").rsplit(prompt, 1)[-1]
        require(all(m in result for m in markers), "Marker missing from the latest command")
        return result

    def check_root(self):
        self.shell("id", "uid=0(root) gid=0(root)")
        self.shell("pwd", "\n/root/work\n")
        self.shell("hostname", "\nphoton\n")
        self.shell("wc -l /proc/swaps", "1 /proc/swaps")
        text = self.shell("grep CapEff /proc/self/status", "CapEff:")
        caps = re.findall(r"CapEff:\s+([a-f0-9]+)", text)[-1]
        require(int(caps, 16) != 0, "Root shell missing effective capabilities")
        return caps

    def select_recovery(self):
        end = time.monotonic() + 120
        while time.monotonic() < end:
            colors = self.frame().getcolors(1024) or []
            if any(n > 4000 and r < 100 and g > 130 and b > 130 for n, (r, g, b) in colors):
                self.press("down")
                self.press("down")
                self.press("ret")
                return
            time.sleep(0.2)
        raise RuntimeError("GRUB never offered recovery")


@contextmanager
def machine(image, ram=4096, *, require_kvm=False):
    require(os.geteuid() != 0, "Do not run QEMU as root")
    require(image.is_file() and not image.is_symlink() and "," not in str(image), "Use a regular image file")
    ovmf = Path(os.environ.get("OVMF_DIR", "/usr/share/OVMF"))
    accel = "kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg"
    require(not require_kvm or accel == "kvm", "Release guest needs read/write access to /dev/kvm")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        nvram = folder / "vars.fd"
        shutil.copyfile(ovmf / "OVMF_VARS_4M.fd", nvram)
        cmd = ["qemu-system-x86_64", "-nodefaults", "-no-user-config", "-no-reboot",
               "-machine", "q35,accel=" + accel, "-cpu", "host" if accel == "kvm" else "max",
               "-smp", "2", "-m", str(ram), "-nic", "none", "-display", "none", "-qmp", "stdio",
               "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf}/OVMF_CODE_4M.fd",
               "-drive", f"if=pflash,format=raw,file={nvram}",
               "-device", "VGA", "-device", "qemu-xhci,id=xhci", "-device", "usb-kbd,bus=xhci.0",
               "-drive", f"file={image},format=raw,if=none,snapshot=on,id=boot",
               "-device", "usb-storage,drive=boot,id=stick,bus=xhci.0,removable=on,bootindex=1"]
        for directory in os.environ.get("QEMU_DATA_DIRS", "").split(os.pathsep):
            if directory:
                cmd.extend(["-L", directory])
        print(f"UEFI: {accel}, 2 vCPUs, {ram} MiB, no NIC, disposable USB snapshot", flush=True)
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                guest = Guest(proc, folder)
                yield guest
                disk = next(row["stats"] for row in guest.qmp("query-blockstats") if row["device"] == "boot")
                require(disk["rd_bytes"] > 0 and disk["wr_bytes"] == 0, "Unexpected USB I/O")
                guest.line("poweroff")
                require(proc.wait(timeout=40) == 0, "Power-off failed")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=20)


def check_base(guest, case):
    if case == "recovery":
        guest.select_recovery()
    client = "Client verification failed" if case == "bad-client" else "Base: Copilot not installed"
    guest.wait("RootJedAI Photon", client, last="#", timeout=240)
    caps = guest.check_root()
    if case == "recovery":
        guest.shell("cat /proc/cmdline", "photon.mode=shell")
    if case == "bad-client":
        guest.shell("test ! -s /usr/bin/copilot && echo BLOCKED", "\nBLOCKED\n")
    guest.shell("cat /media/usb/console/format", "rootjedai-photon-v1")
    guest.shell("photon offline", "Use photon chat or see START-HERE.txt.")
    print("Unattended root shell, FAT mount, swap and optional-client checks passed", flush=True)
    if case in ("low-memory", "corrupt"):
        message = "MiB available." if case == "low-memory" else "Model checksum mismatch."
        guest.shell("photon chat", message)
        print("Rejected", case, "without starting a provider.", flush=True)
    if case != "chat":
        return
    memory = guest.shell("grep MemAvailable /proc/meminfo", "MemAvailable:")
    available = int(re.search(r"MemAvailable:\s+(\d+)", memory)[1]) // 1024
    print(f"Available before direct chat: {available} MiB", flush=True)
    # Observe the running foreground client from the guest shell, not a test hook in the image.
    guest.line("(until pidof llama-cli; do sleep 1; done; cat /proc/$(pidof llama-cli)/status >/tmp/observed) &")
    guest.line("photon chat")
    guest.wait("available commands:", "qwen2.5-coder", last=">", timeout=600)
    guest.line("Reply with just the word ORBIT.")
    start = time.monotonic()
    text = guest.wait("\nORBIT", last=">", timeout=240)
    require(any(row.strip() in ("ORBIT", "ORBIT.") for row in text.splitlines()), "No separate model reply")
    print(f"Real local reply after {time.monotonic()-start:.1f}s", flush=True)
    guest.line("/exit")
    guest.wait(last="#")
    status = guest.shell("grep -E 'Uid|Gid|CapEff' /tmp/observed", "Uid:", "Gid:", "CapEff:")
    check_privileges(status, caps)
    guest.check_root()
    print("Root llama-cli confirmed; root shell restored.", flush=True)


def check_privileges(text, expected_caps):
    for label in ("Uid", "Gid"):
        matches = re.findall(rf"(?m)^{label}:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", text)
        require(matches and matches[-1] == ("0",) * 4, f"Wrong {label} for running process")
    require(re.findall(r"CapEff:\s+([a-f0-9]+)", text)[-1] == expected_caps, "Root privileges changed")


def enter_client(guest):
    # Trust the empty guest workspace for this launch only, independently of tool approvals.
    guest.wait("Confirm folder trust", "/root/work", timeout=420)
    guest.press("ret")
    guest.wait("Interactive", "Allow All", "qwen2.5-coder", timeout=180)


def check_client(guest):
    guest.wait("GitHub unreachable", "Starting root llama-server", timeout=600)
    enter_client(guest)
    guest.line("!id > /tmp/tool-id")
    guest.wait("Shell id")
    guest.line("!cat /proc/$$/status > /tmp/tool")
    guest.wait("Shell cat /proc/$$")
    guest.line("!readlink /proc/self/ns/net > /tmp/agent-net")
    guest.wait("Shell readlink /proc/self/ns/net")
    # Node names its main thread MainThread. Inspect executable identity, not just comm.
    guest.line("!readlink /proc/$(pidof copilot | cut -d ' ' -f 1)/exe > /tmp/cli")
    guest.wait("Shell readlink /proc/$(pidof copilot")
    time.sleep(1)
    for proc in ("llama-server", "copilot"):
        guest.line(f"!cat /proc/$(pidof {proc} | cut -d ' ' -f 1)/status > /tmp/{proc}")
        guest.wait(f"Shell cat /proc/$(pidof {proc}")
        time.sleep(1)
    guest.line("!netstat -lnt > /tmp/sockets")
    guest.wait("netstat -lnt")
    # The public model metadata is not an inference request.
    guest.line("!wget -T 3 -O - --post-data x http://127.0.0.1:8080/v1/chat/completions")
    guest.wait("401", timeout=45)
    guest.line("/exit")
    guest.wait("root shell", last="#", timeout=120)
    caps = guest.check_root()
    guest.shell("cat /tmp/tool-id", "uid=0(root) gid=0(root)")
    guest.shell("cat /tmp/cli", "/copilot")
    for proc in ("llama-server", "copilot", "tool"):
        text = guest.shell("grep -E 'Name|Uid|Gid|CapEff' /tmp/" + proc, "Name:", "Uid:", "CapEff:")
        if proc == "llama-server":
            require(re.search(r"Name:\s+llama-server", text), "Wrong inference process")
        check_privileges(text, caps)
    text = guest.shell("cat /tmp/sockets", "127.0.0.1:8080")
    require("0.0.0.0:8080" not in text and ":::8080" not in text, "Public listener")
    agent_net = guest.shell("cat /tmp/agent-net", "net:[")
    console_net = guest.shell("readlink /proc/self/ns/net", "net:[")
    require(re.search(r"net:\[\d+\]", agent_net)[0] != re.search(r"net:\[\d+\]", console_net)[0],
            "Offline client shared the console network namespace")
    guest.shell("pidof llama-server || echo STOPPED", "\nSTOPPED\n")
    guest.shell("ls -d /tmp/photon.* >/dev/null 2>&1 || echo CLEAN", "\nCLEAN\n")
    guest.shell("photon online", "No usable wired connection")
    guest.line("photon offline")
    enter_client(guest)
    guest.line("!id > /tmp/again")
    guest.wait("Shell id")
    guest.line("/exit")
    guest.wait(last="#", timeout=120)
    guest.shell("cat /tmp/again", "uid=0(root) gid=0(root)")
    guest.shell("pidof llama-server || echo STOPPED", "\nSTOPPED\n")
    print("Root Copilot, shell tool, isolated inference, 401, cleanup and relaunch passed.", flush=True)


@contextmanager
def fixture(image, case):
    if case not in ("copilot", "corrupt", "bad-client"):
        yield image
        return
    # Keep full-sized copies on the build volume, not a small shared /tmp tmpfs.
    with tempfile.TemporaryDirectory(dir=image.resolve().parent) as tmp:
        work = Path(tmp)
        clone = work / "candidate.img"
        shutil.copyfile(image, clone)
        fat = f"{clone}@@{START*512}"
        if case == "corrupt":
            subprocess.run(["mcopy", "-o", "-i", fat, "-", "::/models/" + MODEL["filename"]],
                           input=b"bad", check=True)
        elif case == "bad-client":
            subprocess.run(["mcopy", "-i", fat, "-", "::/" + BINARY], input=b"bad", check=True)
        else:
            version = CLIENT["version"]
            archive = fetch("copilot-linux-x64.tar.gz", CLIENT["archiveSha256"],
                            f"https://github.com/github/copilot-cli/releases/download/v{version}/copilot-linux-x64.tar.gz")
            notice = fetch("copilot.LICENSE", CLIENT["licenseSha256"],
                           f"https://raw.githubusercontent.com/github/copilot-cli/v{version}/LICENSE.md")
            extract(archive, work / BINARY, CLIENT)
            shutil.copyfile(notice, work / NOTICE)
            subprocess.run(["mcopy", "-i", fat, work / NOTICE, work / BINARY, "::/"], check=True)
        yield clone


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--require-kvm", action="store_true", help="Refuse a software-emulated release test")
    parser.add_argument("--case", choices=("smoke", "chat", "low-memory", "recovery", "corrupt", "bad-client", "copilot"),
                        default="smoke")
    args = parser.parse_args()
    require(args.image.is_file() and not args.image.is_symlink(), "Expected a regular image")
    ram = 1024 if args.case == "low-memory" else 4096
    with fixture(args.image, args.case) as image, machine(image, ram, require_kvm=args.require_kvm) as guest:
        if args.case == "copilot":
            check_client(guest)
        else:
            check_base(guest, args.case)
