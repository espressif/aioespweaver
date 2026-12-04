# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""The local control messages, generated from ``proto/``.

``local_ctrl_pb2`` is ESP Local Control, ``rmaker_local_ctrl_pb2`` the local
control of RainMaker Neo. The protocomm messages of the session handshake are
esp-rainmaker-cli's (``rmaker_tools.rmaker_prov.protocomm.python``), as is the
``constants`` module the generated code here imports.
"""

from . import local_ctrl_pb2, rmaker_local_ctrl_pb2

__all__ = ["local_ctrl_pb2", "rmaker_local_ctrl_pb2"]
