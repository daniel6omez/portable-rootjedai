# Photon Base: distribution and source

This is an aggregation, not a relicensing of third-party work. New original
code and documentation are [0BSD](../LICENSE). The builder, guest scripts
and tests adapted from the original Portable LLM USB project carry MIT
headers and retain [its notice](../LICENSES/MIT.txt). Either allows
commercial use; keep the required MIT notices. No trademark rights or
service subscription are granted.

## Included

- The unmodified official [Qwen2.5 Coder 1.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/tree/f86cb2c1fa58255f8052cc32aeede1b7482d4361)
  is provided under Apache-2.0. The exact quantization, revision, size and
  digests are in `profiles/photon.json`. See `licenses/Qwen.txt` on the USB.
- Photon selects prebuilt files from Debian **main**, without a desktop
  image, proprietary firmware or installer. Debian 13 and its security
  updates supply the kernel, bootloader and userland. Matching historical
  Debian packages supply llama.cpp and GGML. These are not current-version
  promises, nor is this an official Debian image.
- `profiles/debian.lock.json` records binary and source versions, archive
  locations and SHA-256 pins. `profiles/distribution.json` describes the
  included parts and license families. The specific, sometimes mixed,
  terms are in `licenses/debian/<package>.txt`, `licenses/fonts.txt` and
  `licenses/common-licenses/`. Summary labels are not substitutes for the
  actual notices. The kernel config is `licenses/kernel.config`.

Each binary release must offer the matching `-sources.tar` alongside
the image, without a fee or account requirement. It contains the exact
project source and build scripts, plus Debian source descriptions, upstream
archives, packaging, patches and supplied signatures. Extract the tar,
use `dpkg-source -x` on the desired `.dsc`, install the declared build
dependencies and use Debian's `dpkg-buildpackage` procedure. Retain the
matching materials while distributing the binaries. Keep sources available
for superseded releases too. The libraries remain dynamically linked.
To replace a library or rebuild a component for your own image, use your
own reviewed builds and pins and rerun the image and boot tests. There is
no device lock or project signing key required to boot a local build.

## Not included

GitHub Copilot CLI is **not** in the Base image, source bundles or
distributed test artifacts. `add-copilot.py` obtains an unmodified
version from GitHub at the operator's request and installs its matching
[license](https://github.com/github/copilot-cli/blob/v1.0.128/LICENSE.md).
Use is subject to GitHub's terms and account policies. Do not redistribute
a provisioned USB as a Photon release. No other client, private profile,
conversation or device credentials are included.

## Updating the lock

For each suite (`trixie`, `trixie-security`, `sid`), place the original
`InRelease`, `main/binary-amd64/Packages.xz` and `main/source/Sources.xz`
from the chosen [Debian snapshot](https://snapshot.debian.org/) in a
temporary directory as `<suite>.release`, `<suite>-Packages.xz` and
`<suite>-Sources.xz`. Use the `debian-security` archive for the security
suite. Verify the desired snapshot dates, release signatures, expiry
for current security inputs and relevant advisories.

```sh
python3 tools/lock_debian.py /path/to/indexes --keyring /path/to/debian-archive-keyring.pgp \
  --stable 20261220T000000Z --inference 20260408T000000Z
```

The helper checks the signatures and index hashes, selects only the named
packages, and checks matching source versions. Review changes to the entire
lock, actual notices, license compatibility and file allowlist before
updating the distribution decision. A changed lock or unknown component
blocks packaging. Review model and optional client releases separately.
Do not add a binary with unknown redistribution rights to a public CI run.
