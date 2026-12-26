"""Tests for signing in and renewing a Google Home session."""

import json

import pytest
from aiohttp import ClientConnectionError

from custom_components.nest_protect.aiofoyer import (
    FoyerAuthError,
    FoyerClient,
    FoyerError,
    FoyerResponseError,
    FoyerUnavailableError,
    start_login,
)
from custom_components.nest_protect.aiofoyer.auth import (
    ADVICE_URL,
    ISSUE_TOKEN_URL,
    REDIRECT_URI,
    TOKEN_URL,
    USERINFO_URL,
)

from .conftest import (
    ADVICE_REPLY,
    ISSUE_REPLY,
    SAFARIVC_URL,
    SIGNIN_URL,
    TOKEN_REPLY,
    USERINFO_REPLY,
)

DEVICE_ID = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"


def _mock_login(google) -> None:
    """Answer the Google Home sign-in endpoints."""
    google.post(ADVICE_URL, json=ADVICE_REPLY)
    google.get(SAFARIVC_URL, status=302, headers={"Location": SIGNIN_URL})
    google.post(TOKEN_URL, json=TOKEN_REPLY)
    google.post(ISSUE_TOKEN_URL, json=ISSUE_REPLY)
    google.get(USERINFO_URL, json=USERINFO_REPLY)


async def test_sign_in_link_opens_google_home_not_nest(google, session) -> None:
    """The Nest iOS client is the one that can disappear in January."""
    _mock_login(google)
    login = await start_login(session)

    assert login.url == f"{SAFARIVC_URL}#igresponse=dGVzdA=="
    assert "733249279899" not in login.url
    assert "/embedded/setup/v2/safarivc" in login.url
    ((_, url, body, _), *_) = google.mock_calls
    assert str(url) == ADVICE_URL
    payload = json.loads(body)
    assert payload["client_id"].startswith("498579633514-")
    assert payload["package_name"] == "com.google.Chromecast"
    assert payload["device_challenge_request"]


async def test_sign_in_link_keeps_the_device_check_fragment(google, session) -> None:
    """The device-check answer lives in the fragment and has to stay on the URL."""
    google.post(
        ADVICE_URL, json={**ADVICE_REPLY, "uri": f"{SAFARIVC_URL}#igresponse=abc"}
    )
    google.get(SAFARIVC_URL, status=302, headers={"Location": SIGNIN_URL})

    login = await start_login(session)

    assert login.url == f"{SAFARIVC_URL}#igresponse=dGVzdA=="


async def test_sign_in_link_encodes_the_redirect_uri_query(google, session) -> None:
    """authadvice leaves a raw '?' in redirect_uri, which OAuth requires encoded."""
    raw = (
        "https://accounts.google.com/embedded/setup/v2/safarivc"
        f"?redirect_uri={REDIRECT_URI}?login%3Dcode"
        "&scope=https://www.google.com/accounts/OAuthLogin"
    )
    google.post(ADVICE_URL, json={**ADVICE_REPLY, "uri": raw})

    login = await start_login(session)

    assert login.url.count("?") == 1
    assert "authCallback?login" not in login.url
    assert (
        "redirect_uri=com.google.sso.498579633514-hhlrn8mcjv1427j0s19dgfoe5cqaba4l"
        "%3A%2FauthCallback%3Flogin%3Dcode"
    ) in login.url
    assert "/embedded/setup/v2/safarivc" in login.url
    assert login.url.endswith("#igresponse=dGVzdA==")


async def test_finish_swaps_the_code_for_tokens(google, session) -> None:
    """The code is sent with the verifier from authadvice."""
    _mock_login(google)
    login = await start_login(session)
    address = f"{REDIRECT_URI}?login=code&code=4/0Acode"

    tokens = await login.finish(session, f"  Location: {address}  ")

    assert tokens.refresh_token == "secret-refresh-token"
    assert tokens.account_id == "123"
    assert tokens.email == "secret@example.com"
    exchange = next(
        form for _, url, form, _ in google.mock_calls if str(url) == TOKEN_URL
    )
    assert exchange["code"] == "4/0Acode"
    assert exchange["code_verifier"] == "secret-code-verifier"
    assert exchange["client_id"] == "936475272427.apps.googleusercontent.com"


async def test_finish_accepts_the_console_line_chrome_prints(google, session) -> None:
    """Chrome stays on the sign-in page and only logs the blocked callback."""
    _mock_login(google)
    login = await start_login(session)
    address = f"{REDIRECT_URI}?login=code&authorization_code=4/0Acode"
    pasted = (
        "Failed to launch "
        f"'{address}' because the scheme does not have a registered handler."
    )

    tokens = await login.finish(session, pasted)

    assert tokens.refresh_token == "secret-refresh-token"
    exchange = next(
        form for _, url, form, _ in google.mock_calls if str(url) == TOKEN_URL
    )
    assert exchange["code"] == "4/0Acode"


async def test_finish_accepts_the_safarivc_redirect(google, session) -> None:
    """Firefox reports the callback inside SafariVCRedirect."""
    from urllib.parse import quote

    _mock_login(google)
    login = await start_login(session)
    address = f"{REDIRECT_URI}?login=code&code=4/0Acode"
    pasted = (
        'Prevented navigation to "https://accounts.google.com/SafariVCRedirect'
        f'?redirect_uri={quote(address, safe="")}" due to an unknown protocol.'
    )

    tokens = await login.finish(session, pasted)

    assert tokens.refresh_token == "secret-refresh-token"
    assert tokens.account_id == "123"
    assert tokens.email == "secret@example.com"
    exchange = next(
        form for _, url, form, _ in google.mock_calls if str(url) == TOKEN_URL
    )
    assert exchange["code"] == "4/0Acode"
    assert exchange["code_verifier"] == "secret-code-verifier"
    assert exchange["client_id"] == "936475272427.apps.googleusercontent.com"


@pytest.mark.parametrize(
    ("pasted", "message"),
    [
        pytest.param(
            "https://accounts.google.com/signin", "isn't the address", id="wrong"
        ),
        pytest.param(
            f"{REDIRECT_URI}?error=access_denied", "access_denied", id="denied"
        ),
        pytest.param(f"{REDIRECT_URI}?login=code", "no code", id="no-code"),
    ],
)
async def test_finish_rejects_a_bad_address(google, session, pasted, message) -> None:
    """Nothing is sent to Google for an address that can't be from this sign-in."""
    _mock_login(google)
    login = await start_login(session)

    with pytest.raises(FoyerAuthError, match=message):
        await login.finish(session, pasted)


async def test_start_login_requires_a_device_check(google, session) -> None:
    """Google Home sign-in is rejected later unless the URL carries igresponse."""
    google.post(
        ADVICE_URL,
        json={
            key: value
            for key, value in ADVICE_REPLY.items()
            if key != "iosguard_challenge"
        },
    )

    with pytest.raises(FoyerResponseError, match="device check"):
        await start_login(session)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        pytest.param(
            {"status": 401, "json": {"error": "invalid_grant"}},
            FoyerAuthError,
            id="revoked",
        ),
        pytest.param(
            {"status": 400, "json": {"error": "invalid_client"}},
            FoyerAuthError,
            id="client-retired",
        ),
        pytest.param({"status": 429}, FoyerUnavailableError, id="rate-limited"),
        pytest.param({"status": 503}, FoyerUnavailableError, id="down"),
        pytest.param(
            {"exc": ClientConnectionError()}, FoyerUnavailableError, id="offline"
        ),
        pytest.param({"exc": TimeoutError()}, FoyerUnavailableError, id="timeout"),
        pytest.param({"text": "<html>"}, FoyerResponseError, id="not-json"),
        pytest.param({"json": {"expires_in": 1}}, FoyerResponseError, id="no-token"),
    ],
)
async def test_refresh_failures_say_what_to_do_next(
    google, session, reply, expected
) -> None:
    """Only a rejected sign-in may ask the user to sign in again."""
    google.post(ISSUE_TOKEN_URL, **reply)

    with pytest.raises(FoyerError) as caught:
        await FoyerClient(session, "secret-refresh-token", DEVICE_ID).get_homes()

    assert type(caught.value) is expected
    assert "secret" not in str(caught.value)
