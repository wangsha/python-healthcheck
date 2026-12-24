# Production-ready Python health checks

Start with one question per check. What should happen if it fails?
For an orders API, a database failure may prevent all writes while a slow
recommendation service only removes suggestions. Treating both as fatal
can take a functioning checkout offline.

## Choose the failure response

| Endpoint | Question | Example | On repeated failure |
| --- | --- | --- | --- |
| `/livez` | Can this process respond? | Serve an empty liveness group | Kubernetes can restart the container |
| `/readyz` | Can this instance accept traffic? | Reach the required orders database | Kubernetes removes it from ready endpoints |
| `/startupz` | Has initialization finished? | Local model loaded | The kubelet can restart a stalled container |
| `/healthcheck` | What is degraded? | Optional Redis cache or payment gateway | Inspect the report and alert the owner |

A shared database outage affects every replica. Restarting them adds connection
pressure during recovery. Keep that dependency out of liveness. If only some
routes use it, decide whether taking the entire instance out of service helps.

[Simulate an outage](demo.md) or copy the [probe configuration](operations.md#kubernetes-probes).

## Bound latency and load

Checks execute in registration order, including mixed async checks. With a
two-second readiness timeout, two 400 ms checks and a 200 ms pool wait leave
one second for scheduling and other overhead. A single retry can consume most
of that margin. Use client deadlines for acquisition, connection, statement
execution and reads. Avoid unbounded retries. A probe timeout alone cannot
cancel a blocked driver call.

- For PostgreSQL, borrow a pooled connection and run a small read such as
  `SELECT 1`. Return it even on error. This verifies a read path only.
- For Redis, use a bounded `PING`. Include it in readiness only when the
  service cannot serve without it.
- Use synchronous functions for blocking clients. FastAPI and
  `await runner.run_async()` move synchronous checks to worker threads.
  Calling a blocking client inside an async function still blocks the event loop.

At 30 replicas and a five-second interval, one readiness dependency sees
about six checks per second before retries or external monitoring. Budget
for that traffic even when the service has no users.

## Control freshness

Kubernetes probes always run fresh. A dashboard caches success for 27 seconds
and failure for 9 seconds by default. An operator can therefore see a different
result from the load balancer. Show the check timestamp when investigating.
Use `cache=False` for live results or tune both TTLs to the operator's needs.
Use a unique function name per check and separate shared cache prefixes for
each environment, service and access policy.

## Keep diagnostics private

Expose status-only probes internally. Restrict the full endpoint at the network
boundary. Set `details_password` from a secret manager for output redaction and
use TLS. Check names, timing and metadata remain visible. Never return a DSN,
access token, customer identifier or raw exception message. Avoid logging
sensitive failures. Keep privileged fresh snapshots out of caches and traces.

## Verify the contract

1. Start healthy. Expect 200 from each configured probe and inspect JSON and HTML.
2. Simulate a timeout in the required dependency. Verify readiness returns 503
   with just `failed`, liveness stays at 200, and the response meets the budget.
3. Restore the dependency. Verify readiness recovers on the next request without
   a restart. Test dashboard expiry separately.
4. Remove credentials and check both HTML and JSON for private output. Repeat
   after an authorized request to detect cache leaks.
5. Check a real execution increments telemetry. Keep labels stable and check
   cache hits separately. See [metrics and traces](operations.md#metrics-and-traces).

The [executable examples](examples.md) demonstrate the outage and recovery
sequence without requiring live infrastructure.
