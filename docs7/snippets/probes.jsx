export const ProbeSimulator = ({
  title = "Dependency availability",
  database = "Orders database",
  cache = "Redis cache",
  ok = "ok",
  failed = "failed",
  success = "success",
  failure = "failure",
  healthy = "Ready for traffic. Both dependencies are available.",
  degraded = "Keep routing orders. Reads may be slower until Redis recovers.",
  offline = "Stop routing new orders. Keep the process alive while the database recovers.",
}) => (
  <section className="probe-simulator">
    <fieldset>
      <legend>{title}</legend>
      <label><input type="checkbox" className="database" defaultChecked /> {database}</label>
      <label><input type="checkbox" className="cache" defaultChecked /> {cache}</label>
    </fieldset>
    <div aria-live="polite" aria-atomic="true">
      <dl>
        <div><dt>/livez</dt><dd>200 {ok}</dd></div>
        <div className="readiness"><dt>/readyz</dt><dd>200 {ok}</dd><dd className="failure">503 {failed}</dd></div>
        <div className="health"><dt>/healthcheck</dt><dd>200 {success}</dd><dd className="failure">500 {failure}</dd></div>
      </dl>
      <div className="healthy">{healthy}</div>
      <div className="degraded">{degraded}</div>
      <div className="offline">{offline}</div>
    </div>
  </section>
);
