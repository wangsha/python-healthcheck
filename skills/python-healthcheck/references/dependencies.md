# Bound the cost of a check

Use an existing pool with a short acquisition deadline and connection timeout.
For PostgreSQL set a statement timeout on the probe connection. Return the
connection to its pool on every path. A lightweight read tests connectivity
without a write. A successful read does not guarantee write capability.

```python
def postgres_check():
    with pool.connection(timeout=0.25) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() == (1,), "database ping"
```

This example assumes a synchronous psycopg pool with connect and statement
timeouts already configured. Avoid waiting for an entire production retry
cycle on every probe. Map driver errors to a short safe result in the app
when the default exception handling is unsuitable.

For a required Redis dependency, bound both connection and read time.
With a configured synchronous redis-py client use

```python
def redis_check():
    return bool(client.ping()), "cache ping"
```

If Redis only accelerates an otherwise functioning service, report its
failure on an internal diagnostic endpoint and keep it out of readiness.
When checking Redis itself, avoid caching the result in that Redis instance.
