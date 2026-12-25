# Deployment decisions

Configure only the probes used by the workload. An omitted group creates no
route. An empty list checks whether the process can answer HTTP. Use a startup
check that reads actual initialization state if warm-up can take time.

```yaml
livenessProbe:
  httpGet: {path: /livez, port: 8000}
  periodSeconds: 10
readinessProbe:
  httpGet: {path: /readyz, port: 8000}
  timeoutSeconds: 2
  periodSeconds: 5
```

Match the container port and any route prefix. Pass `timeout` and `parallel=True`
to `KubernetesProbes` or `HealthCheck` when independent dependencies should run
concurrently within a latency budget. Use `critical=False` for non-critical
checks (such as TLS expiry warnings or optional caches) so degradation does not
fail `/readyz`, and `failure_threshold > 1` to dampen transient flaps. Test a
dependency outage with liveness at 200 and readiness at 503, then recover without
restarting.

Probes bypass caches. The dashboard defaults to a 27-second success TTL and
9-second failure TTL. Scope Redis prefixes by service, environment, check set
and access policy. Keep privileged fresh results private.

For Prometheus reuse one observer per registry. Use stable function names
without tenant IDs. Cached reads do not count as executions. For OpenTelemetry
pass an OpenTelemetry observer from healthcheck.telemetry and use the service's
existing SDK providers and exporter. Do not initialize exporters per request.
