"""Proves to GitHub who we are: first as the App, then as one installation of it."""

import time

import jwt
from django.conf import settings

from githubapp.client import request


def create_app_jwt() -> str:
    """Return a signed token that proves we are the App.

    Claims:
        iat  issued at: 60 seconds ago, in case our clock runs ahead of GitHub's
        exp  expires at: no more than 10 minutes from now
        iss  issuer: settings.GITHUB_APP_CLIENT_ID

    Both times are whole seconds since 1970. Sign with RS256, using the private key
    in the file at settings.GITHUB_APP_PRIVATE_KEY_PATH.
    """
    pem = settings.GITHUB_APP_PRIVATE_KEY_PATH
    client_id = settings.GITHUB_APP_CLIENT_ID

    with open(pem, "rb") as pem_file:
        signing_key = pem_file.read()

    payload = {
        # issued at time
        "iat": int(time.time()) - 60,
        # JWT expiration time (10 minutes max)
        "exp": int(time.time()) + 550,
        # Github app's client id
        "iss": client_id,
    }

    encoding_jwt = jwt.encode(payload, signing_key, algorithm="RS256")

    return encoding_jwt


def get_installation_token(installation_id: int) -> str:
    """Return a token that can access one installation's repositories.

    Ask GitHub for a new one each time, using the App's own token:

        POST /app/installations/{installation_id}/access_tokens
        -> {"token": "ghs_...", "expires_at": "2026-12-28T22:00:00Z", ...}

    It works for about an hour. Errors from `client.request` are left for the caller.
    """
    app_token = create_app_jwt()

    # submit a post request to github to create an access token for
    # account with installation_id in exchange for our app token
    response = request(
        "POST",
        f"/app/installations/{installation_id}/access_tokens",
        token=app_token,
    )
    data = response.json()

    # return access token (for all repos under that installation id)
    token: str = data["token"]
    return token
