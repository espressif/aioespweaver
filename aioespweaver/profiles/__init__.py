# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Device profiles: what a node's devices and parameters become.

A profile is a YAML document describing one product: which entities each of
its RainMaker devices and services is shown as, and which parameter drives
each attribute of them. ``schema`` validates a document and gives it its
content hash, ``product`` describes a product on offer, ``loader`` reads
the products under a directory and the service layer that ships in
``data/``, ``registry`` and ``resolver`` turn a node's report into bindings,
``binding`` is one entity's share of them, ``transform`` converts values in
both directions, ``fit`` says whether a device could be a product,
``selection`` is what a device is bound to and what follows from it,
``storable`` is a profile's content in the form JSON holds, ``kept`` the
content kept for the devices bound to it, and ``index`` reads and writes
the index of a profile repository.
"""

from .binding import EntityBinding, ParamBinding
from .fit import devices_for, misfit, reported_model
from .kept import KeptProfiles
from .loader import scan_directory
from .product import GROUP_NEO, SOURCE_BUILTIN, ProductCandidate
from .registry import ProfileRegistry
from .resolver import resolve_bindings
from .selection import DeviceIdentity, ProfileBinding, RegistryCache

__all__ = [
    "GROUP_NEO",
    "SOURCE_BUILTIN",
    "DeviceIdentity",
    "EntityBinding",
    "KeptProfiles",
    "ParamBinding",
    "ProductCandidate",
    "ProfileBinding",
    "ProfileRegistry",
    "RegistryCache",
    "devices_for",
    "misfit",
    "reported_model",
    "resolve_bindings",
    "scan_directory",
]
