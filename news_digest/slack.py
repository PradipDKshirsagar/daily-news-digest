import time

import requests


def post(webhook_url: str, text: str, attempts: int = 3, sleep=time.sleep) -> None:
    """Posts to a Slack webhook, retrying on rate limits, server errors and network errors.
    Link previews are off so a digest stays compact."""
    error = ""
    for attempt in range(1, attempts + 1):
        try:
            res = requests.post(
                webhook_url, json={"text": text, "unfurl_links": False, "unfurl_media": False}, timeout=10
            )
            if res.ok:
                return
            # Slack explains failures in the body (e.g. invalid_payload, no_service)
            error = f"HTTP {res.status_code}: {res.text[:300]}"
            if res.status_code != 429 and res.status_code < 500:
                raise RuntimeError(f"Slack webhook failed: {error}")
        except requests.RequestException as e:
            error = str(e)
        if attempt < attempts:
            sleep(2**attempt)
    raise RuntimeError(f"Slack webhook failed after {attempts} attempts: {error}")
