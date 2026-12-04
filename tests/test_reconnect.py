# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test following whether a node answers, and reaching it again when it stops."""

import asyncio
from collections.abc import Coroutine
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aioespweaver.client.device_api import ESPWeaverApi
from aioespweaver.exceptions import DeviceConnectionError
from aioespweaver.reconnect import FIRST_ATTEMPT_DELAY, ReconnectLogic

TEST_NODE_ID = "test_node"


class Application:
    """What the logic is given by the application: a task factory and two callbacks."""

    def __init__(self) -> None:
        """Start with nothing heard and nothing started."""
        self.changes: list[bool] = []
        self.reconnected = 0
        self.tasks: list[asyncio.Task[bool]] = []

    def create_task(self, attempts: Coroutine[Any, Any, bool]) -> asyncio.Task[bool]:
        """Run the attempts as a plain task, and remember it."""
        task = asyncio.get_running_loop().create_task(attempts)
        self.tasks.append(task)
        return task

    def on_change(self, available: bool) -> None:
        """Remember what the node was said to be."""
        self.changes.append(available)

    def on_reconnected(self) -> None:
        """Count the attempts that reached the node."""
        self.reconnected += 1


@pytest.fixture
def api() -> MagicMock:
    """An API that never reaches the node, until a test says otherwise."""
    mock = MagicMock(spec=ESPWeaverApi)
    mock.reconnect = AsyncMock(return_value=False)
    return mock


@pytest.fixture
def application() -> Application:
    """The application's side of the logic."""
    return Application()


@pytest.fixture
async def logic(api: MagicMock, application: Application) -> Any:
    """The logic of the test node; whatever run it started is stopped afterwards."""
    logic = ReconnectLogic(
        api,
        TEST_NODE_ID,
        create_task=application.create_task,
        on_change=application.on_change,
        on_reconnected=application.on_reconnected,
    )
    yield logic
    await logic.stop()


@pytest.fixture
def waits() -> Any:
    """Every wait of a run, recorded and not waited for."""
    recorded: list[float] = []

    async def no_wait(delay: float) -> None:
        recorded.append(delay)

    with patch("aioespweaver.reconnect.asyncio.sleep", no_wait):
        yield recorded


class TestWhetherTheNodeAnswers:
    """What the application is told, and what is logged."""

    def test_a_node_counts_as_not_answering_until_it_does(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """Nothing is known of a node that was never asked."""
        assert logic.available is False
        assert logic.reconnecting is False
        assert application.changes == []

    def test_the_first_answer_is_passed_on_and_is_not_a_recovery(
        self,
        logic: ReconnectLogic,
        application: Application,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A node reached for the first time has not come back from anywhere."""
        caplog.set_level(logging.INFO)

        logic.answered()

        assert logic.available is True
        assert application.changes == [True]
        assert "back online" not in caplog.text

    def test_an_answer_like_the_last_is_not_passed_on_again(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """The application hears of changes only."""
        logic.answered()
        logic.answered()

        assert application.changes == [True]

    async def test_a_loss_and_a_recovery_are_each_logged_once(
        self,
        logic: ReconnectLogic,
        application: Application,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """One line when the node goes, one when it is back."""
        caplog.set_level(logging.INFO)
        logic.answered()

        logic.unanswered()
        logic.unanswered()
        logic.answered()

        assert application.changes == [True, False, True]
        assert caplog.text.count(f"Device {TEST_NODE_ID} is unavailable") == 1
        assert caplog.text.count(f"Device {TEST_NODE_ID} is back online") == 1

    async def test_a_node_never_reached_is_looked_for_without_a_change(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """An unanswered poll of a node that never answered still starts a run."""
        logic.unanswered()

        assert application.changes == []
        assert logic.reconnecting is True

    def test_every_answer_clears_the_backoff_count(self, logic: ReconnectLogic) -> None:
        """Not only the first answer after a loss."""
        logic.answered()
        logic._attempt = 3

        logic.answered()

        assert logic._attempt == 0

    def test_an_unanswered_poll_keeps_the_backoff_count(
        self, logic: ReconnectLogic
    ) -> None:
        """A run under way goes on from where it was."""
        logic.answered()
        logic._attempt = 1

        with patch.object(logic, "start"):
            logic.unanswered()

        assert logic._attempt == 1


class TestALostConnection:
    """A session the node's client reports as gone."""

    async def test_it_starts_a_run_from_the_beginning(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """The node was reachable a moment ago: the first attempt is due at once."""
        logic.answered()
        logic._attempt = 4

        logic.connection_lost()

        assert logic.available is False
        assert logic._attempt == 0
        assert logic.reconnecting is True
        assert application.changes == [True, False]

    async def test_it_is_left_to_the_run_under_way(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """A loss reported during an attempt is that attempt's to deal with."""
        logic.unanswered()
        running = logic._task
        logic._attempt = 3

        logic.connection_lost()

        assert logic._attempt == 3
        assert logic._task is running
        assert len(application.tasks) == 1

    async def test_a_session_opened_elsewhere_and_lost_again_is_counted_as_lost(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """A run still pending does not hide the loss of a session counted since."""
        logic.unanswered()
        logic._attempt = 4
        logic.answered()

        logic.connection_lost()

        assert logic.available is False
        assert logic._attempt == 0
        assert application.changes == [True, False]
        # The run that was pending carries on: no second one is started.
        assert len(application.tasks) == 1


class TestARunOfAttempts:
    """One run: an attempt, then one more after each of ``RECONNECT_DELAYS``."""

    async def test_a_run_under_way_is_not_started_twice(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """Whoever asks, there is one run."""
        logic.start(3600)
        logic.start()

        assert len(application.tasks) == 1

    async def test_the_first_attempt_waits_a_moment(
        self, logic: ReconnectLogic, waits: list[float]
    ) -> None:
        """A session just lost is not reopened in the same instant."""
        logic.unanswered()
        assert logic._task is not None
        await logic._task

        assert waits[0] == FIRST_ATTEMPT_DELAY

    async def test_a_run_goes_through_every_delay_and_stops(
        self, logic: ReconnectLogic, api: MagicMock, waits: list[float]
    ) -> None:
        """When the delays run out the run ends, with the count back at zero."""
        with patch("aioespweaver.reconnect.RECONNECT_DELAYS", (1, 2, 4)):
            assert await logic._run(0.5) is False

        assert waits == [0.5, 1, 2, 4]
        assert api.reconnect.await_count == 4
        assert logic._attempt == 0
        assert logic.available is False

    async def test_a_run_ends_with_the_attempt_that_succeeds(
        self,
        logic: ReconnectLogic,
        api: MagicMock,
        application: Application,
        waits: list[float],
    ) -> None:
        """The node is counted as answering and the application is told to read it."""
        api.reconnect.side_effect = [False, False, True]

        with patch("aioespweaver.reconnect.RECONNECT_DELAYS", (1, 2, 4)):
            assert await logic._run(0) is True

        assert waits == [0, 1, 2]
        assert logic.available is True
        assert logic._attempt == 0
        assert application.changes == [True]
        assert application.reconnected == 1

    async def test_a_finished_run_clears_its_task(
        self, logic: ReconnectLogic, waits: list[float]
    ) -> None:
        """So that the next unanswered poll can start another."""
        with patch("aioespweaver.reconnect.RECONNECT_DELAYS", ()):
            logic.start(0)
            assert logic._task is not None
            await logic._task

        assert logic._task is None
        assert logic.reconnecting is False

    async def test_a_run_stopped_while_waiting_ends(
        self, logic: ReconnectLogic, api: MagicMock
    ) -> None:
        """Stopping cancels the run and waits for it to be gone."""
        logic.start(3600)
        await asyncio.sleep(0)

        await logic.stop()

        assert logic._task is None
        api.reconnect.assert_not_awaited()

    async def test_stopping_with_no_run_is_harmless(
        self, logic: ReconnectLogic
    ) -> None:
        """Nothing to cancel is not an error."""
        await logic.stop()

        assert logic.reconnecting is False


class TestOneAttempt:
    """What one attempt does with what the library says."""

    async def test_a_node_that_answers_meanwhile_is_not_asked(
        self, logic: ReconnectLogic, api: MagicMock, application: Application
    ) -> None:
        """A session opened elsewhere during the wait ends the run."""
        logic.answered()

        assert await logic._attempt_once() is True

        api.reconnect.assert_not_awaited()
        assert application.reconnected == 0

    async def test_an_attempt_that_did_not_reach_the_node_changes_nothing(
        self, logic: ReconnectLogic, application: Application
    ) -> None:
        """The node still counts as not answering."""
        assert await logic._attempt_once() is False

        assert logic.available is False
        assert application.changes == []
        assert application.reconnected == 0

    async def test_a_connection_error_is_a_failed_attempt(
        self, logic: ReconnectLogic, api: MagicMock
    ) -> None:
        """What the library raises about the device does not end the run."""
        api.reconnect.side_effect = DeviceConnectionError("no route")

        assert await logic._attempt_once() is False

    async def test_an_unexpected_error_is_logged_and_does_not_end_the_retries(
        self, logic: ReconnectLogic, api: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """One bad attempt is said out loud, and the next one is still made."""
        api.reconnect.side_effect = ValueError("unexpected")

        assert await logic._attempt_once() is False

        assert f"Unexpected error during reconnection for {TEST_NODE_ID}" in caplog.text

    async def test_a_cancelled_attempt_is_cancelled(
        self, logic: ReconnectLogic, api: MagicMock
    ) -> None:
        """Cancellation is not swallowed with the other errors."""
        api.reconnect.side_effect = asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await logic._attempt_once()
