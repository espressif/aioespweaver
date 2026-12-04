"""A device's side of the protocomm session handshake, for tests.

Written from the protocol, not from the client code under test: the SRP6a
arithmetic, the key exchange and both cipher layouts are computed here with
``hashlib`` and ``cryptography`` alone. Only the message classes are shared
with the client.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from rmaker_tools.rmaker_prov.protocomm.python import (
    sec0_pb2,
    sec1_pb2,
    sec2_pb2,
    session_pb2,
)

from aioespweaver.local_ctrl.transport.transport import Transport

session: Any = session_pb2
sec0: Any = sec0_pb2
sec1: Any = sec1_pb2
sec2: Any = sec2_pb2

# The 3072-bit group of RFC 5054, which protocomm's security 2 uses, with
# SHA-512.
SRP_N = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AAAC42DAD33170D04507A33"
    "A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7DB3970F85A6E1E4C7"
    "ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864"
    "D87602733EC86A64521F2B18177B200CBBE117577A615D6C770988C0BAD946E2"
    "08E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF",
    16,
)
SRP_G = 5
SRP_WIDTH = (SRP_N.bit_length() + 7) // 8

PUBLIC_KEY_LEN = 32


def _int_bytes(value: int) -> bytes:
    """Return an integer big-endian, without leading zero bytes."""
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")


def _sha512(*parts: bytes) -> bytes:
    digest = hashlib.sha512()
    for part in parts:
        digest.update(part)
    return digest.digest()


def _padded(value: int) -> bytes:
    return value.to_bytes(SRP_WIDTH, "big")


def srp_verifier(username: str, password: str, salt: bytes) -> int:
    """Return the verifier a device is provisioned with for these credentials."""
    inner = int.from_bytes(_sha512(f"{username}:{password}".encode()), "big")
    x = int.from_bytes(
        _sha512(_int_bytes(int.from_bytes(salt, "big")), _int_bytes(inner)), "big"
    )
    return pow(SRP_G, x, SRP_N)


class _CtrStream:
    """One AES-CTR keystream, consumed in order."""

    def __init__(self, key: bytes, nonce: bytes) -> None:
        self._engine = Cipher(algorithms.AES(key), modes.CTR(nonce)).encryptor()

    def apply(self, data: bytes) -> bytes:
        return self._engine.update(data)


class FakeDevice:
    """A device speaking protocomm security 0, 1 or 2.

    ``sec_patch_ver`` is what the device states on its version endpoint: for
    security 1, 1 means one keystream per direction and 0 a single shared
    one; for security 2, 1 means the nonce counts up with every message.
    """

    def __init__(
        self,
        sec_ver: int,
        pop: str = "",
        *,
        sec_patch_ver: int = 0,
        username: str = "wifiprov",
        random: Callable[[int], bytes] = os.urandom,
    ) -> None:
        """Provision the device with its credentials."""
        self.sec_ver = sec_ver
        self.sec_patch_ver = sec_patch_ver
        self.pop = pop
        self.username = username
        self._random = random
        self.established = False
        self.sessions_started = 0
        # Security 1
        self._private: X25519PrivateKey | None = None
        self._client_public = b""
        self._rx: _CtrStream | None = None
        self._tx: _CtrStream | None = None
        # Security 2
        self._salt = random(16)
        self._verifier = srp_verifier(username, pop, self._salt)
        self._srp_b = 0
        self._srp_public = 0
        self._client_srp_public = 0
        self._key = b""
        self._aead: AESGCM | None = None
        self._nonce = bytearray()

    # ----- the version endpoint ------------------------------------------

    def version(self) -> str:
        """Return what ``esp_local_ctrl/version`` answers."""
        block: dict[str, Any] = {"ver": "v1.0", "sec_ver": self.sec_ver}
        if self.sec_ver >= 1:
            block["sec_patch_ver"] = self.sec_patch_ver
        return json.dumps({"local_ctrl": block})

    # ----- the session endpoint ------------------------------------------

    def session(self, data: bytes) -> bytes:
        """Answer one message of the handshake."""
        request = session.SessionData()
        request.ParseFromString(data)
        if request.sec_ver != self.sec_ver:
            raise AssertionError(
                f"client spoke security {request.sec_ver} to a security "
                f"{self.sec_ver} device"
            )
        response = session.SessionData()
        response.sec_ver = self.sec_ver
        if self.sec_ver == 0:
            self.sessions_started += 1
            response.sec0.msg = sec0.S0_Session_Response
            response.sec0.sr.status = 0
            self.established = True
        elif self.sec_ver == 1:
            self._session_sec1(request.sec1, response.sec1)
        else:
            self._session_sec2(request.sec2, response.sec2)
        return bytes(response.SerializeToString())

    def _session_sec1(self, request: Any, response: Any) -> None:
        if request.msg == sec1.Session_Command0:
            self.sessions_started += 1
            self.established = False
            self._client_public = bytes(request.sc0.client_pubkey)
            self._private = X25519PrivateKey.from_private_bytes(self._random(32))
            device_public = self._private.public_key().public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw
            )
            device_random = self._random(16)
            key = self._private.exchange(
                X25519PublicKey.from_public_bytes(self._client_public)
            )
            if self.pop:
                mask = hashlib.sha256(self.pop.encode()).digest()
                key = bytes(a ^ b for a, b in zip(key, mask, strict=True))
            self._device_public = device_public
            self._rx = _CtrStream(key, device_random)
            if self.sec_patch_ver >= 1:
                # Its own keystream, brought level with the other one once
                # the client's proof has been read.
                self._tx = _CtrStream(key, device_random)
            else:
                self._tx = self._rx
            response.msg = sec1.Session_Response0
            response.sr0.status = 0
            response.sr0.device_pubkey = device_public
            response.sr0.device_random = device_random
            return
        assert request.msg == sec1.Session_Command1
        assert self._rx is not None
        assert self._tx is not None
        proof = self._rx.apply(bytes(request.sc1.client_verify_data))
        response.msg = sec1.Session_Response1
        if proof != self._device_public:
            response.sr1.status = 6  # CryptoError
            return
        if self._tx is not self._rx:
            self._tx.apply(bytes(PUBLIC_KEY_LEN))
        response.sr1.status = 0
        response.sr1.device_verify_data = self._tx.apply(self._client_public)
        self.established = True

    def _session_sec2(self, request: Any, response: Any) -> None:
        if request.msg == sec2.S2Session_Command0:
            self.sessions_started += 1
            self.established = False
            assert bytes(request.sc0.client_username) == self.username.encode()
            self._client_srp_public = int.from_bytes(request.sc0.client_pubkey, "big")
            k = int.from_bytes(_sha512(_padded(SRP_N), _padded(SRP_G)), "big")
            self._srp_b = int.from_bytes(self._random(32), "big") | (1 << 255)
            self._srp_public = (
                k * self._verifier + pow(SRP_G, self._srp_b, SRP_N)
            ) % SRP_N
            response.msg = sec2.S2Session_Response0
            response.sr0.status = 0
            response.sr0.device_pubkey = _int_bytes(self._srp_public)
            response.sr0.device_salt = self._salt
            return
        assert request.msg == sec2.S2Session_Command1
        a_public = self._client_srp_public
        u = int.from_bytes(_sha512(_padded(a_public), _padded(self._srp_public)), "big")
        secret = pow(a_public * pow(self._verifier, u, SRP_N), self._srp_b, SRP_N)
        key = _sha512(_int_bytes(secret))
        group = bytes(
            a ^ b
            for a, b in zip(
                _sha512(_int_bytes(SRP_N)), _sha512(_padded(SRP_G)), strict=True
            )
        )
        expected = _sha512(
            group,
            _sha512(self.username.encode()),
            _int_bytes(int.from_bytes(self._salt, "big")),
            _int_bytes(a_public),
            _int_bytes(self._srp_public),
            key,
        )
        response.msg = sec2.S2Session_Response1
        if bytes(request.sc1.client_proof) != expected:
            response.sr1.status = 6  # CryptoError
            return
        self._key = key[:32]
        self._aead = AESGCM(self._key)
        self._nonce = bytearray(self._random(12))
        response.sr1.status = 0
        response.sr1.device_proof = _sha512(_int_bytes(a_public), expected, key)
        response.sr1.device_nonce = bytes(self._nonce)
        self.established = True

    # ----- data, once the session stands ---------------------------------

    def _bump_nonce(self) -> None:
        if self.sec_patch_ver == 1:
            counter = int.from_bytes(self._nonce[8:], "big") + 1
            self._nonce[8:] = counter.to_bytes(4, "big")

    def decrypt(self, data: bytes) -> bytes:
        """Read what the client sent."""
        assert self.established
        if self.sec_ver == 0:
            return data
        if self.sec_ver == 1:
            assert self._rx is not None
            return self._rx.apply(data)
        assert self._aead is not None
        plain = self._aead.decrypt(bytes(self._nonce), data, None)
        self._bump_nonce()
        return plain

    def encrypt(self, data: bytes) -> bytes:
        """Write what the client is to read."""
        assert self.established
        if self.sec_ver == 0:
            return data
        if self.sec_ver == 1:
            assert self._tx is not None
            return self._tx.apply(data)
        assert self._aead is not None
        cipher = self._aead.encrypt(bytes(self._nonce), data, None)
        self._bump_nonce()
        return cipher


class FakeDeviceTransport(Transport):
    """A transport whose other end is a :class:`FakeDevice`.

    Every exchange is kept, so two runs can be compared byte for byte.
    """

    def __init__(self, device: FakeDevice) -> None:
        """Connect to the device."""
        self.device = device
        self.exchanges: list[tuple[str, bytes, bytes]] = []

    async def send_data(self, ep_name: str, data: str | bytes) -> str:
        """Hand the payload to the device and return its answer."""
        sent = data if isinstance(data, bytes) else data.encode("latin-1")
        if ep_name == "esp_local_ctrl/version":
            answer = self.device.version().encode()
        elif ep_name == "esp_local_ctrl/session":
            answer = self.device.session(sent)
        else:
            raise RuntimeError(f"no endpoint {ep_name}")
        self.exchanges.append((ep_name, sent, answer))
        return answer.decode("latin-1")

    async def send_data_no_response(self, ep_name: str, data: str | bytes) -> None:
        """Not used by the handshake."""
        raise RuntimeError("the fake device answers every request")

    def close(self) -> None:
        """Nothing to release."""
