# Contributing to RootJedAI

Start with one observable improvement to Photon. You do not need a Copilot
subscription, a spare USB, a root shell or access to a maintainer's machine.

1. Fork the repository, branch from `main` and describe the failure or
   behavior you want to change. Discuss new hardware targets, privileges,
   downloads and license changes in an issue first.
2. Follow the [build guide](docs/build.md). Run `make check`. Include a small
   test that would fail without the change. For boot or image changes also
   run `make image test-boot` on a disposable VM. Explain missing coverage.
3. Keep the PR focused. Document user-visible changes, including changes in
   disk or memory use and how to recover. Use synthetic inputs; never attach
   a personal disk image, chat transcript, login prompt or unredacted log.
4. Sign off your commits with `git commit -s`. This certifies the
   [Developer Certificate of Origin 1.1](https://developercertificate.org/).
   Use an address you are comfortable making public. Contribute under the
   license of the file being changed. New original files use 0BSD.

Use Python's standard library for the builder, BusyBox `ash` for guest
scripts and ordinary engineering names for user-facing errors. Keep test
tools off the image. Changing a release check to accommodate a regression
requires a separate rationale and a negative test.

Maintainers review behavior, tests, provenance and recovery before merging.
Changes touching boot, root policy, device selection, input locks, licenses
or workflows need explicit maintainer review. CI never approves a release.
Version changes follow [Semantic Versioning](https://semver.org/); use a
new version to fix a published asset. See [release procedure](docs/release.md).

For confidential reports, follow [SECURITY.md](SECURITY.md).
