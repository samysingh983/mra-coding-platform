# Optional extra CA certificates

Only needed on networks with TLS inspection (e.g. Zscaler, Netskope), where `pip install` / `npm ci`
inside Docker fails with `CERTIFICATE_VERIFY_FAILED`.

Drop your organisation's root certificate here as a PEM file with a `.crt` extension. Both Docker
images add every `*.crt` in this folder to their trust store at build time. Files here are git-ignored.

On a normal network leave this folder empty — nothing changes.
