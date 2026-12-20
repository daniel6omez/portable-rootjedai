# RootJedAI Photon

A bootable Linux AI console for a **4 GB USB**. Start in a root shell, ask
a local model a question without internet, or add GitHub Copilot CLI for
an agent that can work on the machine you booted.

> [!WARNING]
> **Root means root.** Anyone who boots this USB can change or erase attached
> disks. The shell, inference processes and Copilot tools run as UID 0.
> Copilot requests **Allow All** (`--yolo`) on every launch. Use only on
> machines you administer. Disconnect other disks when possible. Rebooting
> clears RAM; it does **not** undo disk writes.

**Source preview** · [Releases](https://github.com/daniel6omez/portable-rootjedai/releases)
· [Build from source](docs/build.md) · [Contribute](CONTRIBUTING.md)

## Boot a release

When a verified release is available, use its **`.img.xz`**, not GitHub's
automatically generated source ZIP. If only the source is available, the
image is still being qualified.

1. Download the Photon Base image and `SHA256SUMS` from the same release.
   [Verify the download](docs/release.md#verify-a-download).
2. In [Raspberry Pi Imager](https://www.raspberrypi.com/software/), choose
   **Use Custom**, select the image and choose a spare USB. Skip OS
   customization. **Writing erases the selected drive.** Check its identity
   and capacity, write, verify and eject. If the writer needs `.img`, first
   decompress the archive. Do not copy the archive onto the USB as a file.
3. Boot the USB from your computer's UEFI boot picker. Leave it connected.
   On Base, the default is a root shell in `/root/work`. Run `photon chat`
   for an offline conversation. Type `/exit` to return, `poweroff` to finish.

The image targets **x86-64 UEFI**, 512-byte logical sectors, a removable
USB of at least 4 GB and **4 GiB RAM**. Larger sticks work without expanding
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
`make test-boot`. [Beamline and Extraction](docs/release.md) are the CI
and draft-release workflows. Neither a passing PR nor a successful build
publishes a release.

## License

New original work: [0BSD](LICENSE). Files marked `SPDX-License-Identifier:
MIT` retain the [MIT license](LICENSES/MIT.txt). The Linux packages, model
and optional Copilot client have their **own terms**. See the
[distribution record](docs/distribution.md) and [security policy](SECURITY.md).
RootJedAI is independent, not endorsed by GitHub, Debian or the model authors.
