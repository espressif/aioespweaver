# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Asynchronous client for ESP devices over ESP Local Control.

Two parts, independent of each other:

* The device session layer - ``client``, ``managers``, ``discovery``,
  ``parsers``, ``local_ctrl`` - finds nodes over mDNS, opens an encrypted
  ESP Local Control session to each, reads and writes their parameters and
  keeps track of which of them answer. What it needs of the application
  running it is the ``IotHost`` protocol in ``host``; what it raises is in
  ``exceptions``.
* ``profiles`` reads device profiles, the YAML documents that say which
  entities a node's devices and parameters become, and resolves a node's
  report against one.

What an application needs of each part is importable from the package
(``aioespweaver``, ``aioespweaver.profiles``); the modules underneath are the
library's own and may move.
"""

from .client.device_api import ESPWeaverApi
from .client.node_reader import read_node
from .client.security_validator import ESPSecurityManager
from .discovered_device import DiscoveredDevice
from .discovery import async_discover_devices
from .exceptions import DeviceConnectionError, ESPWeaverError, NodeNotReadyError
from .host import IotHost, ResolvedBinding
from .identity import entity_unique_id
from .managers.property_manager import WriteOutcome
from .parsers.property_parser import model_id_from_config, node_name
from .polling import LocalPoller
from .reconnect import ReconnectLogic
from .specs.protocols import (
    PROTOCOL_CLASSIC,
    PROTOCOL_NEO,
    LocalProtocol,
    protocol_for_key,
)

__all__ = [
    "PROTOCOL_CLASSIC",
    "PROTOCOL_NEO",
    "DeviceConnectionError",
    "DiscoveredDevice",
    "ESPSecurityManager",
    "ESPWeaverApi",
    "ESPWeaverError",
    "IotHost",
    "LocalPoller",
    "LocalProtocol",
    "NodeNotReadyError",
    "ReconnectLogic",
    "ResolvedBinding",
    "WriteOutcome",
    "async_discover_devices",
    "entity_unique_id",
    "model_id_from_config",
    "node_name",
    "protocol_for_key",
    "read_node",
]
