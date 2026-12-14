#!/bin/bash
# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

# Regenerates the two modules of aioespweaver/local_ctrl/protocol:
# local_ctrl_pb2.py from proto/esp_weaver_local_ctrl.proto, and
# rmaker_local_ctrl_pb2.py from proto/rmaker_local_ctrl.proto.
#
#   pip install grpcio-tools==1.73.1     # bundles protoc 31.0
#   tools/gen_proto.sh
#
# The protoc version decides the oldest protobuf runtime the generated file
# loads on (protoc 31.0 -> protobuf 6.31.0, the minimum pyproject.toml
# declares), so it is pinned above; raise the two together.
#
# For esp_weaver_local_ctrl.proto, protoc writes "import constants_pb2", a
# top-level name. The one edit made to
# its output is to turn that into an import of esp-rainmaker-cli's module,
# which is generated from the same constants.proto; proto/constants.proto is
# kept here only so that protoc can resolve the import.

set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mktemp -d)"
trap 'rm -rf "${OUT}"' EXIT

"${PYTHON:-python3}" -m grpc_tools.protoc \
    -I "${HERE}/proto" \
    --python_out="${OUT}" \
    "${HERE}/proto/esp_weaver_local_ctrl.proto" \
    "${HERE}/proto/rmaker_local_ctrl.proto"

CONSTANTS='from rmaker_tools.rmaker_prov.protocomm.python import constants_pb2 as constants__pb2'

sed "s/^import constants_pb2 as constants__pb2\$/${CONSTANTS}/" \
    "${OUT}/esp_weaver_local_ctrl_pb2.py" \
    > "${HERE}/aioespweaver/local_ctrl/protocol/local_ctrl_pb2.py"

grep -qx "${CONSTANTS}" \
    "${HERE}/aioespweaver/local_ctrl/protocol/local_ctrl_pb2.py" \
    || { echo "error: the constants_pb2 import was not rewritten" >&2; exit 1; }

echo "wrote aioespweaver/local_ctrl/protocol/local_ctrl_pb2.py"

cp "${OUT}/rmaker_local_ctrl_pb2.py" \
    "${HERE}/aioespweaver/local_ctrl/protocol/rmaker_local_ctrl_pb2.py"

echo "wrote aioespweaver/local_ctrl/protocol/rmaker_local_ctrl_pb2.py"
