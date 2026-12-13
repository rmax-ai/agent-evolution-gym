# Capability instruction template

## Ownership

- Capability: `<capability-id>`
- Owns: `<authoritative behavior and state>`
- Public contracts: `<provided interfaces>`
- Consumers: `<declared consumers>`

## Local rules

- Keep writes inside owned state and route cross-capability changes through public contracts.
- Preserve listed invariants and observable error behavior.
- Add or update the named local tests for behavior changes.
- Do not duplicate authoritative policy in consumers.

## Verification

- Local tests: `<real command>`
- Consumer tests: `<real command>`
- Integration checks: `make verify-change`
