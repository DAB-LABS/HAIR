# ESP32 + CC1101 RF proxy

An ESP32 dev board and a CC1101 module, wired together, give Home Assistant an RF transceiver that can listen and send almost anywhere from 300 to 928 MHz. HAIR sees it as an RF receiver and transmitter, so you can capture a remote in the Sniffer, use its presses as triggers, and send codes back out.

It's a DIY build: there's no case, and you'll be soldering eight wires. In return it's a good listener for very little money.

It's one recommended DIY path for RF in HAIR, not the only one. RF in HAIR is still beta.

## Versions

- **To hear:** Home Assistant 2026.12 or later. Home Assistant's ESPHome integration only creates RF receivers from 2026.12. On 2026.11 the board shows its **RF Transmitter** and no **RF Receiver**, and nothing says why; update Home Assistant and the receiver appears on its own, with no need to reflash.
- **To send:** Home Assistant 2026.11 or later.
- **On the board:** ESPHome 2026.11.0 or later, which both configs ask for.

## Variants

**Minimal** (`esp32-cc1101-rf-proxy-minimal.yaml`): the CC1101, the RF Receiver and RF Transmitter, and the Listen frequency. Nothing else.

**Full** (`esp32-cc1101-rf-proxy-full.yaml`): minimal plus RX attenuation, a debug capture log, Wi-Fi signal, uptime, free memory, reset reason and a restart button.

Start with **minimal**. Use **full** if you want to look at raw captures or turn the receiver down.

## What you need

- An ESP32-WROOM-32 dev board. Other ESP32 boards work too, but need their own pin numbers in the `substitutions` block.
- A CC1101 module. The one tested here is an Ebyte E07-M1101D, which is tuned for 433 MHz. It hears 315 and 303.875 too, just not as far.
- An antenna that suits the band you care about most.

## Wiring

| CC1101 pin | ESP32 pin |
|---|---|
| GND | GND |
| VCC | 3V3 (3.3 V only, never 5 V) |
| GDO0 | GPIO26 (send) |
| CSN | GPIO27 |
| SCK | GPIO18 |
| MOSI | GPIO23 |
| MISO / GDO1 | GPIO19 |
| GDO2 | GPIO25 (receive) |

## Flashing

1. Copy `esp32-cc1101-rf-proxy-minimal.yaml` or `esp32-cc1101-rf-proxy-full.yaml` to your ESPHome config folder.
2. Change the name in `substitutions` if you like, and the pins if your board isn't a WROOM-32 DevKit.
3. Add the entries below to your `secrets.yaml`.
4. Flash it from the ESPHome dashboard, over USB the first time.

```yaml
api_encryption_key: "<your-api-encryption-key>"
wifi_ssid: "<your-wifi-ssid>"
wifi_password: "<your-wifi-password>"
```

## What you get in Home Assistant

- **RF Receiver** and **RF Transmitter**, the entities HAIR uses. Both tell Home Assistant they can tune 300 to 928 MHz.
- **Listen frequency**, where the receiver is listening. You can set it here, and from Home Assistant 2026.12 also from the receiver's pill in HAIR's Sniffer. The CC1101 can't tune 348 to 387 or 464 to 779 MHz, so a number in those gaps is refused and the old one stays. HAIR's "Other..." box takes anything from 300 to 928, because the receiver declares one range; a number in a gap is refused by the device, which stays where it was. It goes back to 433.92 after every restart.
- In full only: **RX attenuation**, which turns the receiver down so it only hears things that are close. Leave it at 0dB unless a neighbor's remote keeps showing up.
- **Debug capture log**, off by default. Turn it on to see every capture in the ESPHome log, and turn it off again after: on a busy frequency it's a lot of text.
- In full only: Wi-Fi signal, uptime, free memory, reset reason and a restart button.

## Receiver timing

The receiver uses the same timing as the other HAIR ESP32 configs: `clock_resolution: 400000` and `idle: 80ms`, so a remote that repeats its code with short gaps arrives as one whole press. It also gets `receive_symbols: 384` and `rmt_symbols: 384`, because ESPHome's default of 192 cuts a long press. The original ESP32 has 512 symbols of RMT memory for every channel together, so the transmitter gets the other 128. [Receiver timing](../../docs/receiver-timing.md) explains the numbers.

## Things to know

- Some frequencies are just noisy. Around 440 and 400 MHz there can be junk most of the day, and it can drown out a real remote. 433.92 and 315 are usually quiet. The Sniffer filters most of it, but not all.
- A send goes out on the frequency HAIR asks for. The CC1101 retunes, sends, and goes back to the Listen frequency. A send asked for in one of the gaps (348 to 387 or 464 to 779 MHz) is refused in the ESPHome log and nothing goes out. HAIR knows the CC1101's gaps and refuses such a send before it leaves. Anything else that sends through Home Assistant is still told it went out, because Home Assistant only knows the 300 to 928 range, and only the ESPHome log shows the refusal. A send with no frequency goes out on the Listen frequency, wherever you last set it. Only send on frequencies that are legal where you live.
- **If you flashed the earlier `esp32-cc1101-rf-proxy.yaml`:** it sent only on `tx_frequency`. That substitution is gone. Take the new file, copy over your name and pins, and flash it; nothing else changes. HAIR's sends now go out where the remote was heard.
- Rolling-code remotes, such as most car keys, modern garage doors and gates, send a different code on every press. This board hears them, and HAIR keeps their codes but never sends one. [Radio remotes](../../docs/rf.md) has the details.
- Range depends a lot on the antenna and the module. This config was tested with one module, matched for 433 MHz. It heard a Broadlink RM4 Pro in the next room at 433.92, and remotes at 303.875 and 315. A garage remote at 390 MHz was only heard from about 10 cm. Buy the module matched to your remotes' band: a 315 MHz CC1101 for 300 to 348 MHz, a 433 MHz one for 387 to 464 MHz. A remote at 390 sits between them, and a 433 module hears it only up close.
- It sends at 0 dBm (`output_power`). That reaches across a room at 433.92. At 315 a 433 MHz module is weak enough that a Broadlink in the same room didn't pick it up.

## Tested with

| | |
|---|---|
| HAIR | 1.6.0 |
| Home Assistant | 2026.12.0b2 |
| ESPHome | 2026.11.2 |
| Last verified | 2026-12-03 |
| Board | ESP32-WROOM-32 DevKit + Ebyte E07-M1101D |
| Variant run on hardware | full: with Listen at 433.92, a 433.92 MHz send was heard by another receiver; a 315 MHz send was heard by a receiver tuned to 315, which did not hear the same code sent at 433.92; the receiver then heard another board's 433.92 send whole; a send asked for at 360 MHz was refused with nothing on the air (minimal: `esphome config` and compile only) |
