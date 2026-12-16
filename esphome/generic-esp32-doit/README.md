# Generic ESP32 doit Dev Kit

A minimal IR TX + RX configuration for the ESP32 doit DevKit v1 (esp32doit-devkit-v1). This is a DIY path -- you wire your own IR LED and IR receiver module to the board.

## Hardware

The config targets the `esp32doit-devkit-v1` board definition. Compatible with most ESP32 DevKit v1 boards from various manufacturers.

Typical sources: AliExpress, Amazon. Search "ESP32 doit DevKit v1".

You will also need an IR LED (with a transistor driver for better range) and a 38kHz IR receiver module (e.g., TSOP38238, VS1838B).

## GPIO Map

| GPIO | Function | Notes |
|---|---|---|
| GPIO4 | IR TX | Connect to IR LED (via transistor recommended) |
| GPIO14 | IR RX | Connect to IR receiver module data pin (inverted, pull-up) |
| GPIO21 | IR power enable | Must be HIGH for IR to work (see Known Quirks) |

## Known Quirks

**GPIO21 power gating (critical):** On this board, GPIO21 gates power to the IR LED and receiver. The config includes a switch entity set to `ALWAYS_ON` that keeps GPIO21 HIGH. Without it, no IR activity will work at all. If your IR hardware seems dead, check that this switch has not been turned off in HA.

This is a board-specific quirk, not an ESPHome or HAIR issue. Other ESP32 boards do not require this.

## The IR hold receiver

The config has a second receiver on the IR pin, "HAIR doit Hold RX". It ends a capture after 10 ms of silence instead of 80, so while you hold a Samsung, Sony or JVC button HAIR is handed every repeat, and the main receiver still hears long air-conditioner presses whole. HAIR knows it by the word "hold" in its name and uses it only to time held buttons, so a press is never counted twice; the stopwatch on its pill in the Sniffer shows it, and a click turns it off. Turned off, it is one more receiver and HAIR hears every press twice, so remove it instead if you don't want it. During a hold it reports about ten captures a second; exclude its entity from Home Assistant's recorder if you don't want those in the history.

This board has room for it with nothing lost: 64 (IR send) + 384 (IR receive) + 64 (hold) fills the original ESP32's 512 RMT symbols exactly. To remove it, delete its receiver block and its entry under `infrared:`. [Receiver timing](../../docs/receiver-timing.md#a-hold-receiver-both-at-once) explains the numbers.

## Flashing

1. Copy `generic-esp32-doit-minimal.yaml` to your ESPHome config directory
2. Update the `substitutions` block with your preferred device name
3. Add required entries to your `secrets.yaml` (see below)
4. Flash via the ESPHome Dashboard or CLI

## Required secrets.yaml entries

```yaml
api_encryption_key: "<your-api-encryption-key>"
wifi_ssid: "<your-wifi-ssid>"
wifi_password: "<your-wifi-password>"
ap_password: "<your-fallback-ap-password>"
```

Generate an API encryption key with: `python3 -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"`

Already running this config with an OTA password? If the device's firmware was built with ESPHome 2026.9.0 or newer (Home Assistant shows the version on the device page), install the new config as usual and take `ota_password` out of your secrets. If it is older, install your current config once more with ESPHome 2026.9.1 or newer first, then the new one; ESPHome refuses to send the new config to older firmware and says so. ESPHome stops accepting that route in 2027.3.0, after which an older device has to be flashed over USB.

## Compatibility

| Component | Version |
|---|---|
| HAIR | 0.1.2 |
| HA Core | 2026.5.2 |
| ESPHome | 2026.4.5 |

## Variants

Only the minimal variant is provided. It includes IR TX, IR RX, the GPIO21 power enable switch, and the HA infrared platform entries. Nothing else.
