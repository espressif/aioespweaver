# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test the ESP-Weaver connection manager module."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aioespweaver.client.client import ESPLocalCtrlClient
from aioespweaver.managers.connection_manager import ConnectionManager
from aioespweaver.managers.device_registry import DeviceRegistry
from tests.fakes import ConnectionLog


@pytest.fixture
def registry() -> DeviceRegistry:
    """Create a DeviceRegistry instance."""
    return DeviceRegistry()


@pytest.fixture
def manager(registry: DeviceRegistry) -> ConnectionManager:
    """Create a ConnectionManager instance."""
    return ConnectionManager(registry=registry)


@pytest.fixture
def connections(manager: ConnectionManager) -> ConnectionLog:
    """What the listeners of ``test_node`` hear."""
    log = ConnectionLog()
    log.watch(manager.listen, "test_node")
    return log


class TestConnectionManagerInit:
    """Test ConnectionManager initialization."""

    def test_basic_initialization(
        self,
    ) -> None:
        """Test basic connection manager initialization."""
        registry = DeviceRegistry()

        manager = ConnectionManager(
            registry=registry,
        )

        assert manager.registry == registry

    def test_initialization_with_callbacks(
        self,
    ) -> None:
        """Test initialization with callback functions."""
        registry = DeviceRegistry()

        def message_handler_factory(node_id):
            return MagicMock()

        def on_properties(node_id, properties):
            pass

        manager = ConnectionManager(
            registry=registry,
            message_handler_factory=message_handler_factory,
            on_properties=on_properties,
        )

        assert manager._message_handler_factory == message_handler_factory
        assert manager._on_properties == on_properties


class TestConnectionManagerErrorHandling:
    """Test ConnectionManager error handling."""

    def test_on_connection_error_tells_the_listeners_of_that_node_only(
        self, manager: ConnectionManager, connections: ConnectionLog
    ) -> None:
        """A connection error reaches what listens to that node, and nothing else."""
        other = ConnectionLog()
        other.watch(manager.listen, "another_node")

        manager._on_connection_error("test_node")

        assert connections.lost == ["test_node"]
        assert other.lost == []

    def test_a_listener_that_stopped_hears_nothing(
        self, manager: ConnectionManager
    ) -> None:
        """The function ``listen`` returns ends the listening, and only that one."""
        stopped, kept = ConnectionLog(), ConnectionLog()
        stop = manager.listen(
            "test_node", made=lambda: None, lost=lambda: stopped.lost.append("x")
        )
        kept.watch(manager.listen, "test_node")

        stop()
        stop()
        manager._on_connection_error("test_node")

        assert stopped.lost == []
        assert kept.lost == ["test_node"]

    def test_a_listener_that_fails_does_not_stop_the_others(
        self, manager: ConnectionManager, caplog: pytest.LogCaptureFixture
    ) -> None:
        """What the application does in a listener must not break a session."""
        after = ConnectionLog()

        def broken() -> None:
            raise RuntimeError("the application failed")

        manager.listen("test_node", made=broken, lost=broken)
        after.watch(manager.listen, "test_node")

        manager._on_connection_error("test_node")

        assert after.lost == ["test_node"]
        assert "A listener of node test_node failed on connection lost" in caplog.text


class TestConnectionManagerSession:
    """Test ConnectionManager session management."""

    async def test_establish_session_with_existing_connected_client(
        self,
    ) -> None:
        """Test establishing session when client already connected."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        # Create mock client that is connected
        mock_client = MagicMock()
        mock_client.is_connected = AsyncMock(return_value=True)
        registry.set_client("test_node", mock_client)

        result = await manager._establish_session(
            node_id="test_node",
            ip="192.168.1.100",
            port=8080,
        )

        assert result is True

    async def test_establish_session_reconnects_disconnected_client(
        self,
    ) -> None:
        """Test establishing session reconnects disconnected client."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        # Create mock client that is disconnected
        mock_client = MagicMock()
        mock_client.is_connected = AsyncMock(return_value=False)
        mock_client.disconnect = AsyncMock()
        registry.set_client("test_node", mock_client)

        # Mock the client creation
        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient"
        ) as mock_client_class:
            # Use MagicMock for sync methods, configure async methods explicitly
            mock_new_client = MagicMock()
            mock_new_client.connect = AsyncMock(return_value=False)
            mock_new_client.disconnect = AsyncMock()
            mock_new_client.add_message_callback = MagicMock()
            mock_new_client.set_connection_error_callback = MagicMock()
            mock_client_class.return_value = mock_new_client

            result = await manager._establish_session(
                node_id="test_node",
                ip="192.168.1.100",
                port=8080,
            )

            # Old client should have been disconnected
            mock_client.disconnect.assert_awaited_once()
            # Connect returned False, so session establishment should fail
            assert result is False


class TestConnectionManagerDeviceRegistry:
    """Test ConnectionManager with DeviceRegistry."""

    def test_uses_registry_for_client_storage(
        self,
    ) -> None:
        """Test manager uses registry to store clients."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        # Register a device via registry
        registry.register_device("test_node", "192.168.1.100")

        # Verify device is accessible through registry
        device = registry.get_device("test_node")
        assert device is not None
        assert device.ip == "192.168.1.100"

        # Verify manager can access the same registry
        assert manager.registry is registry
        assert manager.registry.get_device("test_node") is device


class TestConnectionManagerConnectAndSync:
    """Test ConnectionManager connect_and_sync method."""

    async def test_connect_and_sync_already_connected(
        self,
        registry: DeviceRegistry,
    ) -> None:
        """Test connect_and_sync when already connected."""
        manager = ConnectionManager(
            registry=registry,
        )

        # Use MagicMock with spec to avoid side effects from real client constructor
        mock_client = MagicMock(spec=ESPLocalCtrlClient)
        mock_client.is_connected = AsyncMock(return_value=True)
        mock_client.get_property_values = AsyncMock(
            return_value=[{"name": "config", "value": b"{}"}]
        )
        registry.set_client("test_node", mock_client)

        success, properties = await manager.connect_and_sync(
            "test_node", "192.168.1.100", 8080
        )

        assert success is True
        assert properties is not None

    async def test_connect_and_sync_new_connection(
        self,
    ) -> None:
        """Test connect_and_sync with new connection."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        with (
            patch.object(
                manager,
                "_establish_session",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                manager,
                "_fetch_device_properties",
                new_callable=AsyncMock,
                return_value=[{"name": "config"}],
            ),
        ):
            success, _properties = await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080
            )

            assert success is True

    async def test_connect_and_sync_connection_failure(
        self,
    ) -> None:
        """Test connect_and_sync when connection fails."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        with patch.object(
            manager,
            "_establish_session",
            new_callable=AsyncMock,
            return_value=False,
        ):
            success, properties = await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080
            )

            assert success is False
            assert properties is None

    async def test_connect_and_sync_processes_properties(
        self,
    ) -> None:
        """Test connect_and_sync processes properties when requested."""
        registry = DeviceRegistry()

        on_properties = AsyncMock()
        properties = [{"name": "params", "value": b'{"power": true}'}]

        manager = ConnectionManager(
            registry=registry,
            on_properties=on_properties,
        )

        with (
            patch.object(
                manager,
                "_establish_session",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                manager,
                "_fetch_device_properties",
                new_callable=AsyncMock,
                return_value=properties,
            ),
        ):
            await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080, process_properties=True
            )

            on_properties.assert_awaited_once_with("test_node", properties)


class TestConnectionManagerFetchProperties:
    """Test ConnectionManager _fetch_device_properties method."""

    async def test_fetch_properties_no_client(
        self,
    ) -> None:
        """Test _fetch_device_properties returns None when no client."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        result = await manager._fetch_device_properties("test_node")
        assert result is None

    async def test_fetch_properties_success(
        self,
        registry: DeviceRegistry,
    ) -> None:
        """Test _fetch_device_properties returns properties."""
        manager = ConnectionManager(
            registry=registry,
        )

        # Use MagicMock with spec to avoid side effects from real client constructor
        mock_client = MagicMock(spec=ESPLocalCtrlClient)
        mock_client.get_property_values = AsyncMock(
            return_value=[{"name": "config", "value": b"{}"}]
        )

        registry.set_client("test_node", mock_client)

        result = await manager._fetch_device_properties("test_node")
        assert result is not None

    async def test_fetch_properties_passes_an_unanswered_read_through(
        self,
        registry: DeviceRegistry,
    ) -> None:
        """The client answers None for a node it could not ask; so does the fetch."""
        manager = ConnectionManager(
            registry=registry,
        )

        mock_client = MagicMock(spec=ESPLocalCtrlClient)
        mock_client.get_property_values = AsyncMock(return_value=None)
        registry.set_client("test_node", mock_client)

        result = await manager._fetch_device_properties("test_node")
        assert result is None


class TestConnectionManagerProcessProperties:
    """Test what connect_and_sync does with the properties it reads back."""

    async def test_process_properties_no_callbacks(
        self,
    ) -> None:
        """A manager nobody wired up still connects and reads; it just tells no one."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )
        properties = [{"name": "params", "value": b"{}"}]

        with (
            patch.object(
                manager,
                "_establish_session",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                manager,
                "_fetch_device_properties",
                new_callable=AsyncMock,
                return_value=properties,
            ),
        ):
            result = await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080, process_properties=True
            )

        assert result == (True, properties)

    async def test_nothing_fetched_reaches_nobody(
        self,
    ) -> None:
        """A read that came back empty is not handed on as a report."""
        registry = DeviceRegistry()
        on_properties = MagicMock()

        manager = ConnectionManager(
            registry=registry,
            on_properties=on_properties,
        )

        with (
            patch.object(
                manager,
                "_establish_session",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                manager,
                "_fetch_device_properties",
                new_callable=AsyncMock,
                return_value=None,
            ),
        ):
            result = await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080, process_properties=True
            )

        assert result == (True, None)
        on_properties.assert_not_called()


class TestConnectionManagerDisconnect:
    """Test ConnectionManager disconnect methods."""

    async def test_disconnect_device_no_client(
        self,
    ) -> None:
        """Test disconnect_device when no client exists."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        # Should not raise
        await manager.disconnect_device("test_node")

    async def test_disconnect_device_success(
        self,
    ) -> None:
        """Test disconnect_device success."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        mock_client = MagicMock()
        mock_client.disconnect = AsyncMock()
        registry.set_client("test_node", mock_client)

        await manager.disconnect_device("test_node")

        mock_client.disconnect.assert_awaited_once()

    async def test_disconnect_device_handles_error(
        self,
    ) -> None:
        """Test disconnect_device handles errors gracefully."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        mock_client = MagicMock()
        mock_client.disconnect = AsyncMock(side_effect=OSError())
        registry.set_client("test_node", mock_client)

        # Should not raise
        await manager.disconnect_device("test_node")

    async def test_disconnect_all(
        self,
    ) -> None:
        """Test disconnect_all disconnects all clients."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        mock_client1 = MagicMock()
        mock_client1.disconnect = AsyncMock()
        mock_client2 = MagicMock()
        mock_client2.disconnect = AsyncMock()

        registry.set_client("node1", mock_client1)
        registry.set_client("node2", mock_client2)

        await manager.disconnect_all()

        mock_client1.disconnect.assert_awaited_once()
        mock_client2.disconnect.assert_awaited_once()


class TestConnectionManagerConfigHelpers:
    """Test ConnectionManager configuration helper methods."""

    def test_get_device_config_found(
        self,
    ) -> None:
        """Test _get_device_config returns config when found."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
            device_auth=lambda node_id: (
                ("secret_pop", 0) if node_id == "test_node" else ("", 1)
            ),
        )

        pop, security_version = manager._get_device_config("test_node")
        assert pop == "secret_pop"
        assert security_version == 0

    def test_get_device_config_not_found(
        self,
    ) -> None:
        """Test _get_device_config returns defaults when not found."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        pop, security_version = manager._get_device_config("test_node")
        assert pop == ""
        assert security_version == 1

    def test_get_device_config_partial(
        self,
    ) -> None:
        """Test _get_device_config returns defaults for missing fields."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
            device_auth=lambda node_id: ("", 1) if node_id == "test_node" else ("x", 0),
        )

        pop, security_version = manager._get_device_config("test_node")
        assert pop == ""
        assert security_version == 1


class TestConnectionManagerEstablishSession:
    """Test ConnectionManager _establish_session method."""

    async def test_establish_session_connect_failure(
        self,
    ) -> None:
        """Test _establish_session when client connect fails."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient"
        ) as mock_class:
            mock_client = AsyncMock()
            mock_client.connect = AsyncMock(return_value=False)
            mock_client.disconnect = AsyncMock()
            mock_client.add_message_callback = MagicMock()
            mock_client.set_connection_error_callback = MagicMock()
            mock_class.return_value = mock_client

            result = await manager._establish_session(
                "test_node", "192.168.1.100", 8080
            )

            assert result is False
            mock_client.disconnect.assert_awaited_once()

    async def test_establish_session_success_with_callbacks(
        self,
    ) -> None:
        """Test _establish_session success with message handler."""
        registry = DeviceRegistry()

        message_handler = MagicMock()
        message_handler_factory = MagicMock(return_value=message_handler)

        manager = ConnectionManager(
            registry=registry,
            message_handler_factory=message_handler_factory,
        )

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient"
        ) as mock_class:
            mock_client = AsyncMock()
            mock_client.connect = AsyncMock(return_value=True)
            mock_client.add_message_callback = MagicMock()
            mock_client.set_connection_error_callback = MagicMock()
            mock_class.return_value = mock_client

            result = await manager._establish_session(
                "test_node", "192.168.1.100", 8080
            )

            assert result is True
            mock_client.add_message_callback.assert_called_once_with(message_handler)

    async def test_establish_session_existing_client_disconnect_error(
        self,
    ) -> None:
        """Test _establish_session handles disconnect error for existing client."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        # Create mock existing client that is disconnected and fails on disconnect
        mock_existing_client = MagicMock()
        mock_existing_client.is_connected = AsyncMock(return_value=False)
        mock_existing_client.disconnect = AsyncMock(
            side_effect=OSError("Disconnect failed")
        )
        registry.set_client("test_node", mock_existing_client)

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient"
        ) as mock_class:
            mock_new_client = MagicMock()
            mock_new_client.connect = AsyncMock(return_value=True)
            mock_new_client.add_message_callback = MagicMock()
            mock_new_client.set_connection_error_callback = MagicMock()
            mock_class.return_value = mock_new_client

            result = await manager._establish_session(
                "test_node", "192.168.1.100", 8080
            )

            mock_existing_client.disconnect.assert_awaited_once()
            assert result is True

    async def test_establish_session_existing_client_disconnect_runtime_error(
        self,
    ) -> None:
        """Test _establish_session handles RuntimeError on disconnect."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        mock_existing_client = MagicMock()
        mock_existing_client.is_connected = AsyncMock(return_value=False)
        mock_existing_client.disconnect = AsyncMock(
            side_effect=RuntimeError("Client in invalid state")
        )
        registry.set_client("test_node", mock_existing_client)

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient"
        ) as mock_class:
            mock_new_client = MagicMock()
            mock_new_client.connect = AsyncMock(return_value=True)
            mock_new_client.add_message_callback = MagicMock()
            mock_new_client.set_connection_error_callback = MagicMock()
            mock_class.return_value = mock_new_client

            result = await manager._establish_session(
                "test_node", "192.168.1.100", 8080
            )

            mock_existing_client.disconnect.assert_awaited_once()
            assert result is True


class TestConnectionManagerConnectAndSyncSkipProcessing:
    """Test ConnectionManager connect_and_sync with process_properties=False."""

    async def test_connect_and_sync_skip_processing_already_connected(
        self,
    ) -> None:
        """Test connect_and_sync with process_properties=False when already connected."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        mock_client = MagicMock(spec=ESPLocalCtrlClient)
        mock_client.is_connected = AsyncMock(return_value=True)
        registry.set_client("test_node", mock_client)

        success, properties = await manager.connect_and_sync(
            "test_node",
            "192.168.1.100",
            8080,
            process_properties=False,
        )

        assert success is True
        assert properties is None

    async def test_connect_and_sync_skip_processing_new_connection(
        self,
    ) -> None:
        """Test connect_and_sync with process_properties=False for new connection."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        with patch.object(
            manager,
            "_establish_session",
            new_callable=AsyncMock,
            return_value=True,
        ):
            success, properties = await manager.connect_and_sync(
                "test_node",
                "192.168.1.100",
                8080,
                process_properties=False,
            )

            assert success is True
            assert properties is None

    async def test_connect_and_sync_no_properties_fetched(
        self,
    ) -> None:
        """Test connect_and_sync when no properties are fetched (logs warning)."""
        registry = DeviceRegistry()
        manager = ConnectionManager(
            registry=registry,
        )

        with (
            patch.object(
                manager,
                "_establish_session",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                manager,
                "_fetch_device_properties",
                new_callable=AsyncMock,
                return_value=None,  # No properties fetched
            ),
        ):
            success, properties = await manager.connect_and_sync(
                "test_node",
                "192.168.1.100",
                8080,
                process_properties=True,
            )

            assert success is True
            assert properties is None


def _client(*, connects: bool = True) -> MagicMock:
    """Return a client as the manager builds one, answering as told."""
    client = MagicMock()
    client.connect = AsyncMock(return_value=connects)
    client.disconnect = AsyncMock()
    client.is_connected = AsyncMock(return_value=connects)
    client.get_property_values = AsyncMock(return_value=[{"name": "params"}])
    return client


class TestConnectionManagerSessionBookkeeping:
    """Who is told, and what is recorded, when a session comes up."""

    async def test_a_new_session_is_recorded_and_the_listeners_told(
        self,
        registry: DeviceRegistry,
        manager: ConnectionManager,
        connections: ConnectionLog,
    ) -> None:
        """Whoever asked for the session, the node counts as answering after it."""
        device = registry.register_device("test_node", "192.168.1.100", 8080)
        assert device.registered is False

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient",
            return_value=_client(),
        ):
            assert await manager._establish_session("test_node", "192.168.1.100", 8080)

        assert device.registered is True
        assert device.last_success is not None
        assert connections.made == ["test_node"]

    async def test_the_record_is_current_when_the_listeners_are_told(
        self, registry: DeviceRegistry, manager: ConnectionManager
    ) -> None:
        """A listener may ask about the node from inside the notification."""
        device = registry.register_device("test_node", "192.168.1.100", 8080)
        seen: list[bool] = []
        manager.listen(
            "test_node",
            made=lambda: seen.append(device.registered),
            lost=lambda: None,
        )

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient",
            return_value=_client(),
        ):
            await manager._establish_session("test_node", "192.168.1.100", 8080)

        assert seen == [True]

    async def test_a_session_already_up_is_recorded_without_telling_the_listeners(
        self,
        registry: DeviceRegistry,
        manager: ConnectionManager,
        connections: ConnectionLog,
    ) -> None:
        """Nothing was opened, so nothing is announced; the record is still put right."""
        device = registry.register_device("test_node", "192.168.1.100", 8080)
        registry.set_client("test_node", _client())

        assert await manager._establish_session("test_node", "192.168.1.100", 8080)

        assert device.registered is True
        assert connections.made == []

    async def test_a_refused_session_changes_nothing(
        self,
        registry: DeviceRegistry,
        manager: ConnectionManager,
        connections: ConnectionLog,
    ) -> None:
        """A device that did not accept the session is not counted as answering."""
        device = registry.register_device("test_node", "192.168.1.100", 8080)

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient",
            return_value=_client(connects=False),
        ):
            assert not await manager._establish_session(
                "test_node", "192.168.1.100", 8080
            )

        assert device.registered is False
        assert device.last_success is None
        assert connections.made == []

    async def test_a_node_the_registry_does_not_hold_is_still_announced(
        self, manager: ConnectionManager, connections: ConnectionLog
    ) -> None:
        """A config flow connects before anything is registered."""
        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient",
            return_value=_client(),
        ):
            assert await manager._establish_session("test_node", "192.168.1.100", 8080)

        assert connections.made == ["test_node"]

    async def test_the_listeners_are_told_before_the_state_is_read_back(
        self, registry: DeviceRegistry
    ) -> None:
        """Entities are told the node is back before they are handed its state."""
        order: list[str] = []

        async def on_properties(node_id: str, properties: list) -> None:
            order.append("properties")

        manager = ConnectionManager(registry=registry, on_properties=on_properties)
        manager.listen(
            "test_node", made=lambda: order.append("made"), lost=lambda: None
        )
        registry.register_device("test_node", "192.168.1.100", 8080)

        with patch(
            "aioespweaver.managers.connection_manager.ESPLocalCtrlClient",
            return_value=_client(),
        ):
            success, _ = await manager.connect_and_sync(
                "test_node", "192.168.1.100", 8080
            )

        assert success is True
        assert order == ["made", "properties"]
