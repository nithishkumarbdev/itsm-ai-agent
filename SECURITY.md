# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use GitHub's private reporting: on the repository's **Security** tab choose **Report a vulnerability**.
<!-- OWNER ACTION REQUIRED: enable "Private vulnerability reporting" in Settings -> Code security, or replace this
     paragraph with a contact address. No contact details were provided, so none are invented here. -->

Include what you found, how to reproduce it, and which version or commit. Do not include real credentials or real ticket data.

## Scope and honest status

This is a portfolio-grade project, not a supported product: there are no release branches and no guaranteed response time.
The dashboard and API require a password sign-in (and `/integrations/*` a separate key), but that code has **not yet been exercised end to end** and there is no multi-factor sign-in, so do not expose the stack to an untrusted network.
Reports about the sign-in are very welcome; known gaps (no MFA, no rate limiting beyond the account lock) are documented rather than vulnerabilities. See
[docs/security-and-privacy.md](docs/security-and-privacy.md) for what is and is not protected.

## If you find a committed secret

Rotate the credential first (removing it from the files does not revoke it), then remove it from the repository.
