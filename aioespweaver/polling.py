# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""What one poll of a node consists of.

The application decides *when* to poll and what a failure means; what is read
from the node, and how, is here.
"""

import logging
import time
from typing import TYPE_CHECKING, Final

from .parsers.property_parser import (
    firmware_version_from_properties,
    get_raw_params,
    params_fault,
)

if TYPE_CHECKING:
    from .client.device_api import ESPWeaverApi

_LOGGER = logging.getLogger(__name__)

# How often, at most, a write that found no parameter to address has the
# node's structure read again.
REDISCOVERY_MIN_INTERVAL_SECONDS: Final = 60


class LocalPoller:
    """Polls a node over ESP Local Control."""

    def __init__(self, api: ESPWeaverApi, node_id: str) -> None:
        """Bind to one node."""
        self._api = api
        self._node_id = node_id
        # Whether the last read came back as JSON that could not be parsed.
        self._params_spoiled = False
        # When the node's structure was last read again on an entity's
        # account (``time.monotonic``), or None if it never was.
        self._last_rediscovery: float | None = None

    async def is_reachable(self) -> bool:
        """A local node is reachable while its session is up."""
        return await self._api.is_device_available_async(self._node_id)

    async def discover(self) -> None:
        """Read what the node is made of again and rebuild its entities from it."""
        properties = await self._api.read_properties(self._node_id)
        if not properties:
            return

        await self._api.parse_and_discover_entities(self._node_id, properties)

    async def rediscover(self) -> None:
        """Read what the node is made of again, after a write found nothing to address.

        An entity whose parameter the node did not report is one the
        firmware has changed under the profile - after an OTA, say. Reading
        the node again rebuilds its entities from what it reports now; at
        most once a minute, so that a row of refused writes costs one read.
        """
        now = time.monotonic()
        if (
            self._last_rediscovery is not None
            and now - self._last_rediscovery < REDISCOVERY_MIN_INTERVAL_SECONDS
        ):
            return
        self._last_rediscovery = now

        _LOGGER.debug("Reading the structure of %s again", self._node_id)
        await self.discover()

    async def poll(self) -> bool:
        """Read the device's parameters and fire update events.

        RainMaker firmware only answers reads over local control; it does not
        push its updates.

        Returns:
            False if the node could not be asked, so it stops counting as available.
        """
        properties = await self._api.read_properties(self._node_id)
        if properties is None:
            return False

        # The read carries the config too; taking the version from it is how
        # an OTA is noticed.
        if version := firmware_version_from_properties(properties):
            self._api.set_firmware_version(self._node_id, version)

        params = get_raw_params(properties)
        if not params:
            if fault := params_fault(properties):
                # Warn once: the fault stays until the offending value changes.
                if not self._params_spoiled:
                    self._params_spoiled = True
                    _LOGGER.warning(
                        "Device %s sent parameters that are not valid JSON "
                        "(%s), so its entities keep the values they had. Its "
                        "firmware has to escape a double quote or backslash "
                        "inside a string",
                        self._node_id,
                        fault,
                    )
            else:
                _LOGGER.debug("No params read back from local device %s", self._node_id)
            return True

        self._params_spoiled = False
        await self._api.publish_params(self._node_id, params)
        return True
