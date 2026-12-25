from healthcheck import HealthCheck
from healthcheck.dashboard import render_html


def test_recommendation_is_escaped_and_optional():
    outputs = iter([{"recommendation": "<b>Renew</b>"}, {"reason": "expired"}])

    def certificate():
        return False, next(outputs)

    health = HealthCheck(checkers=[certificate], application=dict, log_on_failure=False)
    page = render_html(health, health.run_fresh().values())
    assert "<b>Recommendation</b>&lt;b&gt;Renew&lt;/b&gt;" in page
    page = render_html(health, health.run_fresh().values())
    assert "<b>Recommendation</b>" not in page
