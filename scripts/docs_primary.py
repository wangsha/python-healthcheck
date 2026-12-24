"""Keep existing Pages URLs usable while pointing search engines to Docs7."""

from urllib.parse import urljoin


def on_page_context(context, *, page, **kwargs):
    page.canonical_url = urljoin(
        "https://wangsha-python-healthcheck.docs7.io/", page.url.rstrip("/")
    )
    return context
