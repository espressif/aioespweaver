# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test what one poll of a node consists of."""

import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aioespweaver.client.device_api import ESPWeaverApi
from aioespweaver.exceptions import DeviceConnectionError
from aioespweaver.polling import LocalPoller

TEST_NODE_ID = "test_node"


@pytest.fixture
def mock_esp_api() -> MagicMock:
    """An API whose every call is recorded and none reaches a device."""
    return MagicMock(spec=ESPWeaverApi)


@pytest.fixture
def local(mock_esp_api: MagicMock) -> LocalPoller:
    """A poller for the test node over local control."""
    return LocalPoller(mock_esp_api, TEST_NODE_ID)


class TestLocalDiscovery:
    """Reading again what a node is made of."""

    @pytest.mark.parametrize("properties", [None, []])
    async def test_a_node_that_did_not_answer_is_not_discovered(
        self, local: LocalPoller, mock_esp_api: MagicMock, properties: list | None
    ) -> None:
        """Nothing read means nothing to discover from."""
        mock_esp_api.read_properties = AsyncMock(return_value=properties)

        await local.discover()

        mock_esp_api.parse_and_discover_entities.assert_not_called()

    async def test_what_was_read_is_discovered_from(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """A successful read is handed to discovery."""
        mock_esp_api.read_properties = AsyncMock(return_value=[{"name": "test"}])

        await local.discover()

        mock_esp_api.parse_and_discover_entities.assert_called_once_with(
            TEST_NODE_ID, [{"name": "test"}]
        )


class TestRediscovery:
    """Reading the structure again on an entity's account, not too often."""

    async def test_the_first_request_reads_the_node(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """A write found nothing to address, so the node is asked what it has."""
        mock_esp_api.read_properties = AsyncMock(return_value=[{"name": "config"}])

        await local.rediscover()

        mock_esp_api.parse_and_discover_entities.assert_awaited_once()

    async def test_a_row_of_requests_costs_one_read(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """Within a minute the structure is not read again; after it, it is."""
        mock_esp_api.read_properties = AsyncMock(return_value=[{"name": "config"}])

        with patch(
            "aioespweaver.polling.time.monotonic",
            side_effect=[1000.0, 1030.0, 1061.0],
        ):
            await local.rediscover()
            await local.rediscover()
            assert mock_esp_api.read_properties.await_count == 1

            await local.rediscover()

        assert mock_esp_api.read_properties.await_count == 2


class TestLocalPoll:
    """Reading a local node's parameters back, poll after poll."""

    async def test_a_report_is_published(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """The read goes out by the one route every report takes."""
        params = {"Light": {"Power": True}}
        mock_esp_api.read_properties = AsyncMock(return_value=[])

        with patch(
            "aioespweaver.polling.get_raw_params",
            return_value=params,
        ):
            assert await local.poll() is True

        mock_esp_api.publish_params.assert_awaited_once_with(TEST_NODE_ID, params)

    async def test_a_poll_that_read_nothing_publishes_nothing(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """An empty answer is still an answer, but there is nothing to act on."""
        mock_esp_api.read_properties = AsyncMock(return_value=[])

        assert await local.poll() is True

        mock_esp_api.publish_params.assert_not_awaited()

    async def test_params_that_are_not_json_are_warned_about_once(
        self,
        local: LocalPoller,
        mock_esp_api: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Firmware does not escape a quote in a string; the reason has to be visible."""
        spoiled = b'{"Speaker": {"Media Title": "The "Best" Of", "Volume": 5}}'
        mock_esp_api.read_properties = AsyncMock(
            return_value=[{"name": "params", "value": spoiled}]
        )

        with caplog.at_level(logging.WARNING):
            assert await local.poll() is True
            assert await local.poll() is True

        mock_esp_api.publish_params.assert_not_awaited()
        (record,) = caplog.records
        assert TEST_NODE_ID in record.getMessage()
        assert "not valid JSON" in record.getMessage()
        assert 'The "Best" Of' in record.getMessage()

    async def test_the_warning_is_not_repeated_while_other_values_change(
        self,
        local: LocalPoller,
        mock_esp_api: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A value beside the fault changes on each read; the fault is one fault."""

        def spoiled(volume: int) -> list[dict[str, Any]]:
            text = (
                f'{{"Speaker": {{"Media Title": "The "Best" Of", "Volume": {volume}}}}}'
            )
            return [{"name": "params", "value": text.encode()}]

        healthy = [{"name": "params", "value": b'{"Speaker": {"Volume": 7}}'}]
        mock_esp_api.read_properties = AsyncMock(
            side_effect=[spoiled(5), spoiled(6), healthy, spoiled(8)]
        )

        with caplog.at_level(logging.WARNING):
            for _ in range(4):
                assert await local.poll() is True

        # Once when it started, and once more after it had gone away.
        assert len(caplog.records) == 2
        mock_esp_api.publish_params.assert_awaited_once()

    async def test_a_node_that_could_not_be_asked_says_so(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """The session can be gone by the time the poll runs; the poll answers False."""
        mock_esp_api.read_properties = AsyncMock(return_value=None)

        assert await local.poll() is False
        mock_esp_api.publish_params.assert_not_awaited()

    async def test_the_version_in_the_read_is_taken(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """The config comes back with every read, so an OTA is noticed."""
        mock_esp_api.read_properties = AsyncMock(return_value=[])

        with patch(
            "aioespweaver.polling.firmware_version_from_properties",
            return_value="2.0.0",
        ):
            await local.poll()

        mock_esp_api.set_firmware_version.assert_called_once_with(TEST_NODE_ID, "2.0.0")

    async def test_reachability_is_the_session(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """A local node is reachable while the API holds a live session to it."""
        mock_esp_api.is_device_available_async = AsyncMock(return_value=False)

        assert await local.is_reachable() is False

    async def test_a_read_that_raised_is_the_caller_s_to_handle(
        self, local: LocalPoller, mock_esp_api: MagicMock
    ) -> None:
        """What a failure means is the application's to say, not the poll's."""
        mock_esp_api.read_properties = AsyncMock(
            side_effect=DeviceConnectionError("gone")
        )

        with pytest.raises(DeviceConnectionError):
            await local.poll()

        mock_esp_api.publish_params.assert_not_awaited()
