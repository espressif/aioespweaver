# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
#
"""The protocomm security schemes a device may speak.

Security 0, 1 and 2 are esp-rainmaker-cli's, used as they are. The one scheme
that library does not have is added here: security 1 with a keystream for
each direction, which ESP-Weaver firmware speaks.
"""

from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from rmaker_tools.common.security.security import Security
from rmaker_tools.common.security.security0 import Security0
from rmaker_tools.common.security.security1 import Security1
from rmaker_tools.common.security.security2 import Security2
from rmaker_tools.rmaker_prov.protocomm.python import session_pb2

from .const import SECURITY_MODE_SRP6A

__all__ = [
    "Security",
    "Security0",
    "Security1",
    "Security2",
    "SplitStreamSecurity1",
    "for_device",
]


class SplitStreamSecurity1(Security1):
    """Security 1 with one AES-CTR keystream per direction.

    Stock protocomm runs both directions through a single counter, which only
    holds while every message from the device answers one sent to it. ESP-Weaver
    firmware reports on its own, so it keeps what it sends and what it receives
    on separate counters, and says so by stating patch version 1.

    The key exchange, the PoP and what is sent are the base class's; only what
    is received is read differently.
    """

    def __init__(self, pop: str) -> None:
        """Start a session that has exchanged nothing yet."""
        super().__init__(pop, False)
        self._incoming: Any = None

    def setup0_response(self, response_data: Any) -> None:
        """Derive the key, and give what is received its own keystream."""
        super().setup0_response(response_data)
        # Same key and nonce as the base class's keystream, which from here on
        # carries only what is sent.
        self._incoming = Cipher(
            algorithms.AES(self.shared_key), modes.CTR(self.device_random)
        ).decryptor()

    def setup1_response(self, response_data: Any) -> None:
        """Check the device's proof, read off its own keystream.

        Raises:
            RuntimeError: The device spoke another scheme, or its proof is not
                the client's public key.
        """
        setup_resp = session_pb2.SessionData()
        setup_resp.ParseFromString(_latin1(response_data))
        if setup_resp.sec_ver != session_pb2.SecScheme1:
            raise RuntimeError("Unsupported security protocol")
        # The device starts its outgoing keystream where its incoming one
        # stood once it had read the client's proof: one public key in.
        self._incoming.update(bytes(len(self.device_public_key)))
        proof = self._incoming.update(setup_resp.sec1.sr1.device_verify_data)
        if proof != self.client_public_key:
            raise RuntimeError("Failed to verify device!")

    def decrypt_data(self, data: bytes) -> bytes:
        """Decrypt what the device sent."""
        return self._incoming.update(data)

    def serialize(self) -> None:
        """Say that this session cannot be saved.

        The base class saves a single counter; there are two here.
        """
        return None

    @classmethod
    def deserialize(cls, data: Any, pop: str = "", verbose: bool = False) -> None:
        """Say that no saved session can be restored; see :meth:`serialize`."""
        return None


def _latin1(data: str | bytes) -> bytes:
    return data if isinstance(data, bytes) else data.encode("latin-1")


def for_device(
    sec_ver: int, sec_patch_ver: int, username: str, pop: str
) -> Security | None:
    """Return the scheme a device of this security and patch version speaks.

    Returns:
        A session that has exchanged nothing yet, or None for a security
        version this does not speak.
    """
    if sec_ver == SECURITY_MODE_SRP6A:
        return Security2(sec_patch_ver, username, pop, False)
    if sec_ver == 1:
        if sec_patch_ver >= 1:
            return SplitStreamSecurity1(pop)
        return Security1(pop, False)
    if sec_ver == 0:
        return Security0(False)
    return None
