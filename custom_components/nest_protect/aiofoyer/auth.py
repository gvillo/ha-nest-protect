"""Sign in as the Google Home app, and send requests to Foyer.

The Nest iOS client that #728 used can disappear with the Nest app in January
2027. This flow uses the Google Home / Chromecast iOS client instead: Google's
authadvice endpoint, a browser sign-in, then a refresh token that is renewed
with issuetoken. home.nest.com is not contacted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from aiohttp import ClientError, ClientTimeout

if TYPE_CHECKING:
    from aiohttp import ClientSession

_LOGGER = logging.getLogger(__name__)

ADVICE_URL = "https://oauthaccountmanager.googleapis.com/v1/authadvice"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUE_TOKEN_URL = "https://oauthaccountmanager.googleapis.com/v1/issuetoken"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"

# Google Home / Chromecast for iOS. Not the Nest app.
CLIENT_ID = "498579633514-hhlrn8mcjv1427j0s19dgfoe5cqaba4l.apps.googleusercontent.com"
MEDIATOR_CLIENT_ID = "936475272427.apps.googleusercontent.com"
REDIRECT_URI = (
    "com.google.sso.498579633514-hhlrn8mcjv1427j0s19dgfoe5cqaba4l:/authCallback"
)
PACKAGE_NAME = "com.google.Chromecast"
APP_VERSION = "3.11"
LIB_VER = "3.4"
USER_AGENT = "com.google.Chromecast/3.11 iSL/3.4 iPhone/26.2 hw/iPhone17_3 (gzip)"

# nest-account is a Google permission, not a nest.com session. homegraph is
# optional: Foyer accepted nest-account alone in #728.
SCOPES = (
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/nest-account",
)

_REDIRECT_PATTERN = re.compile(re.escape(REDIRECT_URI) + r"[^\s'\"<>]*")

_EXPIRY_MARGIN_SECONDS = 300
TIMEOUT = ClientTimeout(total=30)


class FoyerError(Exception):
    """Base class for every error raised by aiofoyer.

    Messages can include Google's own error text, but never a token or a response body.
    """


class FoyerAuthError(FoyerError):
    """The sign-in didn't work or has ended. The user has to sign in again."""


class FoyerRefusedError(FoyerError):
    """Google refused the request. Signing in the same way again won't help."""


class FoyerUnavailableError(FoyerError):
    """Google couldn't be reached, or is overloaded. Try again later."""


class FoyerResponseError(FoyerError):
    """Google sent a reply that aiofoyer doesn't understand."""


async def post(
    session: ClientSession,
    url: str,
    data: Any,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    """Send a POST request, and raise FoyerUnavailableError if it's worth a retry.

    Return the status and the JSON that Google sent, or None if it isn't JSON.
    """
    try:
        async with session.post(
            url, data=data, headers=headers, timeout=TIMEOUT, allow_redirects=False
        ) as response:
            status, body = response.status, await response.read()
    except (ClientError, TimeoutError) as error:
        raise FoyerUnavailableError(
            f"Couldn't reach Google ({type(error).__name__})"
        ) from error

    if (
        status == HTTPStatus.TOO_MANY_REQUESTS
        or status >= HTTPStatus.INTERNAL_SERVER_ERROR
    ):
        raise FoyerUnavailableError(f"Google is unavailable (HTTP {status})")
    try:
        return status, json.loads(body)
    except ValueError:
        return status, None


@dataclass(frozen=True, slots=True)
class Tokens:
    """The result of signing in."""

    refresh_token: str = field(repr=False)
    account_id: str = field(repr=False)
    """Google's ID for the account, which never changes."""
    email: str | None = field(repr=False)
    device_id: str = field(repr=False)
    """The device ID minted for this Google Home sign-in. Needed to renew."""


@dataclass(frozen=True, slots=True)
class AccessToken:
    """A token for calling Foyer, which lasts about an hour."""

    value: str = field(repr=False)
    use_until: float

    @property
    def is_usable(self) -> bool:
        """Return whether the token still has enough life left to use."""
        return time.time() < self.use_until


@dataclass(frozen=True, slots=True)
class Login:
    """A sign-in that has been started, and is waiting for the user."""

    url: str
    verifier: str = field(repr=False)
    device_id: str = field(repr=False)
    redirect_uri: str

    async def finish(self, session: ClientSession, pasted: str) -> Tokens:
        """Swap the address that Google redirected the browser to for tokens."""
        code = _callback_code(pasted)
        reply = await _exchange_code(session, code, self.verifier, self.redirect_uri)
        refresh_token = _text(reply, "refresh_token")
        access = await refresh_access_token(session, refresh_token, self.device_id)
        account_id, email = await _account(session, access.value)
        return Tokens(refresh_token, account_id, email, self.device_id)


async def start_login(session: ClientSession) -> Login:
    """Ask Google Home for a sign-in URL the user can open in Chrome."""
    from .iosguard import (
        DEVICE_MODEL,
        DEVICE_OS,
        ChallengeRetryError,
        answer_challenge,
        pack_challenge_request,
    )

    device_id = str(uuid.uuid4()).upper()
    bundle_id = str(uuid.uuid4()).upper()
    last_error: Exception | None = None
    attempts = 25
    for attempt in range(attempts):
        request_id = int.from_bytes(os.urandom(8), "little")
        status, content = await post(
            session,
            ADVICE_URL,
            json.dumps(
                {
                    "external_browser": True,
                    "report_user_id": True,
                    "system_version": DEVICE_OS,
                    "app_version": APP_VERSION,
                    "user_id": [],
                    "safari_authentication_session": False,
                    "request_trigger": "ADD_ACCOUNT",
                    "lib_ver": LIB_VER,
                    "package_name": PACKAGE_NAME,
                    "redirect_uri": REDIRECT_URI,
                    "device_name": "iPhone",
                    "client_id": CLIENT_ID,
                    "mediator_client_id": MEDIATOR_CLIENT_ID,
                    "device_id": device_id,
                    "hl": "en-US",
                    "device_model": DEVICE_MODEL,
                    "device_challenge_request": pack_challenge_request(request_id),
                }
            ),
            {
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        if not isinstance(content, dict):
            raise FoyerResponseError(
                f"Google's sign-in advice isn't a JSON object (HTTP {status})"
            )
        if status != HTTPStatus.OK:
            raise FoyerRefusedError(
                f"Google refused to start a Google Home sign-in (HTTP {status})"
            )
        challenge = content.get("iosguard_challenge")
        if not isinstance(challenge, dict):
            raise FoyerResponseError("Google's sign-in advice has no device check")
        try:
            igresponse = await answer_challenge(
                challenge, request_id, device_id, bundle_id
            )
        except ChallengeRetryError as error:
            last_error = error
            if attempt < attempts - 1:
                await asyncio.sleep(0.35)
                continue
            raise FoyerAuthError("Google's device check failed") from error
        verifier = content.get("code_verifier")
        uri = content.get("uri")
        if not isinstance(verifier, str) or not verifier:
            raise FoyerResponseError("Google's sign-in advice has no code verifier")
        if not isinstance(uri, str) or not uri:
            raise FoyerResponseError("Google's sign-in advice has no sign-in URL")
        return Login(
            f"{_browser_url(uri).split('#', 1)[0]}#igresponse={igresponse}",
            verifier,
            device_id,
            REDIRECT_URI,
        )
    raise FoyerAuthError("Google's device check failed") from last_error


async def refresh_access_token(
    session: ClientSession, refresh_token: str, device_id: str
) -> AccessToken:
    """Get a new access token for the Google Home client."""
    status, content = await post(
        session,
        ISSUE_TOKEN_URL,
        urlencode(
            {
                "app_id": PACKAGE_NAME,
                "client_id": CLIENT_ID,
                "device_id": device_id,
                "hl": "en-US",
                "lib_ver": LIB_VER,
                "passcode_present": "YES",
                "response_type": "token",
                "scope": " ".join(SCOPES),
            }
        ),
        {
            "Authorization": f"Bearer {refresh_token}",
            "x-oauth-client-id": CLIENT_ID,
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    if not isinstance(content, dict):
        raise FoyerResponseError(
            f"Google's token reply isn't a JSON object (HTTP {status})"
        )
    if status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN) or content.get(
        "error"
    ) in {"invalid_grant", "invalid_client", "unauthorized_client", "access_denied"}:
        raise FoyerAuthError(
            "Google rejected this sign-in. It has expired, been used or been revoked"
        )
    if status != HTTPStatus.OK:
        raise FoyerRefusedError(f"Google refused to issue a token (HTTP {status})")
    token = next(
        (
            content[key]
            for key in ("token", "accessToken", "access_token")
            if isinstance(content.get(key), str) and content[key]
        ),
        None,
    )
    if token is None:
        raise FoyerResponseError("Google's token reply has no access token")
    lifetime = content.get("expires_in", content.get("expiresIn", 3600))
    try:
        seconds = int(lifetime)
    except TypeError, ValueError:
        seconds = 3600
    _LOGGER.debug(
        "Google issued a new Google Home access token for %s seconds", seconds
    )
    return AccessToken(token, time.time() + max(seconds, 1) - _EXPIRY_MARGIN_SECONDS)


async def _exchange_code(
    session: ClientSession, code: str, verifier: str, redirect_uri: str
) -> dict[str, Any]:
    """Swap the authorization code for a refresh token."""
    status, content = await post(
        session,
        TOKEN_URL,
        {
            "client_id": MEDIATOR_CLIENT_ID,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": f"{redirect_uri}?login=code",
            "grant_type": "authorization_code",
            "scope": "https://www.google.com/accounts/OAuthLogin",
        },
        {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    )
    if not isinstance(content, dict):
        raise FoyerResponseError(
            f"Google's token reply isn't a JSON object (HTTP {status})"
        )
    if status != HTTPStatus.OK:
        error = content.get("error")
        if error == "invalid_grant":
            raise FoyerAuthError(
                "Google rejected this sign-in. It has expired, been used or been revoked"
            )
        raise FoyerRefusedError(
            f"Google refused to issue a token: {error} (HTTP {status})"
        )
    return content


async def _account(session: ClientSession, access_token: str) -> tuple[str, str | None]:
    """Return the Google account id and email for this access token."""
    try:
        async with session.get(
            USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=TIMEOUT,
            allow_redirects=False,
        ) as response:
            status, body = response.status, await response.read()
    except (ClientError, TimeoutError) as error:
        raise FoyerUnavailableError(
            f"Couldn't reach Google ({type(error).__name__})"
        ) from error
    if status != HTTPStatus.OK:
        raise FoyerAuthError("Google didn't say which account signed in")
    try:
        content = json.loads(body)
    except ValueError as error:
        raise FoyerResponseError("Google's account reply isn't JSON") from error
    account_id = content.get("id")
    if not isinstance(account_id, str) or not account_id:
        raise FoyerResponseError("Google's account reply has no id")
    email = content.get("email")
    return account_id, email if isinstance(email, str) else None


def _browser_url(uri: str) -> str:
    """Return the sign-in URL the user's browser should open.

    authadvice answers with /embedded/setup/v2/safarivc. That first hop sets
    __Host-GAPS. If Home Assistant follows the redirect, the cookie stays on
    the server and Google later rejects the browser sign-in as unsafe.
    """
    parsed = urlsplit(uri)
    if parsed.scheme != "https" or parsed.netloc != "accounts.google.com":
        raise FoyerResponseError(
            "Google's sign-in URL isn't an accounts.google.com address"
        )
    # Google leaves a raw '?' inside redirect_uri (.../authCallback?login=code).
    # OAuth query values have to be percent-encoded, including ':' and '?'.
    return _encode_signin_url(uri)


def _encode_signin_url(url: str) -> str:
    """Percent-encode the sign-in query so redirect_uri stays one parameter."""
    parsed = urlsplit(url)
    if not parsed.query:
        return url
    query = urlencode(parse_qsl(parsed.query, keep_blank_values=True))
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment)
    )


def _callback_address(pasted: str) -> str | None:
    """Return the Google Home callback hidden in whatever the user pasted."""
    text = pasted.strip()
    for candidate in (text, unquote(text)):
        match = _REDIRECT_PATTERN.search(candidate)
        if match is not None:
            return match.group()
        for part in urlsplit(candidate).query.split("&"):
            if not part.startswith("redirect_uri="):
                continue
            nested = unquote(part.removeprefix("redirect_uri="))
            match = _REDIRECT_PATTERN.search(nested)
            if match is not None:
                return match.group()
    return None


def _callback_code(pasted: str) -> str:
    """Return the authorization code from a pasted callback address."""
    address = _callback_address(pasted)
    if address is None:
        raise FoyerAuthError(
            "That isn't the address Google redirected to. "
            f"It starts with {REDIRECT_URI}"
        )
    parsed = urlsplit(address)
    query = parse_qs(parsed.query)
    if error := query.get("error"):
        raise FoyerAuthError(f"Google didn't complete the sign-in: {error[0]}")
    code = (query.get("code") or query.get("authorization_code") or [""])[0]
    if not code:
        raise FoyerAuthError("That address is incomplete: it has no code")
    return code


def _text(reply: dict[str, Any], key: str) -> str:
    """Return a value that the token reply must have."""
    value = reply.get(key)
    if not isinstance(value, str) or not value:
        raise FoyerResponseError(f"Google's token reply has no {key}")
    return value
