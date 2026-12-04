# Changelog

## 0.0.1 - 2026-12-09

First release of `aioespweaver`: asynchronous Python client for ESP Local
Control devices and the product profile logic, independent of Home Assistant
and entirely local (no cloud communication).

- Asynchronous local control over mDNS for ESP RainMaker (`classic`) and ESP
  RainMaker Neo devices, including Security 0, 1, and 2 sessions (built on
  [esp-rainmaker-cli](https://github.com/espressif/esp-rainmaker-cli)).
- Session management, polling, availability tracking, and reconnection with
  backoff, exposed through the `IotHost` protocol and library-specific
  exceptions (`ESPWeaverError`, `DeviceConnectionError`).
- Profile validation (`probatio`), loading, product matching, entity binding
  and resolution, bundled `service_layer.yaml`, and the index builder CLI
  (`python -m aioespweaver.profiles.build_index`).
- Namespaced ESP Local Control protobuf package (`esp_weaver.local_ctrl`) to
  avoid descriptor collisions with other libraries.
