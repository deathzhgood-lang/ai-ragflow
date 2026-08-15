# Auth Service 401 Incident Runbook

## Metadata

- Service: `auth-service`
- Document type: `runbook`
- Version: `1.0`

## Symptom and triage

Clients receive HTTP 401 after a routine deployment. Confirm the affected environment, release version and first failure time. Compare token `iss` and `aud` claims with service configuration, verify that the signing-key identifier exists in JWKS, and check that gateway and service clocks differ by less than 30 seconds. Use a synthetic non-production account; never paste production tokens into tickets or chat.

## Resolution and rollback

If the audience changed unintentionally, restore the previous value and roll the service. If a signing key is missing, restore the last approved key set. Validate the health endpoint and one authenticated request. Roll back when the fix cannot be verified within 15 minutes, then record the release, sanitized configuration diff, validation request ID and owner.

