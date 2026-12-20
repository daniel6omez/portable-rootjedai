# Security policy

**This is a root environment, not a sandbox.** Anyone with the booted
console has administrative access to the computer. An incorrect command,
untrusted model input or compromised inference process can change attached
storage permanently. Use only on machines you administer. Disconnect other
disks when possible. A RAM home is not protection against root access.

Photon does not start a remote shell. Offline inference binds to loopback
in an isolated network namespace. GitHub mode requires your own account;
hosted prompts go to the provider. Sign out or shut down before handing
over the machine. Never trust an image just because it boots: compare the
release checksums and provenance before writing it. Secure Boot support
is not claimed.

## Reporting

Use [Report a vulnerability](https://github.com/daniel6omez/portable-rootjedai/security/advisories/new)
for confidential reports. Include the affected tag or commit, image digest,
hardware class, expected behavior, impact and a minimal **synthetic**
reproduction. Do not post private details to public issues or include keys,
login codes, account data, chats, disk identifiers or personal images.

The current development branch and latest published Photon version are
in scope. There is no LTS commitment. The maintainer coordinates fixes
with reporters and affected upstream projects, publishes an advisory when
appropriate, and issues new verified assets rather than replacing old ones.
Report upstream-only issues privately to the relevant vendor.
