# Build Photon

Use a clean x86-64 Linux build host with Python 3.11+, GNU Make, 12 GB
free working space and enough memory for a 4 GiB guest. On Ubuntu 24.04:

```sh
sudo apt-get install make python3 python3-pil curl ca-certificates busybox-static \
  cpio fdisk grub-common kmod mtools xz-utils zstd ovmf \
  qemu-system-x86 seabios console-setup-linux
make check
make image
make verify
make test-boot
```

Use a regular account for **all four Make commands**. KVM accelerates the
VM on supported systems; the smoke test can use QEMU software emulation.
If your shell selects a different Python from the one with Pillow installed,
add `PYTHON="/usr/bin/python3 -B"` to `make`. The first check downloads
checksum-pinned ShellCheck and actionlint. Inputs are cached under `cache/`; set
`PHOTON_CACHE` to a dedicated, trusted directory to reuse verified packages.
Never point the cache or output at your home directory or a USB mount.

`console.py` builds a new **regular file**, not a block device. It uses
`dpkg-deb` without running package installation scripts, selects the guest
files and driver dependencies, then uses `sfdisk` and mtools to make one
aligned FAT32 UEFI partition in an MBR disk image. GRUB uses the removable
loader path `EFI/BOOT/BOOTX64.EFI` and its compiled-in `EFI/debian` prefix.
`dist/` contains the raw image, XZ archive, hashes and an inventory.
`make verify` checks compressed-to-raw identity, reads back the FAT volume,
unpacks the initramfs and checks both layers against the reviewed paths.
The publication unit is the tested digest, not a fresh rebuild.

## Tests

```sh
python3 -B -m unittest discover -s tests
python3 -B tests/uefi.py dist/*.img --case chat
python3 -B tests/uefi.py dist/*.img --case recovery
python3 -B tests/uefi.py dist/*.img --case low-memory
python3 -B tests/uefi.py dist/*.img --case corrupt
python3 -B tests/uefi.py dist/*.img --case bad-client
python3 -B tests/uefi.py dist/*.img --case copilot
```

Only the last test retrieves the official CLI. It adds it to a disposable
copy, boots with no network, checks the client, `!` shell and active server
independently, verifies isolation, cleanup and relaunch, then discards the
copy. No hosted account is used. `bad-client` checks that a changed binary
cannot appear on the shell's executable path. The other
tests exercise the actual image or failure fixtures. Guest writes are
discarded. Do not pass through disks, credentials, host folders or sockets.
`profiles/paths.json` is a review boundary: investigate every path change,
including new firmware or modules, rather than accepting a new list blindly.

## Names in the project

RootJedAI is the product, a field operator delivered as a portable
environment (Soliton). Photon is the 4 GB edition; x86-64 UEFI is its
boot target. The names describe different decisions.

| Responsibility | Project vocabulary | Implementation |
| --- | --- | --- |
| Boot core | Nucleus | GRUB, Linux, BusyBox, `console/init` |
| CPU and RAM budget | Orbital | `console/assistant` |
| GitHub-first provider routing | Waveguide | `console/photon`, `console/network` |
| Root privileges and Copilot tool approvals | Spin | Root-only runtime, `--yolo` |
| Root inference server | Resonator | Authenticated loopback `llama-server` |
| Direct text chat | Quantum Dot | Root `llama-cli`, no agent tools |
| External test lab | Collider | Host tests and `tests/uefi.py`, not shipped |

These are responsibilities, not extra services. No factory checkout,
personal USB, original disk identifier or private test image is required.
