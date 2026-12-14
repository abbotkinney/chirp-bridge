# Phonecian Oscar: Genesis Android v0.1

A native Android birth screen. The first milestone is small and real: the user taps **Wake Oscar**, the device creates a fresh Ed25519 identity, signs a Genesis record, and persists the private key encrypted at rest.

## Build

Requirements: JDK 17, Android SDK Platform 35, Android Gradle Plugin 8.7.3, Gradle 8.9.

From this directory:

```sh
gradle --no-daemon assembleDebug
```

APK output: `app/build/outputs/apk/debug/app-debug.apk`.

## Implemented in v0.1

- Native Android app with a playful quest-style interface.
- No account, email, network permission, analytics, or remote service.
- Identity is created only after the user taps **Wake Oscar**.
- Generates a fresh Ed25519 keypair on-device.
- Encrypts the PKCS#8 private key using AES-GCM with a non-exportable Android Keystore key.
- Persists the public identity, signed Genesis record, timestamp, and encrypted private key in app-private preferences.
- On later launches, decrypts and verifies the identity rather than silently generating a replacement.
- Fails closed if identity material is incomplete or cannot be verified.
- Exports a portable `OSCAREX1` recovery package containing the seed and signed Genesis record, encrypted with AES-256-GCM and PBKDF2-HMAC-SHA256 (600,000 iterations).
- Uses Android's Storage Access Framework for user-selected file save/open; no broad storage permission is requested.
- Restores only into a completely empty identity store, verifies the Ed25519 keypair and original Genesis signature before persistence, then re-encrypts the seed under the destination device's Android Keystore key.
- Clears passphrase character arrays and temporary recovery byte buffers after use where practical.

## Genesis record

The signed canonical payload uses sorted compact JSON matching `oscar/prudence.py`. It contains schema version, event type, peer ID (SHA-256 of the raw 32-byte Ed25519 public key), standard-Base64 raw public key, creation timestamp, and null parent. The encrypted private material is the raw 32-byte Ed25519 seed, matching `LocalIdentity.private_bytes()`. The JSON record also stores the signature. This encoding is designed for direct interoperability with Oscar's Python `PeerIdentity` and `LocalIdentity` primitives.

This is a local cryptographic birth record, **not** a blockchain transaction or a claim of network membership.

## Not implemented yet

- Android app-to-Python Dock IPC or shared ledger integration.
- Trusted-computer pairing, email linking, gateway enrollment, sandbox provisioning, peer discovery, WebRTC, or Tailscale integration.
- Automatic background operation or remote access.
- Automatic background recovery or cloud backup. The recovery file and passphrase must be stored separately by the user.

The encrypted recovery/export and restore flow is implemented in this branch. The Android CI build validates compilation; real-device export/restore validation is still required before relying on it. Temporary seed, derived-key, and plaintext payload byte buffers are cleared after cryptographic use where practical. Never copy private keys or credentials into chat, logs, QR codes, or public pointers.

## Security notes

- The app requests no Android permissions and performs no network calls.
- Android Keystore AES key is non-exportable. Hardware-backed protection depends on device support and is not assumed.
- The Ed25519 private key exists in app memory during signing/verification; the persisted copy is encrypted.
- Clearing app data or uninstalling destroys the local vault unless a recovery mechanism is configured. Do not treat v0.1 as production identity custody.

## Required device acceptance test

Before treating this milestone as dependable, test on a physical Android device:

1. Wake Oscar and record the displayed peer ID.
2. Export a recovery file using a unique passphrase of at least 12 characters.
3. Confirm the saved file is non-empty and keep the passphrase separately.
4. On a clean app installation or second device, restore from that file.
5. Confirm the restored peer ID exactly matches the original.
6. Attempt a restore over an existing identity and confirm the app refuses.
7. Attempt a restore with a wrong passphrase and confirm no identity is created.

CI compilation is not a substitute for these device-level checks. PBKDF2 latency and the full export/restore flow must be observed on the target device before release.
