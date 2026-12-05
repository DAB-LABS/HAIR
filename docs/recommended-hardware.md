# Recommended IR and RF hardware for HAIR

HAIR does not talk to IR or RF hardware directly. It sits on Home Assistant's native `infrared` and `radio_frequency` platforms, so any emitter, transmitter or receiver that adopts either platform works. The devices below are curated picks we have tested or partnered on, ordered by typical spend and job.

Use this page to choose what to buy. Ready-made ESPHome configs live under [`esphome/`](../esphome/).

Power proxies from a wall adapter, not a TV's USB port; most TVs cut USB power when they turn off.

**For RF remotes**, two boards here have RF configs: the [Athom RF IR Remote](#medium-tier-athom-rfir-remote-made-for-esphome) at 433.92 MHz, and the [ESP32 + CC1101](#diy-rf-esp32--cc1101) build, which tunes from 300 to 928 MHz. HAIR hears an ESPHome RF receiver from Home Assistant 2026.12, and sends RF from Home Assistant 2026.11. On Home Assistant 2026.11 an ESPHome board shows its RF transmitter but not its RF receiver, and nothing says why; updating Home Assistant brings the receiver in, with no need to reflash. RF in HAIR is beta.

## Quick pick

| Tier | Device | Vendor | Best for | Typical price | Buy | HAIR / ESPHome status | Config |
|---|---|---|---|---|---|---|---|
| Low (~$10) | Seeed XIAO Smart IR Mate | Seeed Studio | Single room, DIY / close-proximity puck | $10.90 (10+ $10.50) | [seeedstudio.com](https://www.seeedstudio.com/XIAO-Smart-IR-Mate-p-6492.html?c=qtEeMJf) | Configs in-repo (minimal + full) | [`esphome/xiao-ir-mate/`](../esphome/xiao-ir-mate/) |
| Medium (~$20) | Athom RF·IR Remote (Made for ESPHome) | Athom | Everyday Proxy (TX+RX in one box), IR plus 433 MHz RF | ~$19.50 | [athom.tech](https://www.athom.tech/blank-1/esphome-rf433-ir-remote-controller) | Configs in-repo (minimal + full); Athom's product page links to HAIR | [`esphome/athom-rf-ir-remote/`](../esphome/athom-rf-ir-remote/) |
| DIY RF | ESP32 + CC1101 | Build it yourself | RF remotes from 300 to 928 MHz, hear and send | Parts only | Any ESP32-WROOM-32 dev board and a CC1101 module | Configs in-repo (minimal + full) | [`esphome/esp32-cc1101-rf-proxy/`](../esphome/esp32-cc1101-rf-proxy/) |
| High / prosumer | KinCony KC868-AGv3 | KinCony | Power user IR (+ RF hardware on board) | Bundle A $45 / Bundle B $50 | [Marketing](https://www.kincony.com/esp32s3-smart-ir-rf-controller.html) · [Shop](https://shop.kincony.com/products/esp32-s3-smart-ir-rf-controller-kincony-kc868-agv3) | Config in repo, validated with `esphome config`, hardware verification pending | [`esphome/kincony-kc868-agv3/`](../esphome/kincony-kc868-agv3/) |
| Earlier model | KinCony KC868-AG | KinCony | IR + 433 MHz RF in one puck, original ESP32 | $35 (sold out when checked 2026-10-03) | [Marketing](https://www.kincony.com/esp32-rf-ir-gateway.html) · [Shop](https://shop.kincony.com/products/kc868-ag-esp32-433mhz-rf-and-ir-gateway) | No in-repo config yet; the receiver values in `docs/receiver-timing.md` apply | None in-repo ([ESPHome YAML (forum)](https://www.kincony.com/forum/showthread.php?tid=2329)) |
| Multi-zone | KinCony AG8 | KinCony | Restaurants / multi-TV: 8 independent IR sender ports | Bundle A $40 / Bundle B $41 (board + 8 IR tubes) | [Marketing](https://www.kincony.com/esp32-s3-smart-ir-controller.html) · [Shop](https://shop.kincony.com/products/kincony-ag8-esp32-s3-smart-ir-controller) | DIN-rail 8-TX board; ESPHome demo enables 4 TX (see caveat); full 8 independent via KinCony KCS | [ESPHome YAML (forum)](https://www.kincony.com/forum/showthread.php?tid=5889) |

Prices checked from the linked shops around 2026-09-26 and can move.

---

## Low tier: Seeed XIAO Smart IR Mate

**Who it's for.** Someone who wants a finished, no-solder IR Proxy for one room or a desk setup. Close-range DIY tier in the HAIR hardware ladder.

**Form factor.** Housed round puck, about **65 mm diameter × 19 mm tall** (not a bare XIAO board). Matte enclosed shell.

**IR hardware.** 3× high-power IR LEDs for **360°** coverage plus 1× high-sensitivity IR receiver. Also touch pad, vibration motor, status LED, reset. Ships as an ESPHome ready-made project (pre-flashed per Seeed's listing).

<img src="../images/hardware/xiao-ir-mate-inside.jpg" alt="XIAO Smart IR Mate opened: XIAO ESP32C3 on its carrier board with three IR LEDs, the IR receiver, vibration motor and RGB LED, and the touch pad lead running to the lid" width="560">

*Photo: DAB-LABS. The puck opened: XIAO ESP32C3 on the carrier, three IR LEDs, receiver, vibration motor, RGB LED, and the touch pad lead to the lid.*

**Price / buy.** **$10.90** USD (qty 10+ **$10.50**), in stock when last checked.  
https://www.seeedstudio.com/XIAO-Smart-IR-Mate-p-6492.html?c=qtEeMJf · SKU `109990586` · affiliate/coupon `qtEeMJf`

**HAIR status.** Ready-made configs in-repo: [`esphome/xiao-ir-mate/`](../esphome/xiao-ir-mate/) (minimal + full).

---

## Medium tier: Athom RF·IR Remote (Made for ESPHome)

**Who it's for.** The default "regular user" Proxy: commercial enclosure, IR TX+RX, plus 433 MHz RF. HAIR uses IR and RF: the minimal config hears 433.92 MHz remotes, and the full config hears and sends them.

**Form factor.** Compact commercial remote / Proxy enclosure with built-in IR LED, IR receiver, RF, status LED, and button.

<img src="../images/hardware/athom-rf-ir-remote-board-front.jpg" alt="Athom RF IR Remote circuit board, component side: ESP32-WROOM-32E module, IR LEDs, two red LEDs, the RF coils and the USB-C port" width="420">

*Photo: DAB-LABS. Component side: ESP32-WROOM-32E module, IR LEDs, two red LEDs and the RF coils, USB-C at the top.*

<img src="../images/hardware/athom-rf-ir-remote-board-back.jpg" alt="Athom RF IR Remote circuit board, back side: silkscreen JW-IRREMOTE RF-PCB-V2.0 20260128 www.athom.tech, the BOOT GND RXD TXD 3V3 header and the RF pads" width="420">

*Photo: DAB-LABS. Back side: the BOOT / GND / RXD / TXD / 3V3 header is where a USB serial adapter goes if you flash it by wire.*

**Price / buy.** Listed around **$19.50** on Athom's product page (other price chips on the page may reflect bundles or options -- confirm at checkout).  
https://www.athom.tech/blank-1/esphome-rf433-ir-remote-controller

**HAIR status.** Athom's product page recommends this integration with a link to `https://github.com/DAB-LABS/HAIR`. Ready-made configs in-repo: [`esphome/athom-rf-ir-remote/`](../esphome/athom-rf-ir-remote/) (minimal + full).

**RF versions.** HAIR hears the 433 MHz receiver from Home Assistant 2026.12, and sends through the 433 MHz transmitter (full config) from Home Assistant 2026.11. On Home Assistant 2026.11 the board shows its 433MHz RF Transmitter and no RF receiver, and nothing says why; with the minimal config it shows no RF entity at all. Update Home Assistant and the receiver appears, with no need to reflash. The radio is fixed at 433.92 MHz.

---

## DIY RF: ESP32 + CC1101

**Who it's for.** Anyone with RF remotes on bands other than 433.92 MHz, or who wants one RF board that both hears and sends across most sub-GHz bands, and doesn't mind soldering eight wires. It's a recommended DIY path for RF in HAIR, not the only one.

**What it is.** An ESP32-WROOM-32 dev board and a CC1101 module, wired together. It listens anywhere from 300 to 348, 387 to 464 and 779 to 928 MHz, set from its Listen frequency, which HAIR shows and changes on the receiver's pill in the Sniffer. It sends on the frequency HAIR asks for, retuning for each send, and HAIR refuses a send in the chip's gaps before it goes out. RF only, no IR, and no case.

**Which module.** Buy the CC1101 module matched to your remotes' band: a 315 MHz module for 300 to 348 MHz, a 433 MHz one for 387 to 464 MHz. A remote at 390 MHz, such as some garage door remotes, sits between them, and a 433 MHz module hears it only up close. The configs were tested with an Ebyte E07-M1101D, a 433 MHz module, which also hears 315 and 303.875 MHz, at shorter range.

**Versions.** HAIR hears it from Home Assistant 2026.12 and sends through it from Home Assistant 2026.11. On Home Assistant 2026.11 the board shows its RF Transmitter and no RF Receiver, and nothing says why; update Home Assistant and the receiver appears, with no need to reflash. Both configs need ESPHome 2026.11.0 or later.

**HAIR status.** Configs in-repo, with wiring and flashing steps: [`esphome/esp32-cc1101-rf-proxy/`](../esphome/esp32-cc1101-rf-proxy/) (minimal + full).

---

## High / prosumer tier: KinCony KC868-AGv3

**Who it's for.** Power users who want a KinCony IR Controller with ESPHome / Home Assistant paths and optional RF hardware.

**Form factor.** KinCony KC868-series controller board (see product photos on the marketing page); not the same SKU as the AG8 DIN 8-port board below.

<img src="../images/hardware/kincony-kc868-agv3-angled.jpg" alt="KinCony KC868-AGv3 closed: a black rounded-square puck with a home button on top" width="360">

*Photo: KinCony, from the product page (https://www.kincony.com/esp32s3-smart-ir-rf-controller.html).*

<img src="../images/hardware/kincony-kc868-agv3-board.jpg" alt="KinCony KC868-AGv3 opened: blue KINCONY-AGV3-V10 board with the ESP32-S3 module, a ring of IR LEDs, RF modules and a buzzer" width="420">

*Photo: KinCony, from the product page (https://www.kincony.com/esp32s3-smart-ir-rf-controller.html).*

**Price / buy.** Shop bundles (when last checked): **Bundle A $45** (AGv3 + USB-C cable), **Bundle B $50** (AGv3 + USB-C + two IR cables).  
Marketing: https://www.kincony.com/esp32s3-smart-ir-rf-controller.html  
Shop: https://shop.kincony.com/products/esp32-s3-smart-ir-rf-controller-kincony-kc868-agv3

**HAIR status.** KinCony's AGv3 marketing page carries **"Works with HAIR"** plus the GitHub URL. Config in repo: [`esphome/kincony-kc868-agv3/`](../esphome/kincony-kc868-agv3/) (minimal, IR only), validated with `esphome config`, hardware verification pending. The board has 433 MHz RF hardware, but there is no RF config for it yet.

The config carries the receiver values from [Receiver timing](receiver-timing.md) (`clock_resolution: 400000` with `idle: 80ms`, and `receive_symbols: 384` so the longest air-conditioner presses arrive whole); a KC868-AGv3 (ESP32-S3) user ran into the 32,767 us `idle` ceiling this week without them.

**Pins** (from KinCony's AGv3 pin definition, https://www.kincony.com/forum/showthread.php?tid=9468):

| Function | GPIO |
|---|---|
| IR receiver | GPIO1 |
| IR sender, on board (7 IR tubes inside the box) | GPIO47 |
| IR extension ports 1 and 2 | GPIO43, GPIO44 |
| RF433 sender / receiver | GPIO2 / GPIO9 |
| Buzzer | GPIO21 |

The receiver pin is active-low on this board, so `inverted: true` with a pullup is what works; that is the setting in Simon's config below, working on his unit in the video.

**Walkthrough.** [Now IR Proxy is Easy with the Kincony IR Gateway and ESP Home!](https://www.youtube.com/watch?v=LqFLHZzLR54) by Simon Says Home Assistant (5:53, 2026-10-03) sets this board up as an ESPHome IR proxy. The board diagram shown in the video is KinCony's image of the earlier KC868-AG; the device being set up is the AGv3, as its label shows.

---

## Earlier model: KinCony KC868-AG

**Who it's for.** Anyone who already owns one or finds one in stock. It is KinCony's earlier ESP32 version of the same puck; the KC868-AGv3 above is the ESP32-S3 version.

**Chip.** Original ESP32 module, not the S3 (KinCony's page: "designed KC868-AG by ESP32 module"; the board is marked KC868-AG-V1.2).

**IR hardware.** A ring of IR LEDs on the board for 360° coverage and one IR receiver, plus a 433 MHz RF sender and receiver and a buzzer. The IR LEDs are on the board; there are no sockets for external IR leads.

**Pins** (from KinCony's KC868-AG pin definition, https://www.kincony.com/forum/showthread.php?tid=1667):

| Function | GPIO |
|---|---|
| IR receiver | IO23 |
| IR sender | IO2 |
| RF433 sender / receiver | IO22 / IO13 |
| Buzzer | IO4 |

**Price / buy.** **$35** on KinCony's shop, listed as sold out when checked on 2026-10-03.  
Marketing: https://www.kincony.com/esp32-rf-ir-gateway.html  
Shop: https://shop.kincony.com/products/kc868-ag-esp32-433mhz-rf-and-ir-gateway

**HAIR status.** No in-repo config yet; the receiver values in [Receiver timing](receiver-timing.md) apply (`clock_resolution: 400000` with `idle: 80ms`, and a receive buffer for long presses, which on this original ESP32 with IR and RF means the IR and RF receivers share the RMT memory as on the Athom). KinCony's ESPHome YAML: https://www.kincony.com/forum/showthread.php?tid=2329 · Pin map: https://www.kincony.com/forum/showthread.php?tid=1667

---

## Multi-zone: KinCony AG8 (8-channel IR sender)

**Who it's for.** Multi-TV / multi-zone installs (bars, restaurants, whole-home emitter plants) where each zone needs its own IR lead.

**Form factor.** **DIN-rail** PCB, about **83×100 mm**, removable screw terminals. Industrial board, not a consumer puck.

<img src="../images/hardware/kincony-ag8-front.jpg" alt="KinCony AG8 straight on: DIN-rail case with Ethernet, RS232, RS485, GPIO and IR receiver terminals at the top and the eight IR sender terminals at the bottom" width="420">

*Photo: KinCony, from the product page (https://www.kincony.com/esp32-s3-smart-ir-controller.html).*

<img src="../images/hardware/kincony-ag8-angled.jpg" alt="KinCony AG8 at an angle with its Wi-Fi antenna fitted and the green IR sender terminal blocks in front" width="420">

*Photo: KinCony, from the product page (https://www.kincony.com/esp32-s3-smart-ir-controller.html).*

**I/O (from KinCony).**

- Power: **DC 9-24 V**
- **8× IR sender** terminals (extend with IR tubes / cable; KinCony shows shielded wire and CAT5 extension, long runs claimed)
- **1× IR receiver**
- **Ethernet** (W5500) and **Wi-Fi**
- RS485, RS232, free GPIOs

**Price / buy.** **Bundle A $40** (AG8 board), **Bundle B $41** (AG8 + 8 IR tubes).  
Marketing: https://www.kincony.com/esp32-s3-smart-ir-controller.html  
Shop: https://shop.kincony.com/products/kincony-ag8-esp32-s3-smart-ir-controller

### Hookup (physical)

1. Mount on DIN rail.
2. Wire **9-24 V DC** to the power terminals.
3. Plug each **IR emitter tube** into one of the eight sender terminals; aim each tube at that zone's gear. (Bundle B includes eight tubes.)
4. Network: Ethernet to the LAN, and/or Wi-Fi once configured.

### Firmware / Home Assistant

Two supported paths:

**KinCony KCS v3 (all 8 ports independent).** Flash the KCS BIN with Espressif's `flash_download_tool` over USB (ESP32-S3, USB load mode). Join Ethernet or the open Wi-Fi AP, open the web UI (`admin` / `admin` by default per KinCony's KCS guide), learn/send IR with **TX channel** = tube 1-8. MQTT auto-discovery into Home Assistant.  
Guide: https://www.kincony.com/how-to-use-kcsv3-firmware-esp32-board.html

**ESPHome (HA native `infrared` / HAIR-friendly).** Use KinCony's demo YAML: https://www.kincony.com/forum/showthread.php?tid=5889 · Pin map: https://www.kincony.com/forum/showthread.php?tid=5888

| Function | GPIO |
|---|---|
| IR RX | IO48 |
| IR TX1 to TX8 | IO9, IO10, IO11, IO12, IO13, IO14, IO21, IO47 |

The published ESPHome demo **enables transmitters 1-4** and leaves 5-8 commented out.

**Caveat: 4 vs 8 under ESPHome.** KinCony states that on ESP32-S3 with ESPHome's `remote_transmitter`, **four IR senders work at the same time**, and points at the ESPHome remote transmitter docs. With **KCS v3**, they state you can use **all eight** IR senders independently. For restaurant-style "each TV its own port" under ESPHome alone, plan on the four-TX limit (or sequential/zoned design) unless/until a HAIR-tested config documents a safe eight-TX approach. Prefer **KCS** when you need eight independent zones today.

Schematic: https://www.kincony.com/download/AG8-schematic.pdf

No `esphome/kincony-ag8/` folder in this repo yet. A board without an in-repo config still needs the receiver values from [Receiver timing](receiver-timing.md) (`clock_resolution: 400000` with `idle: 80ms`, and a receive buffer for long presses); a KC868-AGv3 (ESP32-S3) user ran into the 32,767 us `idle` ceiling this week.

---

## Also works (generics / other platforms)

These are not partnership SKUs, but HAIR will drive them once they expose HA's `infrared` platform (or a pluckable blaster path):

| Path | Notes |
|---|---|
| Generic ESP32 + IR LED / receiver | DIY wiring: [`esphome/generic-esp32-c3/`](../esphome/generic-esp32-c3/), [`esphome/generic-esp32-doit/`](../esphome/generic-esp32-doit/) |
| M5Stack IR Unit | In-repo config: [`esphome/m5stack-ir-unit/`](../esphome/m5stack-ir-unit/) |
| ESP32 + CC1101 (RF) | DIY RF receiver and transmitter, 300 to 928 MHz receive and send with gaps, sends where HAIR asks: see [DIY RF: ESP32 + CC1101](#diy-rf-esp32--cc1101) above |
| Broadlink RM series | Core Broadlink integration; **pluck** only codes already learned into HA (`remote.learn_command`), not Broadlink-app cloud codes |
| Tuya Local IR blasters | TX + **pluck** where supported |
| SMLIGHT Ultima | Native RX since HA 2026.7 (see main README requirements table) |
| MQTT IR hubs | TX/RX since HA 2026.8; many only listen inside a short learn window |

Upstream flash ideas (not HAIR-maintained): [esphome/infrared-proxies](https://github.com/esphome/infrared-proxies), [Seeed-Studio/xiao-esphome-projects](https://github.com/Seeed-Studio/xiao-esphome-projects).

---

## Sources (public)

- Seeed XIAO Smart IR Mate product page (price, dimensions, 3× IR LED + receiver): https://www.seeedstudio.com/XIAO-Smart-IR-Mate-p-6492.html?c=qtEeMJf
- Athom RF433 IR Remote Controller product page: https://www.athom.tech/blank-1/esphome-rf433-ir-remote-controller
- KinCony KC868-AGv3 marketing + shop bundles: https://www.kincony.com/esp32s3-smart-ir-rf-controller.html · https://shop.kincony.com/products/esp32-s3-smart-ir-rf-controller-kincony-kc868-agv3
- KinCony KC868-AG marketing + shop + pin/YAML links: https://www.kincony.com/esp32-rf-ir-gateway.html · https://shop.kincony.com/products/kc868-ag-esp32-433mhz-rf-and-ir-gateway · forum tids 1667 / 2329
- KinCony AG8 marketing + shop + pin/YAML/KCS links: https://www.kincony.com/esp32-s3-smart-ir-controller.html · https://shop.kincony.com/products/kincony-ag8-esp32-s3-smart-ir-controller · forum tids 5888 / 5889 · https://www.kincony.com/how-to-use-kcsv3-firmware-esp32-board.html
- ESPHome `remote_transmitter` (RMT-backed TX on ESP32 variants): https://esphome.io/components/remote_transmitter/
- KinCony KC868-AGv3 pin definition: https://www.kincony.com/forum/showthread.php?tid=9468
- In-repo config index: [`esphome/README.md`](../esphome/README.md)
- Receiver settings for any ESP32 board: [`receiver-timing.md`](receiver-timing.md)
