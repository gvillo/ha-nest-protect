"""Answer Google Home's iOSGuard device check.

Google Home iOS does not start a browser sign-in with authadvice alone. The
client sends a device_challenge_request, Google returns JavaScript, and the
answer is attached to the sign-in URL as #igresponse. Without that fragment
Google shows the account chooser and then rejects the attempt as unsafe.

The challenge runtime is vendored from nest-google-home-signin (Apache-2.0).
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import struct
import zlib
from pathlib import Path
from typing import Any

_LIMIT = 2 * 1024 * 1024
_MAX_FIELDS = 1024
_WIRE_VARINT = 0
_WIRE_FIXED64 = 1
_WIRE_LEN = 2
_ENVELOPE_FIELD = 3
_FORMAT_FIELD = 2
_PAYLOAD_FIELD = 1
_VARINT_CONTINUE = 0x80
_VARINT_MASK = 0x7F
_RETRYABLE = frozenset({"UNSUPPORTED_CLASS", "UNKNOWN_TYPE_ENCODING"})
_SOLVER = Path(__file__).with_name("iosguard") / "solve.mjs"
_NODE_CANDIDATES = (
    os.environ.get("NEST_PROTECT_NODE"),
    "/config/nest-protect-runtime/bin/node",
    shutil.which("node"),
)

# Catalog and app context were captured from this iPhone profile.
DEVICE_MODEL = "iPhone17,3"
DEVICE_OS = "26.2"
DEVICE_BUILD = "23C55"
APP_BUILD = "3.11.104"


class ChallengeRetryError(Exception):
    """Google sampled a class this catalog snapshot does not contain."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def pack_challenge_request(request_id: int) -> str:
    """Return the base64url device_challenge_request for authadvice."""
    inner = b"".join(
        (
            _u32(1, 36),
            _str(2, APP_BUILD),
            _str(3, DEVICE_MODEL),
            _str(4, DEVICE_OS),
            _dbl(7, 0.000065),
            _u32(8, 16777228),
            _dbl(11, 0.000075),
            _u32(12, 8),
            _str(13, "com.google.Chromecast"),
            _str(14, DEVICE_BUILD),
            _fixed64(17, request_id),
        )
    )
    return _pack(10, inner)


def pack_challenge_response(
    result: str, challenge_id: int | None, request_id: int
) -> str:
    """Return the base64url igresponse fragment value."""
    timings = b"".join(
        (
            _dbl(1, 0.008),
            _dbl(2, 0.07),
            _dbl(3, 0.005),
            _dbl(4, 0.000001),
        )
    )
    inner = _str(1, result) + _bytes(3, timings) + _fixed64(7, request_id)
    if challenge_id is not None:
        inner += _fixed64(6, challenge_id)
    return _pack(5, inner)


def unpack_challenge(setup: str, challenge: str) -> tuple[str, str, str, int | None]:
    """Return setup JS, challenge JS, immediate response, and challenge id."""
    setup_fields = _unpack(setup)
    challenge_fields = _unpack(challenge)
    return (
        _field_text(setup_fields, 1),
        _field_text(challenge_fields, 1),
        _field_text(challenge_fields, 2),
        _field_fixed64(challenge_fields, 5),
    )


async def answer_challenge(
    challenge: dict[str, Any],
    request_id: int,
    device_id: str,
    bundle_id: str,
) -> str:
    """Solve Google's iOSGuard challenge and return the igresponse value."""
    setup = challenge.get("device_challenge_setup")
    body = challenge.get("device_challenge")
    if not isinstance(setup, str) or not isinstance(body, str):
        raise _response_error("Google's device check is incomplete")
    setup_js, challenge_js, immediate, challenge_id = unpack_challenge(setup, body)
    if setup_js and challenge_js:
        result = await _run_solver(setup_js, challenge_js, device_id, bundle_id)
    elif immediate:
        result = immediate
    else:
        raise _response_error("Google's device check has an unsupported format")
    return pack_challenge_response(result, challenge_id, request_id)


def find_node() -> str:
    """Return a Node.js binary that can run the challenge solver."""
    for candidate in _NODE_CANDIDATES:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise _auth_error("Google Home sign-in needs Node.js to complete the device check")


async def _run_solver(
    setup: str, challenge: str, device_id: str, bundle_id: str
) -> str:
    """Run the vendored solver in a subprocess and return its result string."""
    node = find_node()
    payload = json.dumps(
        {
            "setup": setup,
            "challenge": challenge,
            "deviceId": device_id,
            "bundleId": bundle_id,
        }
    ).encode()
    try:
        process = await asyncio.create_subprocess_exec(
            node,
            str(_SOLVER),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _stderr = await asyncio.wait_for(
            process.communicate(payload), timeout=20
        )
    except TimeoutError as error:
        raise _auth_error("Google's device check timed out") from error
    except OSError as error:
        raise _auth_error("Couldn't start the Google Home device check") from error
    try:
        reply = json.loads(stdout)
    except ValueError as error:
        raise _response_error(
            "The device check returned an unreadable reply"
        ) from error
    if (
        reply.get("ok") is True
        and isinstance(reply.get("result"), str)
        and reply["result"]
    ):
        return reply["result"]
    code = reply.get("code")
    if isinstance(code, str) and code in _RETRYABLE:
        raise ChallengeRetryError(code)
    raise _auth_error("Google's device check failed")


def _pack(field: int, data: bytes) -> str:
    compressed = zlib.compress(data)
    inner = _bytes(1, compressed) + _bytes(2, b"\x01")
    return _b64(_bytes(field, inner))


def _unpack(text: str) -> list[tuple[int, int, int, bytes]]:
    outer = _read(_unb64(text))
    inner = next(
        (
            item
            for item in reversed(outer)
            if item[0] == _ENVELOPE_FIELD and item[1] == _WIRE_LEN
        ),
        None,
    )
    if inner is None:
        raise _response_error("Google's device check envelope is incomplete")
    fields = _read(inner[3])
    formats: list[int] = []
    payload = b""
    for number, wire, integer, data in fields:
        if number == _FORMAT_FIELD:
            if wire == _WIRE_VARINT:
                formats.append(integer)
            elif wire == _WIRE_LEN:
                formats.extend(data)
        elif number == _PAYLOAD_FIELD and wire == _WIRE_LEN:
            payload = data
    if 1 not in formats or any(value not in {1, 4} for value in formats) or not payload:
        raise _response_error("Google's device check compression isn't supported")
    try:
        return _read(zlib.decompress(payload))
    except zlib.error as error:
        raise _response_error(
            "Google's device check couldn't be decompressed"
        ) from error


def _read(data: bytes) -> list[tuple[int, int, int, bytes]]:
    if len(data) > _LIMIT:
        raise _response_error("Google's device check is too large")
    offset = 0
    fields: list[tuple[int, int, int, bytes]] = []

    def varint() -> int:
        nonlocal offset
        value = 0
        for index in range(10):
            if offset >= len(data):
                raise _response_error("Google's device check is truncated")
            byte = data[offset]
            offset += 1
            value |= (byte & _VARINT_MASK) << (index * 7)
            if byte < _VARINT_CONTINUE:
                return value
        raise _response_error("Google's device check has an invalid integer")

    while offset < len(data):
        tag = varint()
        number, wire = tag >> 3, tag & 7
        integer = 0
        contents = b""
        if wire == _WIRE_VARINT:
            integer = varint()
        elif wire in {_WIRE_FIXED64, 5}:
            size = 8 if wire == _WIRE_FIXED64 else 4
            if offset + size > len(data):
                raise _response_error("Google's device check is truncated")
            integer = int.from_bytes(data[offset : offset + size], "little")
            offset += size
        elif wire == _WIRE_LEN:
            size = varint()
            if size > _LIMIT or offset + size > len(data):
                raise _response_error("Google's device check is truncated")
            contents = data[offset : offset + size]
            offset += size
        else:
            raise _response_error("Google's device check has an unsupported field")
        fields.append((number, wire, integer, contents))
        if len(fields) > _MAX_FIELDS:
            raise _response_error("Google's device check has too many fields")
    return fields


def _field_text(fields: list[tuple[int, int, int, bytes]], number: int) -> str:
    for field, wire, _integer, data in reversed(fields):
        if field == number and wire == _WIRE_LEN:
            return data.decode()
    return ""


def _field_fixed64(
    fields: list[tuple[int, int, int, bytes]], number: int
) -> int | None:
    for field, wire, integer, _data in reversed(fields):
        if field == number and wire == _WIRE_FIXED64:
            return integer
    return None


def _b64(data: bytes) -> str:
    # iOSGuard envelopes keep '=' padding. Stripping it makes Google reject the URL.
    return base64.urlsafe_b64encode(data).decode()


def _unb64(text: str) -> bytes:
    if not isinstance(text, str) or len(text) > _LIMIT * 2:
        raise _response_error("Google's device check encoding is invalid")
    padded = text + "=" * ((4 - len(text) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except ValueError as error:
        raise _response_error("Google's device check encoding is invalid") from error


def _auth_error(message: str) -> Exception:
    from .auth import FoyerAuthError

    return FoyerAuthError(message)


def _response_error(message: str) -> Exception:
    from .auth import FoyerResponseError

    return FoyerResponseError(message)


def _varint(value: int) -> bytes:
    out = bytearray()
    while value > _VARINT_MASK:
        out.append((value & _VARINT_MASK) | _VARINT_CONTINUE)
        value >>= 7
    out.append(value & 0x7F)
    return bytes(out)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _u32(field: int, value: int) -> bytes:
    return _key(field, 0) + _varint(value)


def _str(field: int, value: str) -> bytes:
    return _bytes(field, value.encode())


def _bytes(field: int, value: bytes) -> bytes:
    return _key(field, 2) + _varint(len(value)) + value


def _dbl(field: int, value: float) -> bytes:
    return _key(field, 1) + struct.pack("<d", value)


def _fixed64(field: int, value: int) -> bytes:
    return _key(field, 1) + struct.pack("<Q", value)
