# Athom RF IR Remote

Commercial ESP32 device with both IR and 433 MHz RF hardware. Compact enclosure with built-in IR LED, IR receiver, RF transmitter, RF receiver, status LED, and button. Sold by [Athom](https://www.athom.tech/).

RF in HAIR is beta. The RF parts are fixed at 433.92 MHz in hardware; `frequency:` on the RF entities is a label for Home Assistant and tunes nothing. Rolling-code remotes are heard, never sent.

## Versions for RF

- **To hear RF:** Home Assistant 2026.12 or later. Home Assistant's ESPHome integration only creates RF receivers from 2026.12.
- **To send RF:** Home Assistant 2026.11 or later, with the full config.
- **On the board:** ESPHome 2026.5 or later has the RF side; both configs here ask for 2026.9.1 or later.

On Home Assistant 2026.11, the board shows its **433MHz RF Transmitter** (full config) and no RF receiver, and nothing says why. With the minimal config, which has no RF transmitter, it shows no RF entity at all. That is Home Assistant, not the board or the config: update Home Assistant to 2026.12 or later and the **433MHz RF Receiver** appears on its own, with no need to reflash. On Home Assistant before 2026.11, HAIR uses the IR side only.

## Variants

**Minimal** (`athom-rf-ir-remote-minimal.yaml`): IR transmitter and receiver, an IR hold receiver, and the RF receiver, with the board settings, pins and ids from Athom's own config. Nothing is pulled from Athom's package, so HAIR's receiver timing applies. RF send, BLE proxy, climate IR, status LED and button are not configured.

**Full** (`athom-rf-ir-remote-full.yaml`): Standalone config with no package import. Every component is laid out with comments so you can see and customize everything, including RF, BLE proxy, climate IR and diagnostics. Based on Athom's v3.0.1 config.

## Which variant to use

Start with **minimal** if HAIR should hear IR and 433 MHz remotes and send IR. Use **full** if you also want to send on 433 MHz, or want the BLE proxy, the climate entity, or the diagnostic sensors.

## The IR hold receiver

The minimal config has a second receiver on the IR pin, "IR Hold Receiver". It ends a capture after 10 ms of silence instead of 80, so while you hold a Samsung, Sony or JVC button HAIR is handed every repeat, and the main IR receiver still hears long air-conditioner presses whole. HAIR knows it by the word "hold" in its name and uses it only to time held buttons, so a press is never counted twice; the stopwatch on its pill in the Sniffer shows it, and a click turns it off. Turned off, it is one more receiver and HAIR hears every press twice, so remove it instead if you don't want it. During a hold it reports about ten captures a second; exclude its entity from Home Assistant's recorder if you don't want those in the history. If you don't want it, remove its two blocks and set the IR receiver back to 384. The full config has one too, commented out and off, because its four channels already use all 512 RMT symbols: turning it on means removing the RF transmitter, or cutting the IR receiver to 256, which cuts the longest air-conditioner presses. The comments at the block say how. [Receiver timing](../../docs/receiver-timing.md#a-hold-receiver-both-at-once) explains the numbers.

## HA version notes

HAIR subscribes to the native `InfraredReceiverEntity` that the `ir_rf_proxy` platform exposes, which needs **HA 2026.6+**. Both configs set the receiver to `clock_resolution: 400000` and `idle: 80ms`, and give it 320 symbols, room for the longest air-conditioner presses. The original ESP32 has 512 RMT symbols for every channel together. Minimal uses 64 (IR send) + 320 (IR receive) + 64 (IR hold receiver) + 64 (RF receive). Full has RF send in place of the hold receiver: 64 + 64 + 320 + 64. A 433 MHz fixed-code frame is about 25 pairs, so the RF receiver's 64 holds one at least twice. [Receiver timing](../../docs/receiver-timing.md) explains why.

## Hardware

- Board: ESP32-DevKit (esp32dev)
- Framework: esp-idf
- Flash: 8 MB
- IR TX: GPIO25
- IR RX: GPIO33
- RF TX: GPIO18 (433 MHz)
- RF RX: GPIO19 (433 MHz)
- Status LED: GPIO27
- Button: GPIO0

## Required secrets.yaml entries

```yaml
api_encryption_key: "<your-api-encryption-key>"
wifi_ssid: "<your-wifi-ssid>"
wifi_password: "<your-wifi-password>"
ap_password: "<your-fallback-ap-password>"   # minimal only
web_username: "<your-web-page-username>"     # full only
web_password: "<your-web-page-password>"     # full only
```

The full config's built-in web page asks for `web_username` and `web_password`. The page still takes firmware uploads for recovery, and OTA encryption does not cover those, so the login keeps them from anyone else on your network.

Already running one of these configs? If the device's firmware was built with ESPHome 2026.9.0 or newer (Home Assistant shows the version on the device page), install the new config as usual; the minimal one no longer needs `ota_password` in your secrets. If it is older, install your current config once more with ESPHome 2026.9.1 or newer first, then the new one; ESPHome refuses to send the new config to older firmware and says so. ESPHome stops accepting that route in 2027.3.0, after which an older device has to be flashed over USB.
