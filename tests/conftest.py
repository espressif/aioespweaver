# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Fixtures shared by the tests."""

from unittest.mock import MagicMock

import pytest

from aioespweaver.once import forget_said


@pytest.fixture(autouse=True)
def _every_warning_may_be_said_again() -> None:
    """Forget what the log has said, so no test inherits another's silence.

    Warnings about a profile and firmware disagreeing are said once per
    process; a test asserting one would otherwise fail whenever an earlier
    test had provoked the same one.
    """
    forget_said()


@pytest.fixture
def mock_registry() -> MagicMock:
    """Create mock device registry."""
    return MagicMock()
