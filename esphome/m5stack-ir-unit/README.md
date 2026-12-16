# M5Stack IR Unit

An infrared photoelectric sensor unit ready to be used with other devices from the
M5Stack ecosystem.

## Hardware

The infrared transceiver can be bought [here](https://shop.m5stack.com/products/ir-unit).
In the configuration files here it is used together with another device from M5Stack,
the [AtomS3 Lite](https://shop.m5stack.com/products/atoms3-lite-esp32s3-dev-kit).

## GPIO Map

| GPIO | Function |
|---|---|
| GPIO1 | IR Unit receiver |
| GPIO2 | IR Unit transmitter |
| GPIO35 | AtomS3 Lite RGB LED |
| GPIO41 | AtomS3 Lite Button |

## The IR hold receiver

The config has a second receiver on the IR pin, "M5Stack Infrared Proxy Hold Receiver". It ends a capture after 10 ms of silence instead of 80, so while you hold a Samsung, Sony or JVC button HAIR is handed every repeat, and the main receiver still hears long air-conditioner presses whole. HAIR knows it by the word "hold" in its name and uses it only to time held buttons, so a press is never counted twice; the stopwatch on its pill in the Sniffer shows it, and a click turns it off. Turned off, it is one more receiver and HAIR hears every press twice, so remove it instead if you don't want it. During a hold it reports about ten captures a second; exclude its entity from Home Assistant's recorder if you don't want those in the history.

The S3 has four receive blocks of 48 symbols, and ESPHome's default gives all four to the first receiver, so the main receiver now sets `rmt_symbols: 144` and the hold receiver takes the fourth. Nothing is lost: the S3 refills its receive memory while a capture arrives, so `receive_symbols: 384` still sets the length. The RGB LED (full config) uses a transmit channel, so it is unaffected. To remove it, delete its receiver block and its entry under `infrared:`; the main receiver's `rmt_symbols` line can then go too. [Receiver timing](../../docs/receiver-timing.md#a-hold-receiver-both-at-once) explains the numbers.

## Flashing

1. Copy `m5stack-ir-unit-minimal.yaml` to your ESPHome config directory
2. Update the `substitutions` block with your preferred device name
3. Add required entries to your `secrets.yaml`
4. Flash via the ESPHome Dashboard or CLI

Already running this config with an OTA password? If the device's firmware was built with ESPHome 2026.9.0 or newer (Home Assistant shows the version on the device page), install the new config as usual and take `ir_proxy_ota_password` out of your secrets. If it is older, install your current config once more with ESPHome 2026.9.1 or newer first, then the new one; ESPHome refuses to send the new config to older firmware and says so. ESPHome stops accepting that route in 2027.3.0, after which an older device has to be flashed over USB.

## Compatibility

| Component | Version |
|---|---|
| HAIR | 0.3.4 |
| HA Core | 2026.6.1 |
| ESPHome | 2026.5.3 |

## Variants

The "minimal" variant only contains the bare minimum to make the IR transceiver
available in Home Assistant.
The "full" variant shows the current state (idle, receiving, transmitting) with
the RGB LED of the AtomS3 Lite, and also exposes the push button to Home Assistant.
