# Q14: worker fencing and queue isolation

These concurrency checks use real PostgreSQL and disposable authenticated HTTP quote fixtures. The admission core and private test-queue assignment commit together, so shared worker daemons cannot steal a test attempt. They force lease expiry and replacement, reject stale token/output/publication/settlement/cancellation, preserve the next attempt's staging files, check queue-specific claims, and observe a real 10-second heartbeat during a controlled slow upstream.

The same explicit PostgreSQL/API environment as Q10 is required. This verifies one-host multi-worker safety; it is not a multi-region or production-fleet qualification.
