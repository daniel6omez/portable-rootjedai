# SPDX-License-Identifier: MIT
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import build
import release
import verify
from tools import flash, provision


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def tool(self, name, body):
        tool = self.work / name
        tool.write_text("#!/bin/sh\nset -eu\n" + body)
        tool.chmod(0o700)


class LauncherTests(Workspace):
    def test_ethernet_and_probe_are_both_required_and_failure_is_isolated(self):
        routing = (build.ROOT / "console/network").read_text().split("\nmode=$1\n", 1)[1]
        self.tool("unshare", 'echo "isolate $*"')
        script = """
            connect() { return "$lease"; }
            timeout() { return "$probe"; }
            disconnect() { echo disconnected; }
            mode=$1
        """
        for lease, probe in ((0, 0), (1, 0), (0, 1)):
            result = subprocess.check_output(["/bin/sh", "-eu", "-c", script + routing, "network", "auto"],
                                             env={"lease": str(lease), "probe": str(probe),
                                                  "PATH": str(self.work)}, text=True).strip()
            if lease or probe:
                self.assertEqual(result.splitlines()[-2:], [
                    "disconnected", "isolate -n -f -p --mount-proc /usr/bin/assistant offline"])
            else:
                self.assertEqual(result, "isolate -f -p --mount-proc /usr/bin/assistant online")

    def launch(self, **env):
        code = (build.ROOT / "console/assistant").read_text()
        # Keep the production launch and error paths, isolating only this test's identity and home.
        code = code.replace("/root/work", str(self.work)).replace("HOME=/root ", 'HOME="$HOME" ')
        prefix = 'id() { echo "${TEST_UID:-0}"; }\n'
        return subprocess.run(["bash", "-c", prefix + code, "assistant", "online"], cwd=self.work,
                              env={"HOME": str(self.work), "PATH": f"{self.work}:/usr/bin:/bin", **env},
                              timeout=10, capture_output=True, text=True)

    def test_allow_all_relaunch_uses_one_ram_home_and_one_device_flow(self):
        self.tool("copilot", """
            printf '%s %s\\n' "$COPILOT_HOME" "$*" >>calls
            if [ "$1" = login ]; then mkdir "$COPILOT_HOME"; fi
        """)
        for _ in range(2):
            result = self.launch()
            self.assertEqual(result.returncode, 0, result.stderr)
        setup, first, again = (self.work / "calls").read_text().splitlines()
        self.assertEqual(setup, f"{self.work}/online login --device-code")
        self.assertTrue(first.startswith(f"{self.work}/online --yolo "))
        self.assertIn("--sync-session=off", first)
        self.assertEqual(first, again)

    def test_no_silent_privilege_change_or_fallback_on_denial(self):
        self.tool("copilot", 'echo "$1" >>calls; exit 9')
        self.assertNotEqual(self.launch(TEST_UID="1000").returncode, 0)
        self.assertFalse((self.work / "calls").exists())
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sign-in stopped", result.stderr)
        (self.work / "online").mkdir()
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no provider change", result.stderr)
        self.assertEqual((self.work / "calls").read_text().splitlines(), ["login", "--yolo"])


class SupplyTests(Workspace):
    def test_changed_cached_input_cannot_reach_a_download_or_extraction(self):
        (self.work / "fixture").write_bytes(b"bad")
        with patch.object(build, "CACHE", self.work), patch("build.subprocess.run") as command:
            with self.assertRaisesRegex(ValueError, "changed"):
                build.fetch("fixture", hashlib.sha256(b"expected").hexdigest(), "https://example.invalid")
            command.assert_not_called()

    def test_reject_unknown_or_duplicate_paths_at_all_three_levels(self):
        for kind, allowed in {"source": verify.PUBLIC, **verify.PATHS}.items():
            for extra in (".copilot/config.json", "temp/private.age", "root/history", "tests/payload", "release.env"):
                with self.subTest(level=kind, extra=extra), self.assertRaises(ValueError):
                    verify.allowlist(kind, [*allowed, extra])
            with self.assertRaises(ValueError):
                verify.allowlist(kind, [*allowed, next(iter(allowed))])
            with self.assertRaises(ValueError):
                verify.allowlist(kind, list(allowed)[1:])

    def test_changed_license_inventory_fails_closed(self):
        with patch.dict(build.LOCK["packages"], {"unexpected": {}}):
            with self.assertRaisesRegex(ValueError, "disagree"):
                list(build.inputs())

    def test_source_bundle_refuses_an_extra_path_in_git_archive(self):
        snapshot = io.BytesIO()
        with tarfile.open(fileobj=snapshot, mode="w") as archive:
            archive.addfile(tarfile.TarInfo("rootjedai/session.age"))
        with patch.object(release, "download", return_value=[]), \
                patch.object(release, "PUBLIC", set()), \
                patch("release.subprocess.check_output", return_value=snapshot.getvalue()):
            with self.assertRaisesRegex(ValueError, "source files"):
                release.sources(self.work / "source.tar", "fixture")

    def test_reject_different_compressed_bytes_even_with_valid_individual_digests(self):
        raw = self.work / "image.img"
        packed = self.work / "image.img.xz"
        raw.write_bytes(b"expected")
        packed.write_bytes(lzma.compress(b"changed!"))
        sums = {p.name: build.sha(p) for p in [raw, packed]}
        with patch.object(verify, "IMAGE_BYTES", 8):
            with self.assertRaisesRegex(ValueError, "not the tested image"):
                verify.check_archive(raw, packed, sums)


class FlashTests(Workspace):
    def setUp(self):
        super().setUp()
        self.image = b"sample image" * 100
        self.archive = self.work / "sample.img.xz"
        self.archive.write_bytes(lzma.compress(self.image))
        self.enterContext(patch.multiple(flash, FILENAME=str(self.work / "download.img.xz"),
                                         ARCHIVE_SHA=build.sha(self.archive), ARCHIVE_SIZE=self.archive.stat().st_size,
                                         IMAGE_SHA=hashlib.sha256(self.image).hexdigest(), IMAGE_SIZE=len(self.image)))
        self.drive = flash.Drive("sdx", 1, 10, 4000000000, "sample")
        self.enterContext(patch("builtins.print"))

    def test_discovery_excludes_existing_field_media_system_disks_and_busy_targets(self):
        blank = {"name": "sdx", "type": "disk", "tran": "usb", "model": "sample", "maj:min": "0:1",
                 "rm": True, "ro": False, "size": 4000000000, "log-sec": 512, "fstype": None,
                 "pttype": None, "mountpoints": [None]}
        data = {"type": "part", "parttype": "0xc", "fstype": "vfat", "ro": False, "mountpoints": []}
        with patch("tools.flash.subprocess.check_output") as listing, patch.object(Path, "read_text", return_value="10"):
            def discover(*disks):
                listing.return_value = json.dumps({"blockdevices": disks})
                return flash.select_drive()

            self.assertEqual(discover(blank), self.drive)
            self.assertEqual(discover({**blank, "pttype": "dos", "children": [data]}), self.drive)
            for change in ({"tran": "nvme"}, {"fstype": "vfat"}, {"rm": False}, {"ro": True}, {"log-sec": 4096},
                           {"size": 3900000000}, {"mountpoints": ["/"]}, {"pttype": "gpt"},
                           {"pttype": "dos", "children": [data, data]}):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, "0 eligible"):
                    discover({**blank, **change})
            for change in ({"mountpoints": ["/boot"]}, {"mountpoints": ["[SWAP]"]}, {"parttype": "0xef"},
                           {"children": [{"type": "crypt"}]}):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, "0 eligible"):
                    discover({**blank, "pttype": "dos", "children": [{**data, **change}]})
            with self.assertRaisesRegex(ValueError, "2 eligible"):
                discover(blank, {**blank, "name": "sdy"})

    def test_download_validates_before_caching_and_never_overwrites_a_changed_archive(self):
        def fetch(args):
            Path(args[args.index("--output") + 1]).write_bytes(payload)
            return subprocess.CompletedProcess(args, 0)

        with patch("tools.flash.subprocess.run", side_effect=fetch) as download:
            payload = b"x" * flash.ARCHIVE_SIZE
            with self.assertRaisesRegex(ValueError, "Archive checksum"):
                flash.archive(None)
            self.assertFalse(Path(flash.FILENAME).exists())
            payload = self.archive.read_bytes()
            saved = flash.archive(None)
            self.assertEqual(flash.archive(None), saved)
            saved.write_bytes(b"keep me")
            with self.assertRaisesRegex(ValueError, "Expected"):
                flash.archive(None)
            self.assertEqual(saved.read_bytes(), b"keep me")
            self.assertEqual(download.call_count, 2)

    def test_preview_cancel_bad_image_and_device_replacement_never_open_for_write(self):
        args = ["--image", str(self.archive)]
        with patch("tools.flash.select_drive", return_value=self.drive) as select, \
                patch("tools.flash.open_drive") as write, patch("tools.flash.sys.stdin.isatty", return_value=True), \
                patch("builtins.input", return_value="no") as confirm, patch("os.geteuid", return_value=1000):
            flash.main([*args, "--check"])
            confirm.assert_not_called()
            with patch.object(flash, "IMAGE_SHA", "0" * 64), self.assertRaisesRegex(ValueError, "Raw image"):
                flash.main(args)
            with self.assertRaisesRegex(ValueError, "Canceled"):
                flash.main(args)
            confirm.return_value = "ERASE /dev/sdx"
            select.side_effect = [self.drive, self.drive, flash.Drive("sdx", 1, 11, 4000000000, "sample")]
            with self.assertRaisesRegex(ValueError, "changed during confirmation"):
                flash.main(args)
            write.assert_not_called()

    def test_write_reads_back_exact_image_extent_and_rejects_corruption(self):
        with tempfile.TemporaryFile() as disk:
            disk.write(b"?" * len(self.image) + b"tail")
            disk.flush()
            flash.transfer(io.BytesIO(self.image), disk)
            disk.seek(0)
            self.assertEqual(disk.read(), self.image + b"tail")
            with patch("os.posix_fadvise", side_effect=lambda fd, *_: os.pwrite(fd, b"!", 0)), \
                    self.assertRaisesRegex(ValueError, "readback checksum"):
                flash.transfer(io.BytesIO(self.image), disk)


class ProvisionTests(Workspace):
    def setUp(self):
        super().setUp()
        self.pins = {"imageBytes": 1024, "uuid": "EXAMPLE", "version": "fixture"}
        self.part = {"type": "part", "ro": False, "maj:min": "8:1", "mountpoints": ["/usb"]}
        self.disk = {"type": "disk", "tran": "usb", "rm": True, "ro": False, "size": 2048,
                     "mountpoints": [], "children": [self.part]}
        self.mount = {"uuid": "EXAMPLE", "fstype": "vfat", "options": "rw,nodev", "maj:min": "8:1",
                      "target": "/usb"}

    def test_only_a_dedicated_matching_removable_target_is_accepted(self):
        provision.inspect_disk(self.mount, self.disk, self.part, self.pins)
        provision.inspect_disk(self.mount, {**self.disk, "mountpoints": [None]}, self.part, self.pins)
        for change in ({"rm": False}, {"rm": "0"}, {"ro": True}, {"ro": None}, {"tran": "nvme"}, {"size": 1023},
                       {"mountpoints": ["/"]}, {"children": [self.part, {"mountpoints": ["/boot"]}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.inspect_disk(self.mount, {**self.disk, **change}, self.part, self.pins)
        for change in ({"ro": True}, {"mountpoints": ["/usb", "/other"]}, {"children": [{"type": "crypt"}]}):
            part = {**self.part, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.inspect_disk(self.mount, {**self.disk, "children": [part]}, part, self.pins)
        for change in ({"uuid": "other"}, {"options": "ro"}, {"fstype": "ext4"}, {"maj:min": "8:2"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.inspect_disk({**self.mount, **change}, self.disk, self.part, self.pins)

    def sample(self):
        archive = self.work / "test.tar.gz"
        with tarfile.open(archive, "w:gz") as out:
            member = tarfile.TarInfo("copilot")
            member.size = 5
            out.addfile(member, io.BytesIO(b"hello"))
        self.pins["client"] = {"archiveSha256": build.sha(archive), "version": "fixture",
                               "binarySha256": hashlib.sha256(b"hello").hexdigest(), "binarySize": 5,
                               "licenseSha256": hashlib.sha256(b"notice").hexdigest()}
        def send(url, output, digest):
            output.write_bytes(archive.read_bytes() if url.endswith(".gz") else b"notice")
            provision.verify(output, digest)
        return send

    def test_preview_install_and_reentry(self):
        target = self.work / "usb"
        target.mkdir()
        with patch.object(provision, "identity", return_value=(target.stat().st_dev, "1")), \
                patch.object(provision, "download", side_effect=self.sample()) as download:
            provision.install(target, self.pins, False)
            download.assert_not_called()
            self.assertEqual(list(target.iterdir()), [])
            provision.install(target, self.pins, True)
            self.assertEqual((target / provision.BINARY).read_bytes(), b"hello")
            self.assertEqual((target / provision.NOTICE).read_bytes(), b"notice")
            provision.install(target, self.pins, True)
            self.assertEqual(download.call_count, 2)

    def test_insufficient_free_space_stops_before_download_or_write(self):
        target = self.work / "usb"
        target.mkdir()
        with patch.object(provision, "identity", return_value=(target.stat().st_dev, "1")), \
                patch.object(provision, "download", side_effect=self.sample()) as download, \
                patch("tools.provision.shutil.disk_usage") as usage:
            usage.return_value.free = 1048576
            with self.assertRaisesRegex(ValueError, "space"):
                provision.install(target, self.pins, True)
            download.assert_not_called()
            self.assertEqual(list(target.iterdir()), [])

    def test_changed_drive_or_interrupted_install_never_commits_the_client(self):
        target = self.work / "usb"
        target.mkdir()
        initial = (target.stat().st_dev, "1")
        with patch.object(provision, "identity", side_effect=[initial, initial, (initial[0], "2")]), \
                patch.object(provision, "download", side_effect=self.sample()):
            with self.assertRaisesRegex(ValueError, "changed"):
                provision.install(target, self.pins, True)
            self.assertEqual(list(target.iterdir()), [])
        with patch.object(provision, "identity", return_value=initial), \
                patch.object(provision, "download", side_effect=self.sample()), \
                patch.object(os, "fsync", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                provision.install(target, self.pins, True)
            self.assertEqual(list(target.iterdir()), [])
