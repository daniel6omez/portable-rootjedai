# Release procedure

## Verify a download

Download the image and `SHA256SUMS` from the same release. Compare the
exact filename and digest. On Linux, in a new directory containing only
those two downloads:

```sh
sha256sum --check --ignore-missing SHA256SUMS
gh attestation verify ./*.img.xz --repo daniel6omez/portable-rootjedai
```

Require an `OK` for the intended image and verify provenance independently
of the download. On macOS use `shasum -a 256` or on Windows `Get-FileHash`
to compare the SHA-256. `qualification.json` also records the raw `.img`
hash. Verify any optional helper before running it.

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
   use `make image` then `make release` on a clean commit with KVM. Use
   a fresh output directory for each candidate. The optional-client test
   downloads the upstream client for private execution only.
4. Tag the tested `main` commit with the exact `vX.Y.Z` after review.
   Extraction builds the candidate (Isotope) once. Retain hashes, test
   observations, the SBOM and sources. Only a protected tag may enter
   the isolated draft job. That job receives a specific artifact from the
   same run, verifies it without executing it, attests and stages a draft.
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

For rollback, verify and flash the previous trusted release (Ground State).
On the first release, restore your own pre-flash backup. Reflashing cannot
undo changes made to other disks. Do not reuse a published tag.
