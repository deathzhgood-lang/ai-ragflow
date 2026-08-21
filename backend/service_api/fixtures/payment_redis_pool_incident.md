# Payment Redis Connection Pool Exhaustion Incident

## Metadata

- Service: `payment`
- Document type: `incident`
- Version: `1.0`

## Impact

During a synthetic peak-load test, payment requests showed elevated latency and intermittent timeout responses. No real customer data or production credentials are included in this exercise.

## Root cause

An exception path returned before the Redis client context was released. Under sustained concurrency, borrowed connections accumulated until the pool reached its configured limit. Retry traffic then increased wait time and amplified the incident.

## Resolution and validation

The exception path was changed to release the connection in a guaranteed cleanup block. Bounded retries with jitter were retained only for transient errors. Validation required pool in-use connections to return to baseline after load stopped, timeout rate to remain below the exercise threshold, and the same request ID to be traceable across gateway and payment logs.

## Prevention

The team added pool saturation alerts, a connection-leak regression test and a rollback checkpoint to the payment release runbook.

