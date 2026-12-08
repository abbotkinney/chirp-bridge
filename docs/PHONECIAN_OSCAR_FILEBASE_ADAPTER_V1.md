# Phonecian Oscar — Filebase IPFS Pinning Adapter v1

## API surface

Filebase documents an implementation of the IPFS Pinning Service API:
- Create pin: POST https://api.filebase.io/v1/ipfs/pins with JSON containing an existing CID.
- Remove pin: DELETE https://api.filebase.io/v1/ipfs/pins/{requestid}.
- Authentication: Bearer token generated for a selected bucket.
- A successful create request is asynchronous and returns a request ID and status.

This adapter pins an existing CID. It does not upload file bytes, create a bucket,
create an account, or retrieve a token. It uses the documented request ID for
unpinning; a CID is not substituted for that ID.

References:
- https://filebase.com/docs/ipfs/pinning-service-api
- https://filebase.com/docs/ipfs/overview
- https://docs.ipfs.tech/how-to/work-with-pinning-services/

## Authorization and cost

Create a signed ResourceGrant for the exact endpoint
https://api.filebase.io/v1/ipfs/pins, provider filebase, and only the pin/unpin
operations and data classes approved by the operator. The adapter reserves one
request from the grant before resolving credentials or making a request.

The adapter does not assume a free tier. Keep the grant price class as unknown
until an operator independently verifies account terms, bucket limits, and
pricing. The ResourceManager v1 therefore excludes this provider by default
under the current $0-only policy. A later operator-approved grant can classify
it as free or operator_owned only after verifying those terms.

## Security boundaries

- Fixed HTTPS endpoint; redirects are refused.
- TLS certificate verification remains enabled by the standard urllib client.
- Response bodies are bounded; credentials are callback-supplied and never stored.
- No automatic account signup, key creation, public publishing, or background job.
- Failed remote pinning never deletes the local source copy.
- Fake-opener tests do not contact Filebase and do not prove a live credential works.

## Status

Implementation is an optional adapter only. No Filebase account, token, bucket,
paid plan, or real API call is configured or used by this repository.
