#!/usr/bin/env python3
# SPDX-License-Identifier: 0BSD
"""Use the same BusyBox-aware ShellCheck and workflow parser locally and in CI."""

import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build import ROOT, fetch

TOOLS = {
    "shellcheck": ("koalaman/shellcheck/releases/download/v0.11.0/shellcheck-v0.11.0.linux.x86_64.tar.xz",
                   "8c3be12b05d5c177a04c29e3c78ce89ac86f1595681cab149b65b97c4e227198",
                   "shellcheck-v0.11.0/shellcheck"),
    "actionlint": ("rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz",
                   "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
                   "actionlint"),
}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for name, (path, digest, member) in TOOLS.items():
            archive = fetch(Path(path).name, digest, "https://github.com/" + path)
            exe = Path(tmp) / name
            with tarfile.open(archive) as bundle, bundle.extractfile(member) as stream:
                exe.write_bytes(stream.read())
            exe.chmod(0o700)
        os.environ["PATH"] = tmp + os.pathsep + os.environ["PATH"]
        subprocess.run(["shellcheck", *sys.argv[1:]], check=True, cwd=ROOT)
        subprocess.run(["actionlint", ".github/workflows/ci.yml", ".github/workflows/release.yml"],
                       check=True, cwd=ROOT)
