# Generic ESP32-C3 Dev Kit

A minimal IR TX + RX configuration for the Espressif ESP32-C3-DevKitM-1 (or compatible ESP32-C3 boards). This is a DIY path -- you wire your own IR LED and IR receiver module to the board.

## Hardware

Any ESP32-C3 development board should work. The config targets the `esp32-c3-devkitm-1` board definition.

Typical sources: Espressif's official store, AliExpress, Amazon. Search "ESP32-C3 dev board".

You will also need an IR LED (with a transistor driver for better range) and a 38kHz IR receiver module (e.g., TSOP38238, VS1838B).

## GPIO Map

| GPIO | Function | Notes |
|---|---|---|
| GPIO9 | IR TX | Connect to IR LED (via transistor recommended) |
| GPIO8 | IR RX | Connect to IR receiver module data pin (inverted, pull-up) |

## The IR hold receiver

The config has a second receiver on the IR pin, "HAIR C3 Hold RX". It ends a capture after 10 ms of silence instead of 80, so while you hold a Samsung, Sony or JVC button HAIR is handed every repeat, and the main receiver still hears long air-conditioner presses whole. HAIR knows it by the word "hold" in its name and uses it only to time held buttons, so a press is never counted twice; the stopwatch on its pill in the Sniffer shows it, and a click turns it off. Turned off, it is one more receiver and HAIR hears every press twice, so remove it instead if you don't want it. During a hold it reports about ten captures a second; exclude its entity from Home Assistant's recorder if you don't want those in the history.

The C3 has two receive channels of 48 symbols, so the main receiver now sets `rmt_symbols: 48` and the hold receiver takes the other. Nothing is lost: the C3 refills its receive memory while a capture arrives, so `receive_symbols: 384` still sets the length. It does mean no further receiver (an RF one, say) fits on this chip. To remove it, delete its receiver block and its entry under `infrared:`; the main receiver's `rmt_symbols` line can then go too. [Receiver timing](../../docs/receiver-timing.md#a-hold-receiver-both-at-once) explains the numbers.

## Flashing

1. Copy `generic-esp32-c3-minimal.yaml` to your ESPHome config directory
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

Only the minimal variant is provided. It includes IR TX, IR RX, and the HA infrared platform entries. Nothing else.
