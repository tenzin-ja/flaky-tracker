"""Checks requests to GitHub: headers, failures and pagination.

No request leaves the machine: `respx` answers in GitHub's place.
"""

import logging
from typing import Any

import httpx
import pytest
import respx

from githubapp.client import GitHubError, get_all_pages, request

API = "https://api.github.com"
LIST_PATH = "/repos/example-dev/demo/items"

# --- request ----------------------------------------------------------------


@respx.mock
def test_request_sends_the_token_and_returns_the_response() -> None:
    route = respx.get(f"{API}/app").mock(return_value=httpx.Response(200, json={"id": 1}))

    assert request("GET", "/app", token="t1").json() == {"id": 1}
    assert route.calls.last.request.headers["Authorization"] == "Bearer t1"


@respx.mock
def test_renamed_repository_is_followed() -> None:
    respx.get(f"{API}/repos/example-dev/old").mock(
        return_value=httpx.Response(301, headers={"Location": f"{API}/repositories/1"})
    )
    respx.get(f"{API}/repositories/1").mock(return_value=httpx.Response(200, json={"id": 1}))

    assert request("GET", "/repos/example-dev/old", token="t1").json() == {"id": 1}


@respx.mock
@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_failed_request_is_logged_with_its_status(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    respx.get(f"{API}/app").mock(return_value=httpx.Response(status))

    with (
        caplog.at_level(logging.WARNING, logger="githubapp"),
        pytest.raises(GitHubError, match=str(status)),
    ):
        request("GET", "/app", token="secret-token")

    assert f"GET /app: HTTP {status}" in caplog.text
    assert "secret-token" not in caplog.text


@respx.mock
def test_network_problem_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    respx.get(f"{API}/app").mock(side_effect=httpx.ConnectTimeout)

    with caplog.at_level(logging.WARNING, logger="githubapp"), pytest.raises(GitHubError):
        request("GET", "/app", token="t1")

    assert "GET /app: ConnectTimeout" in caplog.text


# --- get_all_pages ----------------------------------------------------------


class FakeList:
    """Serves a list one page at a time, with GitHub's "next" and "last" links."""

    def __init__(self, pages: list[list[dict[str, Any]]], key: str | None = None) -> None:
        self.pages = pages
        self.key = key
        self.requests: list[httpx.Request] = []

    def __call__(self, http_request: httpx.Request) -> httpx.Response:
        self.requests.append(http_request)
        assert len(self.requests) <= len(self.pages), "asked for more pages than there are"

        number = int(http_request.url.params.get("page", "1"))
        items = self.pages[number - 1]
        links = [f'<{API}{LIST_PATH}?per_page=100&page={len(self.pages)}>; rel="last"']
        if number < len(self.pages):
            links.append(f'<{API}{LIST_PATH}?per_page=100&page={number + 1}>; rel="next"')
        return httpx.Response(
            200,
            headers={"Link": ", ".join(links)},
            json=items if self.key is None else {"total_count": 99, self.key: items},
        )


@respx.mock
def test_items_from_every_page_are_returned_in_order() -> None:
    github = FakeList([[{"id": 1}, {"id": 2}], [{"id": 3}], [{"id": 4}]])
    respx.get(url__startswith=API + LIST_PATH).mock(side_effect=github)

    items = get_all_pages(LIST_PATH, token="t1")

    assert [item["id"] for item in items] == [1, 2, 3, 4]


@respx.mock
def test_items_can_be_inside_an_object() -> None:
    github = FakeList([[{"id": 1}], [{"id": 2}]], key="artifacts")
    respx.get(url__startswith=API + LIST_PATH).mock(side_effect=github)

    items = get_all_pages(LIST_PATH, token="t1", key="artifacts")

    assert [item["id"] for item in items] == [1, 2]


@respx.mock
def test_every_page_is_requested_with_the_token_and_100_items() -> None:
    github = FakeList([[{"id": 1}], [{"id": 2}]])
    respx.get(url__startswith=API + LIST_PATH).mock(side_effect=github)

    get_all_pages(LIST_PATH, token="t1")

    assert [r.headers["Authorization"] for r in github.requests] == ["Bearer t1", "Bearer t1"]
    assert [r.url.params["per_page"] for r in github.requests] == ["100", "100"]


@respx.mock
def test_empty_list_without_a_link_header() -> None:
    respx.get(url__startswith=API + LIST_PATH).mock(return_value=httpx.Response(200, json=[]))

    assert get_all_pages(LIST_PATH, token="t1") == []


@respx.mock
def test_failure_on_a_later_page_raises() -> None:
    """Half a list would look like a complete one, so nothing is returned."""
    next_link = {"Link": f'<{API}{LIST_PATH}?per_page=100&page=2>; rel="next"'}
    respx.get(url__startswith=API + LIST_PATH).mock(
        side_effect=[
            httpx.Response(200, headers=next_link, json=[{"id": 1}]),
            httpx.Response(502),
        ]
    )

    with pytest.raises(GitHubError):
        get_all_pages(LIST_PATH, token="t1")
