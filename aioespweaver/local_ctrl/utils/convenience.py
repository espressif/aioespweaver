# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
#
"""Convenience functions for commonly used data type conversions.

This module provides helper functions for converting between
bytes, integers, and strings.
"""

__all__ = ["str_to_bytes"]


def str_to_bytes(s: str) -> bytes:
    """Convert string to bytes using latin-1 encoding.

    Example: 'deadbeef' -> b'deadbeef'

    Args:
        s: String to convert.

    Returns:
        Bytes representation.
    """
    return bytes(s, encoding="latin-1")
