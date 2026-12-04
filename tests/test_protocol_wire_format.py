# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""The bytes exchanged with a device, held to fixed values.

The local control messages are generated from a ``.proto`` file whose name
and package are this library's own, not ESP-IDF's. Neither is sent to a
device, so the bytes must be exactly those the upstream definitions produce.
The values below were taken from code generated from the upstream file
(``esp_local_ctrl.proto``, no package, plus the three additions for reports)
before the rename; a difference here is a difference a device sees.
"""

from typing import Any

from google.protobuf import descriptor_pool
from rmaker_tools.rmaker_prov.protocomm.python import constants_pb2

from aioespweaver.local_ctrl.protocol import local_ctrl_pb2

# The generated modules build their classes when imported; nothing static
# names them.
pb: Any = local_ctrl_pb2
constants: Any = constants_pb2


class TestTheBytesOnTheWire:
    """One message of each kind the client sends or receives."""

    def test_asking_how_many_properties_there_are(self) -> None:
        """An empty payload still names itself."""
        message = pb.LocalCtrlMessage()
        message.msg = pb.TypeCmdGetPropertyCount
        message.cmd_get_prop_count.SetInParent()

        assert message.SerializeToString().hex() == "5200"

    def test_reading_properties(self) -> None:
        """Indices are packed varints."""
        message = pb.LocalCtrlMessage()
        message.msg = pb.TypeCmdGetPropertyValues
        message.cmd_get_prop_vals.indices.extend([0, 1, 300])

        assert message.SerializeToString().hex() == "080462060a040001ac02"

    def test_writing_a_property(self) -> None:
        """The parameters travel as the JSON the firmware parses."""
        message = pb.LocalCtrlMessage()
        message.msg = pb.TypeCmdSetPropertyValues
        prop = message.cmd_set_prop_vals.props.add()
        prop.index = 1
        prop.value = b'{"Light":{"Power":true}}'

        assert message.SerializeToString().hex() == (
            "0806721e0a1c080112187b224c69676874223a7b22506f776572223a747275657d7d"
        )

    def test_a_report_the_device_sends_on_its_own(self) -> None:
        """Field 16 and message type 8, the additions to ESP-IDF's file."""
        raw = bytes.fromhex("080882010d0a0b080212077b2261223a317d")

        message = pb.LocalCtrlMessage()
        message.ParseFromString(raw)

        assert message.msg == pb.TypeReportPropertyValues == 8
        assert message.WhichOneof("payload") == "report_prop_vals"
        [prop] = message.report_prop_vals.props
        assert (prop.index, prop.value) == (2, b'{"a":1}')
        assert message.SerializeToString() == raw

    def test_an_answer_to_a_read(self) -> None:
        """Status, then each property with its name, type, flags and value."""
        raw = bytes.fromhex("08056a1212101206636f6e666967180120012a027b7d")

        message = pb.LocalCtrlMessage()
        message.ParseFromString(raw)

        assert message.msg == pb.TypeRespGetPropertyValues
        assert message.resp_get_prop_vals.status == constants.Success
        [prop] = message.resp_get_prop_vals.props
        assert (prop.name, prop.type, prop.flags, prop.value) == (
            "config",
            1,
            1,
            b"{}",
        )


class TestTheNamesInTheProcess:
    """What the generated code registers itself as."""

    def test_the_file_and_package_are_this_library_s_own(self) -> None:
        """Another library's ``esp_local_ctrl.proto`` can be loaded beside it."""
        assert pb.DESCRIPTOR.name == "esp_weaver_local_ctrl.proto"
        assert pb.DESCRIPTOR.package == "esp_weaver.local_ctrl"
        assert (
            pb.LocalCtrlMessage.DESCRIPTOR.full_name
            == "esp_weaver.local_ctrl.LocalCtrlMessage"
        )

    def test_the_upstream_file_name_is_left_free(self) -> None:
        """Nothing here registers under ESP-IDF's name."""
        pool = descriptor_pool.Default()
        try:
            found = pool.FindFileByName("esp_local_ctrl.proto")
        except KeyError:
            return
        # Registered by something else in this process; not by this library.
        assert found.package != "esp_weaver.local_ctrl"
