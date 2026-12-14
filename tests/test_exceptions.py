# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test what the package raises about a device, and what it leaves alone."""

import asyncio
import inspect

import pytest

import aioespweaver
from aioespweaver.exceptions import (
    DeviceConnectionError,
    ESPWeaverError,
    raises_connection_error,
)


def _failing(error: BaseException):
    """Return a device call that ends with one error."""

    @raises_connection_error
    async def call() -> None:
        """Fail as the device layer underneath would."""
        raise error

    return call


class TestTheExceptions:
    """One exception to catch, with a base for whatever joins it."""

    def test_a_connection_error_is_one_of_ours(self) -> None:
        """Catching the base catches it."""
        assert issubclass(DeviceConnectionError, ESPWeaverError)
        assert issubclass(ESPWeaverError, Exception)

    def test_it_is_not_one_of_the_errors_it_replaces(self) -> None:
        """A net left over for the old errors must not catch it by accident."""
        assert not issubclass(DeviceConnectionError, (OSError, RuntimeError))

    def test_both_are_offered_by_the_package(self) -> None:
        """An application imports them from the top."""
        assert aioespweaver.DeviceConnectionError is DeviceConnectionError
        assert aioespweaver.ESPWeaverError is ESPWeaverError


class TestRaisesConnectionError:
    """What escapes a device call leaves as the package's own exception."""

    @pytest.mark.parametrize(
        "error",
        [
            OSError("No route to host"),
            ConnectionResetError("reset"),
            TimeoutError("timed out"),
            RuntimeError("Connection Failure : refused"),
        ],
        ids=lambda error: type(error).__name__,
    )
    async def test_the_network_s_and_the_transport_s_errors_are_replaced(
        self, error: Exception
    ) -> None:
        """The message is kept, and so is the error underneath."""
        with pytest.raises(DeviceConnectionError, match=str(error)) as caught:
            await _failing(error)()

        assert caught.value.__cause__ is error

    async def test_an_error_with_no_message_is_named(self) -> None:
        """A log line is not left with nothing after the colon."""
        with pytest.raises(DeviceConnectionError, match="TimeoutError"):
            await _failing(TimeoutError())()

    async def test_a_cancellation_passes_through(self) -> None:
        """Whoever cancelled the call has to see it end as cancelled."""
        with pytest.raises(asyncio.CancelledError):
            await _failing(asyncio.CancelledError())()

    @pytest.mark.parametrize("error", [ValueError("bad"), KeyError("missing")])
    async def test_a_mistake_in_the_code_is_not_dressed_up(
        self, error: Exception
    ) -> None:
        """Only what a device or a network does is a connection error."""
        with pytest.raises(type(error)):
            await _failing(error)()

    async def test_one_of_ours_is_not_wrapped_again(self) -> None:
        """A call made of other calls hands the first error on as it is."""
        error = DeviceConnectionError("gone")

        with pytest.raises(DeviceConnectionError) as caught:
            await _failing(error)()

        assert caught.value is error

    async def test_an_answer_is_handed_back(self) -> None:
        """A call that works is not changed."""

        @raises_connection_error
        async def call(value: int, *, twice: bool = False) -> int:
            """Answer."""
            return value * 2 if twice else value

        assert await call(3, twice=True) == 6

    def test_the_call_keeps_its_name_and_stays_a_coroutine(self) -> None:
        """A mock made to the shape of the API still sees a coroutine."""

        @raises_connection_error
        async def read_it() -> None:
            """Read."""

        assert read_it.__name__ == "read_it"
        assert read_it.__doc__ == "Read."
        assert inspect.iscoroutinefunction(read_it)
