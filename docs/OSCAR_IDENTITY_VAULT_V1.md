# Phonecian Oscar — persistent identity vault v1

## Why this exists

Signed resource grants and peer identities are useful only if Oscar retains the same Ed25519 identity across process restarts. Generating a new identity after every restart would strand existing grants and peer relationships.

## Storage model

`oscar/identity_vault.py` stores the 32-byte Ed25519 private key only as AES-256-GCM ciphertext. The encryption key is derived from a passphrase using PBKDF2-HMAC-SHA256 with a per-vault random salt and 600,000 iterations. The encrypted vault includes a format version, random nonce, and authenticated data.

The file is created atomically with mode 0600. The reader rejects symlinks, non-regular files, permissive file modes, malformed lengths, unsupported formats, and authentication failures. A wrong passphrase or damaged vault never causes silent identity regeneration.

## Secret-provider boundary

The passphrase is supplied through a callback. The callback is the integration seam for Android Keystore, a platform keychain, or another operator-controlled secret manager. The vault does not itself implement Android Keystore access, and no passphrase is stored in this repository.

For a production Android deployment, the callback must retrieve or unwrap the vault passphrase using an Android Keystore-backed key and must not fall back to a hard-coded value, environment variable committed to a project, or plaintext config file.

## Operator-issued grants

Resource grants can now be signed by an operator identity while naming Oscar's peer ID as the subject. Oscar verifies the issuer against its trusted-issuer set and verifies that the grant is addressed to its own identity. The operator does not need to disclose their private signing key to Oscar.

## Status and limits

This is a storage primitive and provider interface, not a completed Android Keystore integration or device installation. The file is encrypted at rest, but its passphrase provider must be integrated with a real OS secret store before treating the deployment as production-ready. Keep encrypted identity backups offline and protected. Never publish the vault or private key.
