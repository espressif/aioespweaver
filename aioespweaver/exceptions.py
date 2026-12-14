# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""What the package raises about a device.

Most calls answer rather than raise: a node that could not be reached is a
``False``, a ``None`` or a :class:`~.managers.property_manager.WriteOutcome`.
What still gets out of a call that talks to a device leaves as
:class:`DeviceConnectionError`, so an application has one exception to catch
and needs to know nothing of the sockets, the protocol messages or the
cryptography underneath.
"""

from collections.abc import Callable, Coroutine
import functools
from typing import Any


class ESPWeaverError(Exception):
    """Base of every exception this package raises about a device."""


class DeviceConnectionError(ESPWeaverError):
    """A device could not be reached, or the exchange with it failed."""


class NodeNotReadyError(DeviceConnectionError):
    """A node could not be opened: there is nothing to build its entities from.

    Either it did not answer (``answered`` is False), or it answered
    without saying what it is made of. ``host`` and ``port`` are where it
    was last asked.
    """

    def __init__(self, node_id: str, host: str, port: int, *, answered: bool) -> None:
        """Say which node, where it was asked, and whether it answered."""
        super().__init__(
            f"Node {node_id} at {host}:{port} "
            + ("did not say what it is made of" if answered else "did not answer")
        )
        self.node_id = node_id
        self.host = host
        self.port = port
        self.answered = answered


def raises_connection_error[**P, T](
    method: Callable[P, Coroutine[Any, Any, T]],
) -> Callable[P, Coroutine[Any, Any, T]]:
    """Have what escapes a coroutine that talks to a device leave as ours.

    ``OSError`` is the network's and ``RuntimeError`` the transport's and the
    session's; a cancellation passes through untouched.
    """

    @functools.wraps(method)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await method(*args, **kwargs)
        except (OSError, RuntimeError) as err:
            raise DeviceConnectionError(str(err) or type(err).__name__) from err

    return wrapper
