# aioespweaver

Asynchronous Python client for ESP devices that speak
[ESP Local Control](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-reference/protocols/esp_local_ctrl.html),
as [ESP RainMaker](https://rainmaker.espressif.com/), ESP RainMaker Neo and
ESP-Weaver firmware do, together with the device profiles that say which
entities such a device is shown as.

It has two parts, independent of each other:

- **Device session layer** (`aioespweaver.client`, `.managers`, `.discovery`,
  `.parsers`, `.local_ctrl`): finds nodes over mDNS, opens an encrypted local
  control session to each (Security 0, 1 and 2), reads and writes their
  parameters, receives the changes a device reports on its own, and keeps
  track of which nodes answer. An ESP RainMaker Neo node is read and written
  through its own three endpoints, over the same session; it does not report
  on its own, so it is polled. What it needs of the application running it -
  the event loop, a shared `zeroconf` instance, where to deliver reports - is
  the `IotHost` protocol in `aioespweaver.host`. A call that talks to a
  device answers rather than raises; what still gets out of one is a
  `DeviceConnectionError`.
- **Profile logic** (`aioespweaver.profiles`): validates a device profile,
  computes its content hash, reads the products under a directory,
  resolves a node's report against a profile into entity bindings, and
  writes a profile's content as JSON that reads back unchanged. The service
  layer, which maps the services the RainMaker SDKs define whatever the
  product is, ships inside the package
  (`aioespweaver/profiles/data/service_layer.yaml`).
  `python -m aioespweaver.profiles.build_index` builds and checks the index
  of a profile repository such as
  [esp-weaver-profiles](https://github.com/espressif/esp-weaver-profiles).

Nothing here talks to the cloud; all communication is with the device, on the
local network.

## Installation

```sh
pip install aioespweaver
```

Python 3.14 or newer.

The session handshake and encryption (protocomm Security 0, 1 and 2) are
those of [esp-rainmaker-cli](https://github.com/espressif/esp-rainmaker-cli),
which is installed with the package; only its `rmaker_tools.common.security`
and protocomm message modules are imported.

## Development

```sh
pip install -e ".[test,lint]"
pytest --cov=aioespweaver
ruff check . && ruff format --check .
mypy aioespweaver tests
pylint aioespweaver
```

The two modules of `aioespweaver/local_ctrl/protocol` are generated from the
files in `proto/` by `tools/gen_proto.sh`.

## License

Apache-2.0. See [LICENSE](LICENSE).
