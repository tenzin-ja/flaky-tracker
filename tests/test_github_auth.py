"""Checks the App's signed token and the installation tokens it's traded for.

No request leaves the machine: `respx` answers in GitHub's place.
"""

import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from pytest_django import Settings

from githubapp import auth
from githubapp.client import GitHubError

CLIENT_ID = "Iv23exampleclient"
TOKENS_URL = "https://api.github.com/app/installations/{}/access_tokens"


@pytest.fixture(scope="module")
def private_key() -> RSAPrivateKey:
    return generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def app_settings(settings: Settings, tmp_path: Path, private_key: RSAPrivateKey) -> None:
    key_path = tmp_path / "app.pem"
    key_path.write_bytes(
        private_key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption())
    )
    settings.GITHUB_APP_CLIENT_ID = CLIENT_ID
    settings.GITHUB_APP_PRIVATE_KEY_PATH = key_path


# --- create_app_jwt ---------------------------------------------------------


def decode(token: str, private_key: RSAPrivateKey) -> dict[str, Any]:
    """Check the signature the way GitHub does: with the public key."""
    return jwt.decode(token, private_key.public_key(), algorithms=["RS256"])


def test_app_jwt_is_signed_with_our_private_key(private_key: RSAPrivateKey) -> None:
    token = auth.create_app_jwt()

    decode(token, private_key)
    someone_else = generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(jwt.InvalidSignatureError):
        decode(token, someone_else)


def test_app_jwt_names_our_app_as_the_issuer(private_key: RSAPrivateKey) -> None:
    assert decode(auth.create_app_jwt(), private_key)["iss"] == CLIENT_ID


def test_app_jwt_is_issued_60_seconds_in_the_past(private_key: RSAPrivateKey) -> None:
    claims = decode(auth.create_app_jwt(), private_key)

    assert claims["iat"] == pytest.approx(time.time() - 60, abs=5)


def test_app_jwt_expires_within_10_minutes(private_key: RSAPrivateKey) -> None:
    claims = decode(auth.create_app_jwt(), private_key)

    seconds_left = claims["exp"] - time.time()
    assert 60 < seconds_left <= 600


# --- get_installation_token -------------------------------------------------


def token_response(token: str) -> httpx.Response:
    return httpx.Response(201, json={"token": token, "expires_at": "2026-12-28T22:00:00Z"})


@pytest.fixture
def app_jwt() -> Any:
    """Replace the App's token, so these tests don't depend on `create_app_jwt`."""
    with patch.object(auth, "create_app_jwt", return_value="app-jwt") as create:
        yield create


@respx.mock
def test_app_jwt_is_traded_for_an_installation_token(app_jwt: Any) -> None:
    route = respx.post(TOKENS_URL.format(1)).mock(return_value=token_response("t1"))

    assert auth.get_installation_token(1) == "t1"
    assert route.calls.last.request.headers["Authorization"] == "Bearer app-jwt"


@respx.mock
def test_each_installation_gets_its_own_token(app_jwt: Any) -> None:
    respx.post(TOKENS_URL.format(1)).mock(return_value=token_response("one"))
    respx.post(TOKENS_URL.format(2)).mock(return_value=token_response("two"))

    assert [auth.get_installation_token(1), auth.get_installation_token(2)] == ["one", "two"]


@respx.mock
def test_removed_installation_raises(app_jwt: Any) -> None:
    """GitHub answers 404 for an installation that was removed."""
    respx.post(TOKENS_URL.format(1)).mock(return_value=httpx.Response(404))

    with pytest.raises(GitHubError):
        auth.get_installation_token(1)
