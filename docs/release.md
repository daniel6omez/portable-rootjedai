# Release procedure

## Verify a download

Download the image and `SHA256SUMS` from the same release. Compare the
exact filename and digest. On Linux, in a new directory containing only
those two downloads:

```sh
sha256sum --check --ignore-missing SHA256SUMS
gh attestation verify ./*.img.xz --repo daniel6omez/portable-rootjedai \
  --signer-workflow daniel6omez/portable-rootjedai/.github/workflows/release.yml \
  --source-ref refs/tags/v0.1.0 --deny-self-hosted-runners
```

Substitute the exact release tag. Require an `OK` for the intended image
and verify provenance independently of the download. On macOS use
`shasum -a 256` or on Windows `Get-FileHash`
to compare the SHA-256. `qualification.json` also records the raw `.img`
hash. Verify any optional helper before running it.

## Private draft handoff

Actions artifacts in a public repository are readable by other users. The
build job encrypts each approved file with [age](https://age-encryption.org/)
before uploading. Only the separate draft job can open them. No private
key is needed to build Photon, run a rehearsal, or use a published image.

Before the first tag, restrict the `release` environment to `v*` **tags**
and limit creation of those tags to maintainers. From a trusted checkout
with `age` and the GitHub CLI, create a dedicated key pair once:

```sh
keydir=$(mktemp -d)
age-keygen -o "$keydir/identity"
gh secret set PHOTON_DRAFT_IDENTITY --env release < "$keydir/identity"
gh variable set PHOTON_DRAFT_RECIPIENT --body "$(age-keygen -y "$keydir/identity")"
rm "$keydir/identity"
rmdir "$keydir"
```

Use only the public recipient as a repository variable. Never commit the
identity or put it in a repository-wide secret. Do not rotate the pair
during a release. A missing or mismatched key must stop the handoff.

## Maintainer checklist

1. **Beamline** (`ci.yml`) is the read-only PR and `main` workflow. It
   checks the public tree, shell, boot menu, workflows, single-disk image
   and both payload layers, then boots through OVMF without a NIC. Use
   `Photon / required` as a required check after the initial successful
   run. A PR build (Pulse) is never a publication input.
2. Update the version in `profiles/photon.json`, changelog and reviewed
   inputs. Check the [distribution inventory](distribution.md), including
   exact sources, notices, changed upstream terms and any required
   installation instructions. Require a clean checkout. Check the
   restricted tag rule for `v*`, release environment and immutable releases.
3. **Extraction** (`release.yml`) on manual dispatch rehearses the
   qualification without uploading assets or creating a release. Locally,
   use `make image` then `make release` on a clean commit. Every release
   guest requires read/write access to `/dev/kvm` as a non-root user. Use
   a fresh output directory for each candidate. The optional-client test
   downloads the upstream client for private execution only.
4. Tag the tested `main` commit with the exact `vX.Y.Z` after review.
   Extraction builds the candidate (Isotope) once. Retain hashes, test
   observations, the SBOM and sources. Only a protected tag may enter
   the isolated draft job. That job receives a specific encrypted artifact
   from the same run, verifies the files without executing them, attests
   and stages a draft.
   A skipped job or missing check is not approval to publish.
5. **On dedicated hardware**, download and verify the draft. Check writer
   compatibility, clean readback, keyboard, screen, unattended root shell,
   offline reply, network absence, recovery and shutdown. Use a spare
   drive; never repurpose personal media. Test the one-time helper and
   GitHub device login on an isolated system. Confirm root and Allow All,
   `/exit` then relaunch, sign-out and offline client behavior. Document
   actual tool behavior separately from text generation. Do not disclose
   private prompts, accounts, login codes, serial numbers or raw logs.
6. Record tested hardware, limitations, commit, exact image digest,
   reviewer and decision in the draft notes. Replace the draft reminder
   with these results. Only a maintainer may approve and publish the
   verified assets. Withdraw a failed candidate; never silently swap
   binaries. A synthetic run is not evidence of a physical boot.

The standalone Linux writer is version-specific and distributed from
source, not as an extra unsigned asset on the image release. For each new
candidate, verify the attestation of the downloaded `qualification.json`
and the image. Update `tools/flash.py` from that report's `version`,
`archiveBytes`, `xzSha256`, `imageBytes` and `imageSha256`. Never use a
local rebuild's hashes. Commit the writer first, then pin its full Git
revision and `sha256sum tools/flash.py` in the README. Test the exact
command on a spare before announcing the release. Keep the availability
notice accurate when publishing.

For rollback, verify and flash the previous trusted release (Ground State).
On the first release, restore your own pre-flash backup. Reflashing cannot
undo changes made to other disks. Do not reuse a published tag.
