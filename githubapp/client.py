"""Sends requests to GitHub's REST API."""

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://api.github.com"
TIMEOUT_SECONDS = 10


class GitHubError(Exception):
    """A request to GitHub failed."""


def request(
    method: str, url: str, *, token: str, params: dict[str, str | int] | None = None
) -> httpx.Response:
    """Send one request and return its successful response.

    `url` is a path such as "/app" or a full URL. `params` replaces any query string
    already in `url`. A failed request is logged and raises `GitHubError`, without retrying.
    """
    try:
        with httpx.Client(
            base_url=API_URL,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=method == "GET",  # a renamed repository redirects
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "flaky-tracker",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        ) as client:
            response = client.request(method, url, params=params)
    except httpx.RequestError as error:
        logger.warning("GitHub request failed: %s %s: %s", method, url, type(error).__name__)
        raise GitHubError(f"{method} {url}: {type(error).__name__}") from error

    if not response.is_success:
        logger.warning("GitHub request failed: %s %s: HTTP %s", method, url, response.status_code)
        raise GitHubError(f"{method} {url}: HTTP {response.status_code}")
    return response


def get_all_pages(path: str, *, token: str, key: str | None = None) -> list[dict[str, Any]]:
    """Return the items from every page of a GitHub list.

    Ask for 100 items per page (`per_page`), then follow each response's "next" link
    until there isn't one.

    Some lists are plain JSON arrays: [...]. Others are inside an object, for example
    {"total_count": 2, "artifacts": [...]}. For those, `key` is the name of the list
    ("artifacts").
    """

    items = []
    url: str | None = path
    params: dict[str, str | int] | None = {"per_page": 100}
    while url:
        response = request("GET", url, token=token, params=params)

        data = response.json()
        if key:
            items.extend(data[key])
        else:
            items.extend(data)

        # find the next page if it exists
        url = response.links.get("next", {}).get("url")
        params = None

    return items
