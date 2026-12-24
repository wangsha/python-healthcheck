# Probe simulator

An orders service needs its database to accept traffic. Its optional cache
can fail without interrupting orders. Change a dependency to see the responses
a running instance would return. This simulation runs entirely in your browser.

<div class="probe-lab">
  <fieldset>
    <legend>Dependency availability</legend>
    <label><input type="checkbox" checked id="pg"> Orders database</label>
    <label><input type="checkbox" checked id="cache"> Redis cache</label>
  </fieldset>
  <div aria-live="polite">
    <dl>
      <div><dt>/livez</dt><dd>200 ok</dd></div>
      <div><dt>/readyz</dt><dd id="ready">200 ok</dd></div>
      <div><dt>/healthcheck</dt><dd id="report">200 success</dd></div>
    </dl>
    <p id="decision">Ready for traffic. Both dependencies are available.</p>
  </div>
</div>
<script>
(() => {
  const byId = id => document.getElementById(id);
  function show(id, passed, success, failure) {
    const field = byId(id);
    field.textContent = passed ? success : failure;
    field.classList.toggle("down", !passed);
  }
  function update() {
    const db = byId("pg").checked;
    const cache = byId("cache").checked;
    show("ready", db, "200 ok", "503 failed");
    show("report", db && cache, "200 success", "500 failure");
    byId("decision").textContent = !db
      ? "Stop routing new orders. Keep the process alive while the database recovers."
      : cache ? "Ready for traffic. Both dependencies are available."
      : "Keep routing orders. Reads may be slower until Redis recovers.";
  }
  document.querySelector(".probe-lab").addEventListener("change", update);
  update();
})();
</script>

The diagnostic endpoint checks both dependencies with caching disabled.
Readiness checks only the database. The liveness endpoint responds whenever
the process can serve HTTP. Kubernetes applies its own failure thresholds
before changing traffic or restarting the container.

## Explore the dashboard

[Open the live dashboard](https://wangsha.github.io/python-healthcheck/dashboard/). Switch between simulated outage and recovery snapshots, filter checks and expand the raw JSON. The site generates both snapshots at build time.

## Run the local dashboard

```sh
uvx python-healthcheck demo
```

Open [the local dashboard](http://127.0.0.1:8080/healthcheck) and use the
password printed in your terminal. This separate demo simulates a payment
timeout and intentionally returns HTTP 500. Compare with the
[healthy response](http://127.0.0.1:8080/healthy).

![Dashboard showing the failed payment check](images/dashboard-light.png)
