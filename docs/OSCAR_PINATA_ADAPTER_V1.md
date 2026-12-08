# Phonecian Oscar — optional Pinata adapter

The Pinata adapter is an optional remote pinning backend. It does not create an account, generate keys, select a paid plan, or contact Pinata until an application explicitly invokes an operation with a valid resource grant and an operator-provided credential resolver.

## API surface

The adapter uses Pinata's legacy IPFS API:
- Upload: `POST https://api.pinata.cloud/pinning/pinFileToIPFS` with multipart form data and a Bearer token.
- Unpin: `DELETE https://api.pinata.cloud/pinning/unpin/{CID}`.

Pinata's current API documentation describes Bearer authentication and these upload/unpin endpoints. See the [Pinata API reference](https://github.com/PinataCloud/docs/blob/main/pinata-api-ipfs.yaml) and the [IPFS pinning quickstart](https://docs.ipfs.tech/quickstart/pin/).

## Authorization

Create a signed `ResourceGrant` for the exact endpoint `https://api.pinata.cloud`, provider `pinata`, and only the operations and data classes the operator approves. Configure byte and request budgets. The registry enforces cumulative reservations before the credential resolver is called.

The credential resolver is a callback to an operator-controlled secret store. The adapter never persists credentials. Do not place tokens in source files, resource cards, command-line arguments, public logs, or GitHub. The adapter accepts a Bearer token at call time; no credential is supplied by this repository.

## Privacy and cost

- Only upload content classified by the grant, defaulting to `public-content`.
- Encrypt private data before third-party pinning; public pinning is not private storage.
- The adapter does not assume any free tier. Price class remains `unknown` until an operator verifies current account terms and limits.
- Budget reservations are conservative and are not refunded automatically after a failed network call.
- Local copies should remain available until remote pin success is confirmed and independently verified.

## Status

The adapter and fake-opener tests are implemented in this change. They do not contact Pinata and do not prove a live account or API key works. Live integration requires an operator-created, least-privilege API key stored in a secure secret manager and a separate explicit authorization to use it.
