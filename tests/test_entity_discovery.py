# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test the entity_discovery module."""

import json
from typing import Any
from unittest.mock import MagicMock

import pytest

from aioespweaver.managers.entity_discovery import (
    BindingResolver,
    DeviceDiscoveryManager,
)
from aioespweaver.profiles.binding import EntityBinding
from aioespweaver.profiles.registry import ProfileRegistry
from aioespweaver.profiles.resolver import resolve_bindings
from aioespweaver.profiles.schema import DeviceProfile
from tests.fakes import FakeHost, no_bindings


def _resolver(registry: ProfileRegistry) -> BindingResolver:
    """Return the resolver the integration injects, backed by one registry."""

    async def resolve(
        node_id: str,
        raw_config: dict[str, Any],
        raw_params: dict[str, Any],
    ) -> list[EntityBinding]:
        return resolve_bindings(node_id, raw_config, raw_params, registry)

    return resolve


@pytest.fixture
def mock_host() -> FakeHost:
    """A host that records every binding the manager announces."""
    return FakeHost()


class TestDeviceDiscoveryManagerInit:
    """Test DeviceDiscoveryManager initialization."""

    def test_init(self, mock_host: FakeHost, mock_registry: MagicMock) -> None:
        """Test basic initialization."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        assert manager.host is mock_host
        assert manager.registry == mock_registry


class TestDeviceDiscoveryManagerParseAndDiscover:
    """Test DeviceDiscoveryManager.parse_and_discover_entities method."""

    @pytest.fixture
    def mock_registry(self) -> MagicMock:
        """Create mock device registry with device lookup support."""
        registry = MagicMock()
        registry.get_device.return_value = MagicMock()
        return registry

    @pytest.mark.asyncio
    async def test_parse_and_discover_no_properties(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test with no properties."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        await manager.parse_and_discover_entities("node123", None)

        # Should not fire any events
        assert mock_host.discovered == []

    @pytest.mark.asyncio
    async def test_parse_and_discover_empty_properties(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test with empty properties list."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        await manager.parse_and_discover_entities("node123", [])

        assert mock_host.discovered == []

    @pytest.mark.asyncio
    async def test_parse_and_discover_with_config(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test with valid config property."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        config_data = {
            "node_id": "node123",
            "info": {"name": "Test Device", "fw_version": "1.0.0"},
            "devices": [
                {
                    "name": "Light",
                    "type": "esp.device.lightbulb",
                    "params": [{"name": "power", "properties": ["read", "write"]}],
                }
            ],
        }
        properties = [
            {
                "name": "config",
                "value": json.dumps(config_data).encode(),
            }
        ]

        await manager.parse_and_discover_entities("node123", properties)

        # Verify device registry was queried
        mock_registry.get_device.assert_called()

        # Verify device info was updated (if device exists)
        # The manager should attempt to get and update device info
        call_args = mock_registry.get_device.call_args
        assert call_args is not None
        assert call_args[0][0] == "node123"  # node_id passed correctly


class TestDeviceDiscoveryManagerParseAndDiscoverEdgeCases:
    """Test parse_and_discover_entities edge cases."""

    @pytest.fixture
    def mock_registry(self) -> MagicMock:
        """Create mock device registry returning None for device lookup."""
        registry = MagicMock()
        registry.get_device.return_value = None
        return registry

    @pytest.mark.asyncio
    async def test_parse_and_discover_json_decode_error(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test handling of JSONDecodeError."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)
        properties = [{"name": "config", "value": b"invalid json"}]

        # Should not raise
        await manager.parse_and_discover_entities("node123", properties)

        # Should not fire any events due to error
        assert mock_host.discovered == []

    @pytest.mark.asyncio
    async def test_parse_and_discover_no_config_property(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test handling when no config property found."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)
        properties = [{"name": "other", "value": b"{}"}]

        await manager.parse_and_discover_entities("node123", properties)

        assert mock_host.discovered == []

    @pytest.mark.asyncio
    async def test_parse_and_discover_updates_device_registry(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test device registry is updated with parsed config."""
        mock_device = MagicMock()
        mock_registry.get_device.return_value = mock_device

        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        config_data = {
            "node_id": "node123",
            "info": {"name": "Test Device", "fw_version": "1.0"},
            "devices": [],
        }
        properties = [{"name": "config", "value": json.dumps(config_data).encode()}]

        await manager.parse_and_discover_entities("node123", properties)

        # Device should be updated
        mock_registry.get_device.assert_called_with("node123")

    @pytest.mark.asyncio
    async def test_parse_and_discover_keeps_the_reported_config(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Test the unparsed config and params are kept for diagnostics."""
        mock_device = MagicMock()
        mock_registry.get_device.return_value = mock_device

        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        config_data = {
            "node_id": "node123",
            "info": {"name": "Test Device"},
            "devices": [
                {
                    "name": "Sensor",
                    "type": "esp.device.sensor",
                    "params": [{"name": "Ambient Temperature"}],
                }
            ],
        }
        params_data = {"Sensor": {"Ambient Temperature": 23.5}}
        properties = [
            {"name": "config", "value": json.dumps(config_data).encode()},
            {"name": "params", "value": json.dumps(params_data).encode()},
        ]

        await manager.parse_and_discover_entities("node123", properties)

        # Stored verbatim: the profile resolver matches on these exact strings.
        assert mock_device.raw_config == config_data
        assert mock_device.raw_params == params_data


class TestBindingDiscovery:
    """Test the profile-driven half of discovery."""

    @staticmethod
    def _registry() -> ProfileRegistry:
        """Build a registry with one switchable device type."""
        registry = ProfileRegistry()
        registry.add_profiles(
            source="test.yaml",
            devices=[
                DeviceProfile.from_dict(
                    {
                        "type": "esp.device.switch",
                        "entities": [
                            {
                                "platform": "switch",
                                "name": "Switch",
                                "key": "power",
                                "attributes": {
                                    "state": {
                                        "param": "Power",
                                        "data_type": "bool",
                                        "properties": ["read", "write"],
                                    }
                                },
                            }
                        ],
                    },
                    "test.yaml",
                )
            ],
            services=[],
        )
        return registry

    @staticmethod
    def _properties() -> list[dict]:
        """Return a node report for one switch device."""
        config_data = {
            "node_id": "node123",
            "info": {"name": "Test Device"},
            "devices": [
                {
                    "name": "Switch",
                    "type": "esp.device.switch",
                    "params": [{"name": "Power"}],
                }
            ],
        }
        return [
            {"name": "config", "value": json.dumps(config_data).encode()},
            {
                "name": "params",
                "value": json.dumps({"Switch": {"Power": True}}).encode(),
            },
        ]

    @pytest.mark.asyncio
    async def test_announces_each_resolved_binding(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """Every binding is fired with the report the device already sent."""
        mock_device = MagicMock()
        mock_registry.get_device.return_value = mock_device
        manager = DeviceDiscoveryManager(
            mock_host, mock_registry, _resolver(self._registry())
        )

        await manager.parse_and_discover_entities("node123", self._properties())

        fired = mock_host.discovered_for("node123")
        assert len(fired) == 1
        binding, initial_report = fired[0]
        assert binding.platform == "switch"
        assert binding.key == "power"
        assert initial_report == {"Power": True}

    @pytest.mark.asyncio
    async def test_a_broken_resolver_does_not_stop_discovery(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """A failing resolution costs the bindings, not the reported config."""
        mock_device = MagicMock()
        mock_registry.get_device.return_value = mock_device

        async def explode(
            node_id: str,
            raw_config: dict[str, Any],
            raw_params: dict[str, Any],
        ) -> list[EntityBinding]:
            raise TypeError("boom")

        manager = DeviceDiscoveryManager(mock_host, mock_registry, explode)

        await manager.parse_and_discover_entities("node123", self._properties())

        assert mock_device.raw_config != {}
        assert mock_host.discovered_for("node123") == []

    @pytest.mark.asyncio
    async def test_an_entity_the_node_no_longer_describes_is_dropped(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """The host forgets it, and the platform's copy under the key goes too."""
        mock_registry.get_device.return_value = MagicMock()
        mock_host.entities = {
            "node123": {("switch", "power"), ("sensor", "energy")},
            "other": {("sensor", "energy")},
        }
        manager = DeviceDiscoveryManager(
            mock_host, mock_registry, _resolver(self._registry())
        )

        await manager.parse_and_discover_entities("node123", self._properties())

        assert mock_host.pruned == [("sensor", "energy")]
        assert mock_host.removed == [("node123", "sensor", "energy")]
        assert mock_host.entities == {
            "node123": {("switch", "power")},
            "other": {("sensor", "energy")},
        }

    @pytest.mark.asyncio
    async def test_an_entity_kept_under_another_platform_is_dropped_from_the_old_one(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """A key that moved to another platform is matched on platform as well."""
        mock_registry.get_device.return_value = MagicMock()
        mock_host.entities = {"node123": {("light", "power")}}
        manager = DeviceDiscoveryManager(
            mock_host, mock_registry, _resolver(self._registry())
        )

        await manager.parse_and_discover_entities("node123", self._properties())

        assert mock_host.removed == [("node123", "light", "power")]

    @pytest.mark.asyncio
    async def test_a_node_that_resolved_nothing_drops_nothing(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """No bindings is far more often an odd answer than a node with no entities."""
        mock_registry.get_device.return_value = MagicMock()
        mock_host.entities = {"node123": {("switch", "power")}}
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        await manager.parse_and_discover_entities("node123", self._properties())

        assert mock_host.pruned == []
        assert mock_host.removed == []
        assert mock_host.entities == {"node123": {("switch", "power")}}


class TestAdoptReport:
    """A node's config and params handed over already parsed."""

    @pytest.fixture
    def mock_registry(self) -> MagicMock:
        """Create mock device registry with device lookup support."""
        registry = MagicMock()
        registry.get_device.return_value = MagicMock()
        return registry

    @staticmethod
    def _node_config() -> dict:
        """Return a node config with one switch."""
        return {
            "node_id": "node123",
            "info": {"name": "Test Device"},
            "devices": [
                {
                    "name": "Switch",
                    "type": "esp.device.switch",
                    "params": [{"name": "Power"}],
                }
            ],
        }

    @pytest.mark.asyncio
    async def test_a_parsed_report_resolves_the_same_profiles(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """A report resolves against the profile however it was obtained."""
        manager = DeviceDiscoveryManager(
            mock_host,
            mock_registry,
            _resolver(TestBindingDiscovery._registry()),
        )

        await manager.adopt_report(
            "node123", self._node_config(), {"Switch": {"Power": True}}
        )

        fired = mock_host.discovered_for("node123")
        assert len(fired) == 1
        assert fired[0][0].key == "power"
        assert fired[0][1] == {"Power": True}

    @pytest.mark.asyncio
    async def test_an_empty_config_announces_nothing(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """A node that reported no devices has no entities."""
        manager = DeviceDiscoveryManager(mock_host, mock_registry, no_bindings)

        await manager.adopt_report("node123", {}, {})

        assert mock_host.discovered == []

    @pytest.mark.asyncio
    async def test_a_node_with_no_parameters_yet_still_gets_its_entities(
        self, mock_host: FakeHost, mock_registry: MagicMock
    ) -> None:
        """What entities exist follows the config; values follow separately."""
        manager = DeviceDiscoveryManager(
            mock_host,
            mock_registry,
            _resolver(TestBindingDiscovery._registry()),
        )

        await manager.adopt_report("node123", self._node_config(), {})

        fired = mock_host.discovered_for("node123")
        assert len(fired) == 1
        assert fired[0][1] == {}


class TestRememberReport:
    """A report is kept as the node's latest values, and resolves nothing."""

    @staticmethod
    def _manager(host: FakeHost, device: MagicMock | None) -> DeviceDiscoveryManager:
        """Build a manager over a registry that knows one node, or none."""
        registry = MagicMock()
        registry.get_device.return_value = device
        return DeviceDiscoveryManager(host, registry, _resolver(ProfileRegistry()))

    def test_the_record_is_updated(self, mock_host: FakeHost) -> None:
        """Diagnostics and the options flow read the node's latest values."""
        device = MagicMock()
        device.raw_params = {"Light": {"Brightness": 10}}
        manager = self._manager(mock_host, device)
        report = {"Light": {"Brightness": 80}}

        manager.remember_report("node123", report)

        assert device.raw_params == report
        assert mock_host.discovered == []

    def test_an_unknown_node_is_left_alone(self, mock_host: FakeHost) -> None:
        """A report can outlive the registry entry it belongs to."""
        manager = self._manager(mock_host, None)

        manager.remember_report("node123", {"Light": {"Brightness": 80}})

        assert mock_host.discovered == []
