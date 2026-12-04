"""Tests of the session handshake and the ciphers, against a device's side of it.

The device here (``tests/fake_device.py``) computes its half from the protocol
alone, so these pass only if the client's key exchange, proof and cipher
layout are the ones a device expects.
"""

from __future__ import annotations

import pytest

from aioespweaver.local_ctrl.local_ctrl import build_security, establish_session

from .fake_device import FakeDevice, FakeDeviceTransport

# Every security scheme a device may speak, by (security, patch version).
SCHEMES = [
    pytest.param(0, 0, id="security 0"),
    pytest.param(1, 0, id="security 1, one shared keystream"),
    pytest.param(1, 1, id="security 1, a keystream per direction"),
    pytest.param(2, 0, id="security 2, fixed nonce"),
    pytest.param(2, 1, id="security 2, counting nonce"),
]

POP = "abcd1234"


async def _connect(device: FakeDevice, pop: str = POP):
    transport = FakeDeviceTransport(device)
    security = await build_security(transport, device.sec_ver, pop)
    assert security is not None
    return transport, security, await establish_session(transport, security)


@pytest.mark.parametrize(("sec_ver", "patch_ver"), SCHEMES)
async def test_the_handshake_ends_with_both_sides_agreeing(
    sec_ver: int, patch_ver: int
) -> None:
    """The client and the device finish the handshake and call it established."""
    device = FakeDevice(sec_ver, POP, sec_patch_ver=patch_ver)

    _, _, established = await _connect(device)

    assert established
    assert device.established
    assert device.sessions_started == 1


@pytest.mark.parametrize(("sec_ver", "patch_ver"), SCHEMES)
async def test_requests_and_answers_are_read_on_the_other_side(
    sec_ver: int, patch_ver: int
) -> None:
    """Several exchanges in a row decrypt to what was sent, in both directions."""
    device = FakeDevice(sec_ver, POP, sec_patch_ver=patch_ver)
    _, security, _ = await _connect(device)

    for turn in range(5):
        request = f"request {turn} ".encode() * (turn + 1)
        answer = f"answer {turn} ".encode() * (7 - turn)

        assert device.decrypt(security.encrypt_data(request)) == request
        assert security.decrypt_data(device.encrypt(answer)) == answer


@pytest.mark.parametrize(
    ("sec_ver", "patch_ver"),
    [
        pytest.param(1, 1, id="security 1, a keystream per direction"),
        pytest.param(2, 0, id="security 2, fixed nonce"),
    ],
)
async def test_a_report_between_a_request_and_its_answer_is_still_read(
    sec_ver: int, patch_ver: int
) -> None:
    """A device that reports on its own does not put the two sides out of step.

    The schemes listed are those whose two directions do not share a counter;
    with the others a report would shift the keystream under the request.
    """
    device = FakeDevice(sec_ver, POP, sec_patch_ver=patch_ver)
    _, security, _ = await _connect(device)

    first_report = device.encrypt(b"report one")
    request = security.encrypt_data(b"a request")
    second_report = device.encrypt(b"report two, longer than the first")
    answer = device.encrypt(b"the answer")

    assert security.decrypt_data(first_report) == b"report one"
    assert device.decrypt(request) == b"a request"
    assert security.decrypt_data(second_report) == b"report two, longer than the first"
    assert security.decrypt_data(answer) == b"the answer"


@pytest.mark.parametrize(
    ("sec_ver", "patch_ver"),
    [
        pytest.param(1, 0, id="security 1, one shared keystream"),
        pytest.param(1, 1, id="security 1, a keystream per direction"),
        pytest.param(2, 0, id="security 2, fixed nonce"),
        pytest.param(2, 1, id="security 2, counting nonce"),
    ],
)
async def test_the_wrong_pop_does_not_establish_a_session(
    sec_ver: int, patch_ver: int
) -> None:
    """Neither side takes the session as established when the PoP is wrong."""
    device = FakeDevice(sec_ver, POP, sec_patch_ver=patch_ver)

    _, _, established = await _connect(device, pop="not the pop")

    assert not established
    assert not device.established


async def test_a_device_with_no_pop_is_reached_with_none() -> None:
    """Security 1 without a PoP uses the exchanged key as it is."""
    device = FakeDevice(1, "")

    _, security, established = await _connect(device, pop="")

    assert established
    assert device.decrypt(security.encrypt_data(b"hello")) == b"hello"


async def test_the_patch_version_is_asked_before_the_handshake() -> None:
    """The cipher layout comes from the version endpoint, read first."""
    device = FakeDevice(1, POP, sec_patch_ver=1)

    transport, _, _ = await _connect(device)

    assert [endpoint for endpoint, _, _ in transport.exchanges] == [
        "esp_local_ctrl/version",
        "esp_local_ctrl/session",
        "esp_local_ctrl/session",
    ]


async def test_security_0_asks_for_no_patch_version() -> None:
    """Nothing depends on the patch version without encryption."""
    transport, _, _ = await _connect(FakeDevice(0))

    assert [endpoint for endpoint, _, _ in transport.exchanges] == [
        "esp_local_ctrl/session"
    ]


async def test_a_security_version_not_spoken_gives_no_context() -> None:
    """An unknown security version is refused before anything is sent."""
    transport = FakeDeviceTransport(FakeDevice(0))

    assert await build_security(transport, 3, POP) is None


async def test_a_session_with_two_keystreams_is_not_offered_for_saving() -> None:
    """The base class would save one counter of the two, and restore a wrong one."""
    device = FakeDevice(1, POP, sec_patch_ver=1)
    _, security, _ = await _connect(device)

    assert security.serialize() is None
    assert type(security).deserialize({"shared_key": "", "ctr_offset": 0}) is None
