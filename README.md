# RootJedAI Photon

A bootable Linux AI console for a **4 GB USB**. Start in a root shell, ask
a local model a question without internet, or add GitHub Copilot CLI for
an agent that can work on the machine you booted.

**Create a USB:** [Linux command](#linux-command) · [Windows, macOS or Linux](#desktop-writer) · [First boot](#first-boot)

> [!WARNING]
> **Writing the image erases the selected USB.** Use a spare drive and
> disconnect other removable disks. After boot, the shell, model and tools
> run as **root**. Copilot requests **Allow All** (`--yolo`) on every launch.
> Commands can permanently change attached disks. Use only on machines you
> administer. Rebooting clears RAM; it does **not** undo disk writes.

## Create a bootable USB

You need a **spare 4 GB or larger USB** and an **x86-64 UEFI** computer with
**4 GiB RAM** to boot it. The image includes offline chat. No account or
Copilot installation is needed.

**Image availability:** Check [Releases](https://github.com/daniel6omez/portable-rootjedai/releases)
for `rootjedai-photon-4gb-x86_64-uefi-v0.1.0.img.xz` (1.13 GB). Until
the hardware check is complete, the image is a private draft and public
downloads won't work. If you already have the verified image, use it
locally below. Otherwise you can [build from source](docs/build.md) and
use the desktop writer. GitHub's source ZIP is **not** a boot image.

### Linux command

Use a Linux desktop with Python 3.11+, `curl`, `lsblk`, UDisks2 and
`python3-dbus`. Leave about 3 GB free in your working folder. Connect
**one spare USB** and unmount its volumes without ejecting it.

Paste this block into a terminal **without sudo**. It checks the
[writer](tools/flash.py) before running it, uses the `.img.xz` in the
current folder or downloads it, and verifies both the archive and the
expanded image. No clone or manual partitioning is required.

```sh
(
  set -eu
  writer=$(mktemp)
  trap 'rm -f "$writer"' EXIT
  curl -qfsS -o "$writer" https://raw.githubusercontent.com/daniel6omez/portable-rootjedai/78431186eb9ca4fadf49039751e95f551e133507/tools/flash.py
  printf '%s  %s\n' f80253d23387d2aca11bec285deefa3ea35b347787828e73da823d636be0e16b "$writer" | sha256sum -c -
  /usr/bin/python3 -I "$writer"
)
```

Check the displayed **model, capacity and device path**. Only if they
identify your spare, type the exact `ERASE` phrase shown. Approve the
desktop authorization prompt if requested. Wait for **USB verified**
before ejecting. The writer reads the image back and checks its SHA-256.

Already saved [flash.py](https://github.com/daniel6omez/portable-rootjedai/blob/78431186eb9ca4fadf49039751e95f551e133507/tools/flash.py)?
Run `/usr/bin/python3 -I flash.py` in the download folder. Add `--check`
to preview without writing the USB, `--download-only` to get just the image,
or `--image /path/to/file.img.xz` to use an existing v0.1.0 release archive.

The command accepts blank media or one unmounted MBR FAT/exFAT data
partition. It refuses mounted, ambiguous, whole-drive filesystem and EFI
targets. Never reformat a drive just to get past a refusal.

### Desktop writer

1. Download the **`.img.xz`** and `SHA256SUMS` from the same release.
   [Verify the download](docs/release.md#verify-a-download).
2. Open [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
   Choose **Use Custom**, select the `.img.xz`, then select your spare USB.
   If the writer requires `.img`, decompress first. **Copying the file
   onto a USB does not make it bootable.**
3. Double-check the selected drive, skip OS customization, write the
   image and let verification finish. Eject safely.

### First boot

1. Connect the USB, open your computer's UEFI boot picker and select
   the USB. Leave it connected. The default entry starts a root shell in
   `/root/work` on Photon Base.
2. Run `photon chat` and ask a question with the network disconnected.
3. Type `/exit` to return to the shell and `poweroff` to shut down.

The image requires 512-byte logical sectors. Larger sticks work without expanding
the partition; unused capacity is left alone. No legacy BIOS, Secure Boot,
ARM, phone, GPU acceleration or universal Wi-Fi claim. A computer that
can *write* the image is not necessarily one that can *boot* it.

## Pick a path

| Command | Behavior |
| --- | --- |
| `photon chat` | Qwen2.5 Coder 1.5B Instruct Q4_K_M in `llama-cli`. Local text, no agent tools or account. |
| `photon online` | Optional Copilot with your GitHub account. Wired DHCP or supported WPA2 Personal Wi-Fi. Prompts go to the provider. |
| `photon offline` | Optional Copilot with the same local GGUF. Private loopback `llama-server`, no external network or cloud fallback. |
| `photon auto` | With the client installed, try GitHub over wired Ethernet first; otherwise use the offline agent. |

**Base does not contain Copilot.** For one-time setup, on Linux mount the
flashed partition as your normal user. Verify `add-copilot.py` from the
matching release and read [the client terms](https://github.com/github/copilot-cli/blob/v1.0.128/LICENSE.md).
With Python 3.11+, curl and util-linux installed:

```sh
python3 add-copilot.py /path/to/PHOTON             # preview only
python3 add-copilot.py /path/to/PHOTON --install   # verified upstream download
```

The helper does not repartition the stick or sign you in. Eject and boot
again. Photon checks the client and its license before putting it on the
shell's search path, then rechecks them at launch. With the verified
client installed, automatic boot selects `photon auto`.
Choose **Offline only** before the countdown ends to avoid network access,
or **Recovery** to start the shell without a client. If a required check
fails, return to the console; do not run a changed binary.

Copilot still requires authorization for hosted use and respects account
policy and folder trust. If prompted, saving a login here means storing
it in the booted system's RAM. `/exit` keeps it until shutdown; `/logout`
signs out. Use `/login` if needed. Photon does not enable cloud session
sync, a remote shell, disk persistence or automatic internal mounts.

Small CPU models can take a long time to process an agent prompt and can
make bad tool choices. Use `photon chat` when you only need text. The
release checks distinguish a model answer, an operator-invoked CLI shell
action and autonomous tool selection. The last is not guaranteed.

## Compatibility and development

| Environment | Scope |
| --- | --- |
| QEMU / OVMF, 2 vCPUs, 4 GiB, virtual USB | Automated target for boot, UID, isolated inference, fallback and shutdown. |
| Physical PC or Intel Mac | Claim support only where the specific release notes document a cold boot and recovery. |

The [build guide](docs/build.md) covers `make check`, `make image` and
`make test-boot`. See [Contributing](CONTRIBUTING.md) to get involved.
[Beamline and Extraction](docs/release.md) are the CI
and draft-release workflows. Neither a passing PR nor a successful build
publishes a release.

## License

New original work: [0BSD](LICENSE). Files marked `SPDX-License-Identifier:
MIT` retain the [MIT license](LICENSES/MIT.txt). The Linux packages, model
and optional Copilot client have their **own terms**. See the
[distribution record](docs/distribution.md) and [security policy](SECURITY.md).
RootJedAI is independent, not endorsed by GitHub, Debian or the model authors.
