# Payment Redis Connection Failure Runbook

## Metadata

- Service: `payment`
- Document type: `runbook`
- Version: `1.0`

## Triage order

1. Confirm the environment, payment release identifier and incident request ID.
2. Check Redis reachability and TLS/authentication errors without copying credentials into logs.
3. Compare pool in-use, idle, wait and timeout metrics with the last healthy period.
4. Inspect recent code paths for missing connection cleanup and unbounded retry loops.
5. Reduce synthetic load or roll back the last payment change when saturation continues.

## Recovery validation

Verify one read/write health transaction with a non-production key, confirm that borrowed connections return to the pool, and monitor timeout and saturation metrics for at least one observation window. Record the sanitized evidence and rollback decision.

