# HAIR ESPHome Configurations

Curated, HAIR-tested ESPHome configurations for common IR and RF hardware. Each config carries a machine-readable header with device info, GPIO map, tested versions, and contributor attribution. Pick your device, copy the config, flash via the ESPHome Dashboard, and you are ready to use HAIR's Sniffer and Devices tabs.

## Available configs

| Device | Board | Variant | IR | RF | HAIR | HA Core | ESPHome | Contributor | Path |
|---|---|---|---|---|---|---|---|---|---|
| Athom RF IR Remote | esp32dev | minimal | TX+RX | RX (433.92) | 1.6.0 | 2026.12.0b2 | 2026.11.2 | DAB-LABS | [athom-rf-ir-remote/](athom-rf-ir-remote/) |
| Athom RF IR Remote | esp32dev | full | TX+RX | TX+RX (433.92) | 1.6.0 | 2026.12.0b2 | 2026.11.2 | DAB-LABS | [athom-rf-ir-remote/](athom-rf-ir-remote/) |
| ESP32 + CC1101 RF proxy | esp32dev | minimal | - | TX+RX (300 to 928, with gaps) | config and compile check | config and compile check | 2026.11.2 | DAB-LABS | [esp32-cc1101-rf-proxy/](esp32-cc1101-rf-proxy/) |
| ESP32 + CC1101 RF proxy | esp32dev | full | - | TX+RX (300 to 928, with gaps) | 1.6.0 | 2026.12.0b2 | 2026.11.2 | DAB-LABS | [esp32-cc1101-rf-proxy/](esp32-cc1101-rf-proxy/) |
| Generic ESP32-C3 dev kit | esp32-c3-devkitm-1 | minimal | TX+RX | - | 0.1.2 | 2026.5.2 | 2026.9.1 | DAB-LABS | [generic-esp32-c3/](generic-esp32-c3/) |
| Generic ESP32 doit dev kit | esp32doit-devkit-v1 | minimal | TX+RX | - | 0.1.2 | 2026.5.2 | 2026.9.1 | DAB-LABS | [generic-esp32-doit/](generic-esp32-doit/) |
| KinCony KC868-AGv3 | esp32-s3-devkitc-1 | minimal | TX+RX | RF on board, no RF config yet | pending | pending | 2026.9.1 | DAB-LABS | [kincony-kc868-agv3/](kincony-kc868-agv3/) |
| M5Stack IR Unit | esp32-s3-devkitc-1 | minimal | TX+RX | - | 0.3.4 | 2026.6.1 | 2026.9.1 | JenSte | [m5stack-ir-unit/](m5stack-ir-unit/) |
| M5Stack IR Unit | esp32-s3-devkitc-1 | full | TX+RX | - | 0.3.4 | 2026.6.1 | 2026.9.1 | JenSte | [m5stack-ir-unit/](m5stack-ir-unit/) |
| XIAO Smart IR Mate | seeed_xiao_esp32c3 | minimal | TX+RX | - | 0.1.2 | 2026.5.2 | 2026.9.1 | DAB-LABS | [xiao-ir-mate/](xiao-ir-mate/) |
| XIAO Smart IR Mate | seeed_xiao_esp32c3 | full | TX+RX | - | 0.1.2 | 2026.5.2 | 2026.9.1 | @Didgeridrew | [xiao-ir-mate/](xiao-ir-mate/) |

IR and RF say what each config sets up: TX sends, RX hears. RF frequencies are in MHz.

## How to pick a config

**I have a dev board and want to wire up IR LEDs:** Pick one of the generic configs. The ESP32-C3 and ESP32 doit configs are both DIY paths -- you supply the IR LED (with transistor driver) and IR receiver module.

**I want commercial off-the-shelf with no soldering:** The [Athom RF IR Remote](https://www.athom.tech/) and [XIAO Smart IR Mate](https://www.seeedstudio.com/Seeed-XIAO-Smart-IR-Mate.html) are the easiest paths. Both have IR LED, receiver, and status LED built in. The Athom also has 433 MHz RF hardware. Start with the minimal variant.

**I want an RF receiver that tunes most sub-GHz bands:** The [ESP32 + CC1101 RF proxy](esp32-cc1101-rf-proxy/) is a DIY build of an ESP32 dev board and a CC1101 module. It listens and sends from 300 to 928 MHz (with two gaps), sending wherever HAIR asks. RF only, no IR.

**I have not bought anything yet:** [Recommended IR hardware](../docs/recommended-hardware.md) compares the boards above and a few more, with prices and where to buy.

## Which config for RF

Two boards here have RF configs, and they suit different remotes:

- **The Athom RF IR Remote** hears and sends at 433.92 MHz only. Its radio is fixed in hardware, so `frequency:` on its RF entities is a label for Home Assistant and tunes nothing. The minimal config hears RF; the full config hears and sends.
- **The ESP32 + CC1101** listens anywhere from 300 to 348, 387 to 464 and 779 to 928 MHz, and sends wherever HAIR asks, retuning for each send. HAIR refuses a send in the chip's gaps before it goes out. It's a DIY build, RF only.

What each needs:

- **Home Assistant 2026.12 or later to hear RF** from either board. On Home Assistant 2026.11 the board shows its RF transmitter but not its RF receiver, and nothing says why: Home Assistant's ESPHome integration only creates RF receivers from 2026.12. Update Home Assistant; the receiver appears without reflashing.
- **Home Assistant 2026.11 or later to send RF** from HAIR.
- **ESPHome** as each config's `min_version` says: 2026.9.1 for the Athom, 2026.11.0 for the CC1101. RF needs ESPHome 2026.5 or later in any config of your own.

RF in HAIR is beta. Rolling-code remotes, such as most car keys and modern garage doors, are heard and never sent. [Radio remotes](../docs/rf.md) has the rest.

## Receiver timing

Every ESP32 config here sets `clock_resolution: 400000` and `idle: 80ms` on its `remote_receiver`. `idle` is how much silence ends a capture, and ESPHome's 10 ms default is shorter than the gaps inside one air-conditioner press, so a press arrives split into several codes; 80 ms clears the longest of those gaps we know of by more than double.

The ESP32's receiver can only count so much silence, about 32 ms on the C3 and S3 at ESPHome's default clock, so a lower `clock_resolution` has to come with it, and 400000 is the value that converts timings exactly and works on every ESP32 chip. If you change either, or copy the receiver into a config of your own, read [Receiver timing](../docs/receiver-timing.md) first: it explains the numbers, lists the alternatives, and covers the values that pass validation but break on the device.

Each config also sets a receive buffer big enough for the longest air-conditioner press HAIR reads, a Daikin 152 at 293 mark-and-space pairs. ESPHome's default of 192 cuts it, and a cut press never reaches HAIR whole. On the S3 and C3 that is `receive_symbols: 384`, about 1.5 KB of RAM. The original ESP32 also needs `rmt_symbols: 384`, because there the capture ends when the receiver's share of the RMT memory is full, and that memory is shared with every other RMT channel on the board. The Athom configs, which also run a 433 MHz receiver, give IR 320 and RF 64. Every config with an IR receiver also has an IR hold receiver, a second receiver on the IR pin that hands HAIR each repeat of a held button; it does nothing until you pair it in HAIR. On the S3 and C3 boards both receivers then set `rmt_symbols`, so they share the receive memory instead of the first taking it all. The Athom full config has it as an optional block, off, since that board has no RMT memory to spare. [Receiver timing](../docs/receiver-timing.md#a-hold-receiver-both-at-once) covers it. [Receiver timing](../docs/receiver-timing.md) has the per-chip limits.

## Two-tier convention

Each device folder can have up to two config variants:

**Minimal** (`-minimal.yaml`): The smallest ESPHome config that gets IR TX + RX working with HAIR. Strips everything else. Start here.

**Full** (`-full.yaml`): Preserves the device's full hardware capabilities (touch pads, RGB LEDs, vibration motors, etc.). Heavier YAML but the device behaves fully. Available when a contributor has provided one.

Users pick based on appetite. The minimal version is always tested first and is the recommended starting point.

## Contributing a config

We welcome ESPHome IR configs for hardware we do not have yet. To contribute:

1. Copy the header template from [`_template/header-template.yaml`](_template/header-template.yaml) to the top of your config and fill in every field
2. Test the config against the HAIR and HA versions listed in your header (capture a signal with the Sniffer, send a command through the Devices tab)
3. Open a PR on [GitHub](https://github.com/DAB-LABS/HAIR) or post in the [HA Community forum thread](https://community.home-assistant.io/t/1010610) and link us
4. We will not merge configs without the header block fully filled out

Configs are licensed Apache 2.0. Attribution is always preserved -- your handle and source link stay in the header permanently.

## Upstream sources

These repos have additional ESPHome IR configurations that may be useful alongside HAIR:

- [esphome/infrared-proxies](https://github.com/esphome/infrared-proxies) -- Official HA team ready-made IR proxy configs
- [Seeed-Studio/xiao-esphome-projects](https://github.com/Seeed-Studio/xiao-esphome-projects) -- Seeed's stock ESPHome configs for XIAO devices
- [esphome/esphome](https://github.com/esphome/esphome) -- ESPHome itself
