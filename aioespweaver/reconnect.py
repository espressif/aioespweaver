# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Whether a node answers, and reaching it again when it stops.

One :class:`ReconnectLogic` per node. The application tells it what it learns
of the node - a poll answered or not, a session opened or lost - and is told
when the node starts or stops counting as answering. While the node does not
answer, attempts to reach it are made at growing intervals.

What the application shows of this, and when, stays its own: the logic knows
nothing of entities.
"""

import asyncio
from collections.abc import Callable, Coroutine
import contextlib
import logging
from typing import TYPE_CHECKING, Any, Final

from .exceptions import DeviceConnectionError

if TYPE_CHECKING:
    from .client.device_api import ESPWeaverApi

_LOGGER = logging.getLogger(__name__)

# How long the first attempt of a run waits: a session that was just lost is
# usually reopened at once, but not in the same instant.
FIRST_ATTEMPT_DELAY: Final = 0.5

# The waits between the attempts that follow, in seconds. When they run out
# the run ends, and the next poll that goes unanswered starts another.
RECONNECT_DELAYS: Final[tuple[float, ...]] = (1, 2, 4, 8, 16, 30)

# Starts the coroutine of a run as a task the application owns: one it does
# not wait for when starting up, and cancels when it stops.
type TaskFactory = Callable[[Coroutine[Any, Any, bool]], asyncio.Task[bool]]


class ReconnectLogic:
    """Follows whether one node answers, and tries to reach it when it does not."""

    def __init__(
        self,
        api: ESPWeaverApi,
        node_id: str,
        *,
        create_task: TaskFactory,
        on_change: Callable[[bool], None],
        on_reconnected: Callable[[], None],
    ) -> None:
        """Bind to one node, which counts as not answering until told otherwise.

        Args:
            create_task: Starts a run of attempts as a task of the application.
            on_change: Called with True when the node starts counting as
                answering and with False when it stops; never twice in a row
                with the same value.
            on_reconnected: Called after an attempt made here reached the
                node, for the application to read the node's state again.
        """
        self._api = api
        self._node_id = node_id
        self._create_task = create_task
        self._on_change = on_change
        self._on_reconnected = on_reconnected

        self._available = False
        # True after a loss was logged, so that a recovery can be logged as
        # one without calling the first answer of a node a recovery.
        self._loss_logged = False
        self._attempt = 0
        self._task: asyncio.Task[bool] | None = None

    @property
    def available(self) -> bool:
        """Whether the node answered the last time anything was learnt of it."""
        return self._available

    @property
    def reconnecting(self) -> bool:
        """Whether an attempt to reach the node is pending or running."""
        return self._task is not None and not self._task.done()

    def answered(self) -> None:
        """Note that the node answered: a poll, or a session opened to it."""
        self._set(True)

    def unanswered(self) -> None:
        """Note a poll the node did not answer, and start trying to reach it."""
        self._set(False)
        self.start()

    def connection_lost(self) -> None:
        """Note a connection the node's client has just lost.

        The backoff starts over: the node was reachable a moment ago, so the
        first attempt is due at once, whatever an earlier run got to. A loss
        reported while an attempt is already under way is that attempt's to
        deal with, unless a session opened elsewhere has since been counted:
        that one is gone, and has to be counted as gone.
        """
        if self.reconnecting and not self._available:
            return

        self._set(False)
        self._attempt = 0
        self.start()

    def start(self, delay: float = FIRST_ATTEMPT_DELAY) -> None:
        """Start a run of attempts, unless one is under way.

        The first attempt is made in ``delay`` seconds.
        """
        if self.reconnecting:
            return
        self._task = self._create_task(self._run(delay))

    async def stop(self) -> None:
        """Cancel the run under way, if any, and wait for it to end."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None

    def _set(self, available: bool) -> None:
        """Note whether the node answers; a change is logged once and passed on.

        Every answer from the node, not only the first after a loss, clears
        the backoff count: this is the one place it is reset.
        """
        if available:
            self._attempt = 0

        if self._available == available:
            return
        self._available = available

        if available:
            if self._loss_logged:
                _LOGGER.info("Device %s is back online", self._node_id)
                self._loss_logged = False
        else:
            _LOGGER.info("Device %s is unavailable", self._node_id)
            self._loss_logged = True
        self._on_change(available)

    async def _run(self, delay: float) -> bool:
        """Try to reach the node until it answers or the delays run out.

        One task for the whole run, waiting ``delay`` and then each of
        ``RECONNECT_DELAYS`` in turn. The next attempt cannot be left to a
        task of its own: started from inside this one, it would find this
        one still pending and not start.

        Returns:
            True if the node answers again.
        """
        try:
            while True:
                await asyncio.sleep(delay)
                if await self._attempt_once():
                    return True
                if self._attempt >= len(RECONNECT_DELAYS):
                    self._attempt = 0
                    return False
                delay = RECONNECT_DELAYS[self._attempt]
                self._attempt += 1
        finally:
            # Unless stop() or a later run has already replaced it.
            if self._task is asyncio.current_task():
                self._task = None

    async def _attempt_once(self) -> bool:
        """Make one attempt to reach the node; a failure is logged, not raised.

        Returns:
            True if it never really left, or it was reached: the session is
            alive, or the node answered mDNS and accepted a fresh one.
        """
        if self._available:
            return True
        try:
            if await self._api.reconnect(self._node_id):
                self._set(True)
                self._on_reconnected()
                return True
        except DeviceConnectionError as err:
            _LOGGER.debug("Reconnection attempt for %s failed: %s", self._node_id, err)
        # One bad attempt must not end the retries.
        except Exception:  # pylint: disable=broad-exception-caught
            _LOGGER.exception(
                "Unexpected error during reconnection for %s", self._node_id
            )
        return False
