# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""How an entity is identified: built in one place so nothing drifts."""


def entity_unique_id(node_id: str, key: str) -> str:
    """Return the unique_id of one of a node's entities.

    ``key`` is the entity's key in the product profile. The result is what
    installations have stored, so the format is frozen.
    """
    return f"{node_id}_{key}"
