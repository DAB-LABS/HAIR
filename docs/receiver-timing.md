# Receiver timing for ESPHome IR receivers

**If you flashed one of HAIR's ESPHome configs, you don't need to change anything on this page.** The settings it describes are already in them.

An air conditioner remote doesn't send one quick blip the way a TV remote does. One press is a long message, often sent in two or three pieces with short pauses in between. Out of the box, ESPHome takes the first pause as the end of the message and stops listening, and it only has room for about two thirds of the longest presses. So HAIR was getting part of a button press and treating it as a different button. If you ever saw one air conditioner button show up as two or three different codes, this was why.

The configs fix both problems: the receiver waits a little longer before it decides a press is over, and it has room to hold the whole thing. On a real Athom board, a Daikin press that used to get cut off now arrives in one piece.

## Building your own config?

Then these lines need to go in your `remote_receiver`, whatever else your config does. Without them, air conditioner presses get chopped up or cut short:

```yaml
remote_receiver:
  clock_resolution: 400000
  idle: 80ms
  receive_symbols: 384      # every ESP32
  rmt_symbols: 384          # original ESP32 only; on other chips leave it out, unless you add a second receiver (see the hold receiver below)
```

A few cases are different. If your board is an original ESP32 that also has an RF receiver and transmitter, like the Athom RF IR Remote, use 320 instead of 384 for both buffer lines, so the RF side keeps enough room to work (the [Athom full config](../esphome/athom-rf-ir-remote/) shows how). The [ESP32 + CC1101 radio proxy](../esphome/esp32-cc1101-rf-proxy/) uses the same timing for its radio receiver, so a remote that repeats its code with short gaps arrives as one whole press, with `receive_symbols: 384` and `rmt_symbols: 384` for the receiver and `rmt_symbols: 128` for its transmitter. An ESP32-S2 cannot hold the longest presses at all; the receive buffer section below explains why. And if you want to change any of these numbers, read the rest of this page first: most other values look fine when you check the config, then misbehave on the device.

## Held buttons

Every HAIR trigger has a Button entity that tells Home Assistant when a button was pressed, held, and released. How soon it can say "held" depends on the receiver, because a receiver only hands a capture over after it has heard `idle` of silence.

On the configs on this page (`idle: 80ms`):

- **Told while you hold, about half a second in:** NEC remotes (most TVs, sound bars and cheap remotes), RC5 and RC6 remotes. They pause long enough between repeats for each repeat to arrive on its own.
- **Told when you let go:** remotes that repeat with shorter pauses, such as Samsung, Sony, JVC and RCA remotes, and most RF keyfobs on an ESPHome radio receiver. The whole hold arrives as one capture after the button comes up, so HAIR reports Held when the capture arrives and Released a quarter of a second later. Home Assistant's Button held still fires once, and Button hold ended fires straight after; a repeat Interval gets a step at most. Held is easiest to see in the logbook, or in the Button entity's history, which list every event with its time; the entity's card only shows the last one. That is a limit of how these receivers deliver, not a setting in HAIR.
- **With a hold receiver, told while you hold, for Samsung, Sony and JVC remotes:** a board with room for it can carry a second infrared receiver on the same pin with `idle: 10ms`, its entity named "IR Hold Receiver". HAIR uses it only to time held buttons: Held about half a second in, Released when you let go (a quarter of a second after the main receiver's capture, or 1.2 s after the hold receiver's last repeat if that capture never comes), and the hold's length counted from its repeats, however long the hold. Each press still counts once, from the main receiver. On an ESPHome board with one infrared receiver, its pill in the Sniffer shows a grey stopwatch that links here.
- **RF remotes on a receiver that hands over each frame on its own** (the Athom's 433 MHz receiver): HAIR collects a held key's frames for a second and a half at a time, so Held is told about a second and a half in, and Released soon after you let go. A rolling-code remote (KeeLoq, Somfy RTS, Security+ 1.0) held that long shows Released about three seconds after the press began, whenever you let go, because HAIR sets the repeats of a rolling code aside.

In a room with no air conditioner, a receiver on ESPHome's default clock (`clock_resolution: 1000000` with `idle` up to 32 ms, the first row under Alternatives below) also hears Samsung remotes while you hold. Sony and JVC remotes pause for less than 25 ms, so they need ESPHome's 10 ms default to be heard while held, and RCA remotes pause for less than that. Neither setting suits a room with an air conditioner, whose remote then arrives in pieces.

### A hold receiver: both at once

One receiver can't both keep an air conditioner press whole and hand over each repeat of a held Samsung or Sony button, but two on the same pin can. The second one, the hold receiver, ends a capture after 10 ms of silence, so it hands HAIR every repeat while the button is down; the first keeps its 80 ms and still hears long presses whole. Remotes that pause between 10 and 80 ms between repeats gain from it: Samsung, Sony, JVC and Kaseikyo (Panasonic). RCA remotes pause for less than its 10 ms, so their holds still arrive when you let go. NEC, RC5 and RC6 remotes are already told while you hold.

HAIR uses a hold receiver only to time held buttons, never as presses. It turns hold timing on by itself when the receiver's own name in its config has the word "hold" (the name ESPHome gives it, not one you give it in Home Assistant) and its device has exactly one other infrared receiver; a stopwatch on its pill in the Sniffer shows it, and a click turns it off. Turned off, it is one more receiver and HAIR hears every press twice.

Every HAIR config with an IR receiver has one, except the [Athom full config](../esphome/athom-rf-ir-remote/), where it is a commented-out block because that board has no RMT memory to spare (the table below has each board's budget). During a hold a hold receiver reports about ten captures a second, so its entity's history fills fast; [exclude it from Home Assistant's recorder](rf.md#keep-receivers-out-of-home-assistants-history) if you don't want those rows. To add one to a config of your own:

```yaml
remote_receiver:
  - id: ir_receiver
    pin:
      number: GPIO33          # your IR receiver pin
      inverted: true
      allow_other_uses: true
    # ... the lines above: clock_resolution, idle 80ms, the buffer
  - id: ir_hold_receiver
    pin:
      number: GPIO33          # the same pin
      inverted: true
      allow_other_uses: true
    clock_resolution: 400000
    idle: 10ms
    receive_symbols: 64
    rmt_symbols: 64           # one block: 64 on the original ESP32 and S2, 48 on the S3 and C3 (and set the main receiver's too, see below)

infrared:
  - platform: ir_rf_proxy
    name: IR Hold Receiver
    receiver_frequency: 38kHz
    remote_receiver_id: ir_hold_receiver
```

10 ms is longer than any space inside a frame (the 4.5 ms leader of NEC and Samsung is the longest) and shorter than the pause between repeats, which is shortest on Sony and JVC remotes, at roughly 13 to 20 ms. If a JVC remote's hold ever arrives as one capture, try 8 ms; below about 6 ms a frame can split. The hold receiver needs its own RMT channel and one block of memory, so it only fits where the chip has one to spare (see the table below).

## From my barber 💈

You don't need any of this to use the lines above. It's here for anyone who wants to know why each line is there, or needs to change one. The short version of each section is the bold line at the top.

### What `idle` does

**In plain terms: `idle` is how long the receiver waits in silence before it decides you're done pressing.**

A receiver hands over a capture once the line has been silent for `idle`. ESPHome's default is 10 ms. That suits TV remotes, whose frames are short and whose gaps between frames are long, but an air conditioner sends one press as several frames with short silences between them: a Daikin press carries about 35 ms of silence in the middle of it, and Mitsubishi Electric 144-bit remotes leave 11 to 17 ms between their two frames. At 10 ms the receiver closes the capture inside those gaps, so one press arrives as two or three codes, and HAIR sees each piece as a different signal.

Raising `idle` above the longest gap inside a message fixes that. The cost of going too high is the reverse: hold a button down and the repeats start arriving as one long capture instead of separate presses. HAIR's decoders split a merged capture back into frames, so a value comfortably above the gap is a safe place to sit.

### The hardware ceiling

**In plain terms: the chip can only time a silence up to a fixed length, and ESPHome refuses any `idle` longer than that.**

On the ESP32 family the receiver is the RMT peripheral, and it times silence with a counter that has a fixed maximum: 32,767 ticks on the ESP32-C3, S3, C6 and H2, and 65,535 ticks on the original ESP32 and the S2. ESPHome's default receiver clock is 1 MHz, one tick per microsecond, so the longest `idle` it accepts is about 32 ms on a C3 or S3 and 65 ms on an original ESP32. Ask for more and `esphome config` stops with:

```
config 'idle' exceeds the maximum value of 32767us.
```

On an original ESP32 the number in the message is `65535us`. HAIR's configs set `idle: 100ms` from 0.15.0 until this was fixed, so on current ESPHome every ESP32 config that set it failed validation.

### Why `clock_resolution` is the lever

**In plain terms: the receiver measures time in ticks. Make each tick longer and the same count covers a longer silence, but only a few tick lengths are safe to use.**

ESPHome scales that ceiling by the receiver clock: a slower clock means longer ticks, and the same 32,767 ticks cover more time. At 500,000 Hz the C3 ceiling is 65 ms, at 250,000 Hz it is 131 ms. The validator checks only that ceiling, and two things it does not check rule out most values.

**ESPHome converts ticks to microseconds with whole numbers.** The conversion in `esphome/components/remote_base/remote_base.h` is:

```cpp
const uint32_t ticks_per_ten_us = this->clock_resolution_ / 100000u;
return (ticks * 10) / ticks_per_ten_us;
```

Only multiples of 100,000 Hz divide evenly. At 250,000 Hz the first line gives 2 ticks per 10 us where the truth is 2.5, so every mark and space is reported 25 percent too long: a 560 us NEC mark arrives as 700 us, right at the edge of the receiver's own tolerance, and HAIR would store and replay the stretched timings. The validator accepts such a value without a word.

**The original ESP32 cannot divide its receiver clock below 312,500 Hz.** Each receive channel divides the 80 MHz APB clock by at most 256 (ESP-IDF v5.5, `hal/esp32/include/hal/rmt_ll.h`). Anything under 80 MHz / 256 = 312,500 Hz asks for a divider the hardware does not have, and the board either stops at boot on a failed check or runs the receiver at a different speed from the one ESPHome assumes.

**On the C3, S3, C6 and H2 the clock is shared.** Every RMT channel on these chips runs from one group clock; only the original ESP32 and the S2 give each channel its own. An LED strip driven by `esp32_rmt_led_strip` starts before the receiver and sets that group clock to the chip's full RMT clock, 80 MHz on the C3, S3 and C6 and 32 MHz on the H2. The receiver is then held to the same divider limit of 256, which puts the floor at 312,500 Hz on the C3, S3 and C6 and 125,000 Hz on the H2. Below it, the receiver fails to start and the log shows `channel prescale out of the range`. On a board without an LED strip the receiver starts first and lower values work, but they break the day someone adds one.

### The chosen pair: 400000 and 80 ms

**In plain terms: 400,000 is the clock setting that keeps measurements accurate, works on every ESP32, and still lets the receiver wait long enough for an air conditioner.**

400,000 Hz is a multiple of 100,000, so the conversion has no scaling error: a tick is 2.5 us, and the whole-number arithmetic rounds a pulse down by at most half a microsecond. It divides an 80 MHz clock by 200 and the H2's 32 MHz clock by 80, so it is legal on every ESP32 whatever else shares the clock. The ceiling becomes 81.9 ms on the C3, S3, C6 and H2, and 163.8 ms on the original ESP32 and the S2.

80 ms sits under the lower of those, so one value works on every board, and it clears the longest air-conditioner gap we know of (Daikin, about 35 ms) by more than double. A 2.5 us tick is around 1 percent of the shortest pulses HAIR decodes.

### The receive buffer: `rmt_symbols` and `receive_symbols`

**In plain terms: the receiver has a fixed amount of room to hold one press. ESPHome's default is too small for the longest air conditioner presses, so the configs give it more.**

A capture is stored as RMT symbols, one mark and the space after it per symbol, so a capture can never hold more mark-and-space pairs than the receiver has room for. ESPHome's defaults hold 192, and that is not enough for several air conditioners. These are whole presses as HAIR's field packs store them; with `idle: 80ms` every frame of one press arrives in the same capture, so the whole press is what has to fit:

| Family | Pairs in one press |
|---|---|
| Daikin 152 | 293 |
| Mitsubishi Electric 144 | 292 |
| TCL 112 | 228 |
| Daikin 216, Panasonic 216 | 220 |
| Mitsubishi Heavy 160 and every other family HAIR reads | 162 or fewer |

Across 80,642 distinct air conditioner codes in the public SmartIR code collections, the longest press of any family HAIR reads is 294 pairs. 21,112 codes need more than 192, 395 need more than 320, and 1 needs more than 384.

On a receiver that runs out of room, the capture simply stops: the rest of the press is lost, nothing shows in the log at ESPHome's default level, and HAIR receives a code that ends partway through a frame. A test receiver on an original ESP32 with ESPHome's defaults cut every capture at 193 pairs, so not one whole Daikin 152, Panasonic 216 or TCL 112 press arrived.

Which setting decides the limit depends on the chip:

- **On the original ESP32 and the S2, the limit is the receiver's share of the RMT memory, `rmt_symbols`.** These chips cannot move received symbols out of the RMT memory while a capture is still arriving, so a capture ends when that memory is full. `receive_symbols` has to be at least as large.
- **On the S3, C3, C6 and H2, the limit is `receive_symbols`.** These chips copy the RMT memory into the receive buffer in halves while the capture arrives, so `rmt_symbols` only sets the size of those halves and the capture can be as long as the buffer. With one receiver, leave `rmt_symbols` at its default there. With two, set it on both: the default gives the first receiver every receive block (192 on the S3, 96 on the C3), and the second fails at boot.

`receive_symbols` is a slot in ordinary RAM, 4 bytes per symbol, so 384 takes about 1.5 KB. ESPHome carves it out of the receiver's existing capture buffer (`buffer_size`, 10,000 bytes on the ESP32), so the board does not need more memory unless that buffer was made smaller.

`rmt_symbols` is different: it comes out of RMT memory every RMT channel on the chip shares, and it is the reason the original ESP32 needs care.

| Chip | RMT memory | Receive limit | Room for a receiver |
|---|---|---|---|
| Original ESP32 | 512 symbols, 8 blocks of 64, shared by every transmitter, receiver and RMT LED strip | `rmt_symbols` | 448 with one IR transmitter; the configs use 384 |
| ESP32-S2 | 256 symbols, 4 blocks of 64, shared | `rmt_symbols` | 192 with one transmitter, which cannot hold the longest presses at all |
| ESP32-S3 | 4 receive blocks of 48 | `receive_symbols` | as large as `receive_symbols` |
| ESP32-C3, C6, H2 | 2 receive blocks of 48 | `receive_symbols` | as large as `receive_symbols` |

ESPHome's defaults give each transmitter 64 symbols on the original ESP32 and S2 (48 on the others), each receiver 192 (96 on the C3, C6 and H2), and an RMT LED strip 192 (96 on the C3, C6 and H2). A receiver takes whole blocks, and they have to be next to each other.

**The cost on a board that does IR and RF.** The Athom RF IR Remote is an original ESP32 with two transmitters and two receivers, one each for IR and 433 MHz RF. At ESPHome's defaults those four channels already use all 512 symbols: 64 + 64 + 192 + 192. Its full config gives the IR receiver 320, which holds every family above, and pays for it by cutting the RF receiver to 64: 64 + 64 + 64 + 320 = 512. A 433 MHz remote's code is about 25 pairs, so 64 holds it at least twice over. On a board like this, the IR receiver can only grow by taking blocks from something else.

**The cost of a hold receiver.** It takes one more receive channel and one block. On the original ESP32 that is 64 symbols: a board with one IR transmitter and a 384 receiver has exactly that left (64 + 384 + 64 = 512). The Athom minimal config gives the IR receiver 320 so the RF receiver can keep its block (64 + 320 + 64 + 64 = 512); the Athom full config has no room for one without cutting the IR receiver to 256, which cuts the longest presses. On the S3 the four receive blocks of 48 are all the main receiver's by default, so it gives one up (`rmt_symbols: 144`). The C3, C6 and H2 have only two receive channels, so a hold receiver fits only where no RF receiver needs the second, with `rmt_symbols: 48` on the main one.

**Each HAIR config, with its hold receiver.**

| Config | Chip | RMT memory used | Room left |
|---|---|---|---|
| Athom RF IR Remote, minimal | ESP32 | 64 IR send + 320 IR receive + 64 hold + 64 RF receive = 512 | none |
| Athom RF IR Remote, full (hold receiver off) | ESP32 | 64 IR send + 64 RF send + 320 IR receive + 64 RF receive = 512 | none; the hold receiver needs the RF send's block, or IR receive at 256 |
| Generic ESP32 DOIT | ESP32 | 64 IR send + 384 IR receive + 64 hold = 512 | none |
| Generic ESP32-C3, XIAO IR Mate | C3 | receive: 48 IR + 48 hold, both of the 2 receive blocks | no further receiver |
| M5Stack IR Unit, KinCony AGv3 | S3 | receive: 144 IR + 48 hold, all 4 receive blocks | none; to add the KinCony's RF receiver, use 96 IR + 48 hold + 48 RF |
| ESP32 + CC1101 radio proxy | ESP32 | no IR receiver | n/a |

Transmitters and RMT LED strips on the S3 and C3 use the separate transmit blocks, so they don't change these numbers.

**When it does not fit.** If the channels ask for more RMT memory than the chip has, `esphome config` still passes: the check happens on the device when it boots. The receiver that could not get its memory does not start, and its log line reads `Configuring RMT driver failed: ESP_ERR_NOT_FOUND (out of RMT symbol memory)`; later, the config dump shows `remote_receiver is marked FAILED: out of RMT symbol memory`. The board still joins Home Assistant with every entity, so the only sign is a receiver that never hears anything. On an original ESP32, `rmt_symbols` must also be even and at least 64.

**The chosen values.**

- 384 on every board that can afford it. It holds every family HAIR reads with room to spare, and all but one of the 80,642 codes above.
- 320 on the IR receiver of the Athom configs: in the full one, the most it can have while the RF receiver keeps one block; in the minimal one, what is left beside the RF receiver and the hold receiver. It still holds every family HAIR reads, and all but 395 of those codes.
- On the original ESP32 both settings get the number. On the S3, C3, C6 and H2 only `receive_symbols` does, and `rmt_symbols` is set only to share the receive blocks with the hold receiver: 144 and 48 on the S3, 48 and 48 on the C3.

### Alternatives

**In plain terms: if the shipped values don't suit your remotes or your board, these are the other combinations that are safe.**

| clock_resolution | idle up to | Boards | Use when |
|---|---|---|---|
| 1000000 (ESPHome default) | 32ms | every ESP32 | flat remotes only, no air conditioner: finest timing, held buttons split into separate presses soonest |
| 500000 | 65ms | every ESP32 | 2 us ticks, and every gap in your remotes is well under 65 ms (Athom's own config for its RF IR Remote ships 500000 with 65.5 ms) |
| 400000 (shipped) | 80ms | every ESP32 | the default |
| 400000 | 160ms | original ESP32 and S2 only | an air-conditioner press still arrives as two codes at 80 ms |

Keep `idle` and `clock_resolution` together: raise `idle` on its own and the validator stops with the error above, lower `clock_resolution` to a value that is not on this list and the traps above apply.

Two other settings help in particular rooms and do not touch the clock:

- `filter: 200us` for a noisy room: LED strips, direct sunlight or a plasma TV near the receiver. The default is 50us. Pulses shorter than the filter are folded into the pulse around them before the capture is handed over.
- `tolerance: 40%` for a weak or distant signal: a long cable, a cheap receiver module, a handset across the room. The default is 25%, which the configs also set. It loosens how far a pulse may stray before ESPHome's own decoders give up, which shows in the `dump:` log, in `on_nec`-style triggers and in ESPHome's climate IR. HAIR reads the raw timings and is not affected by it.

### Why some holds arrive late

**In plain terms: the receiver cannot hand over part of a press while it is still coming in.**

A held button repeats its code. If the pause between repeats is shorter than `idle`, the receiver never sees the silence it waits for, so it keeps collecting until the button comes up. When the buffer fills first, the rest is dropped, and the capture still waits for the silence before it is handed over. That is true on every ESP32: the original ESP32 and the S2 copy a capture out only when it ends, and on the S3, C3, C6 and H2 the driver can only hand over a full buffer early when the receiver asks it to, which ESPHome's `remote_receiver` does not (ESP-IDF v5.5.5 `rmt_rx.c`, ESPHome 2026.9.1 `remote_receiver`).

HAIR then sees one capture that ends at the release, and its length says how long the button was down, or at least as long as the buffer covers. A capture that long is a hold, so HAIR reports it as one when it arrives.

Pauses between repeats, as the remotes send them:

| Remote | Pause between repeats | At 80 ms idle |
|---|---|---|
| NEC repeats | about 96 ms | told while held |
| RC5 | about 89 ms | told while held |
| RC6 | about 84 ms | told while held |
| Kaseikyo, Dyson | 75 to 77 ms | at the release |
| Samsung | about 47 ms | at the release |
| JVC | about 24 ms | at the release |
| Sony | about 19 ms | at the release |
| RCA | about 8 ms | at the release |

### Checking a config

**In plain terms: you can test a config on your computer before you flash anything.**

From the folder that holds your YAML and its `secrets.yaml`:

```
esphome config your-device.yaml
```

It reads the file the way a build would, without compiling or flashing anything, and ends with `INFO Configuration is valid!` when every value is accepted. A config with a placeholder still in it, such as `#ENCRYPTION_KEY#`, fails here until you fill it in. It cannot see the traps above that only show on the device, so stay with the values on this page.

### How this was checked

The timing numbers were checked against the validator and source code of ESPHome 2026.9.1 and against ESP-IDF v5.5. The buffer numbers were checked against the same ESPHome release, its `remote_receiver`, `remote_transmitter` and `esp32_rmt_led_strip` defaults and receive code, and the RMT driver and per-chip limits of ESP-IDF v5.5.5, the version ESPHome 2026.9.1 builds with by default.

On an original ESP32 they were also run on a bench. An Athom RF IR Remote with ESPHome's defaults cut every capture at 193 pairs. The same board with the full config's split (IR 320, RF 64, two transmitters at 64) started all four channels, decoded a 433 MHz remote code on the RF receiver, and heard a whole 293-pair Daikin 152 press in one capture on three of four sends; the first send lost its last 26 pairs, short of the 320 limit, so the buffer was not what cut it. The S3 and C3 behaviour is from the driver source and has not yet been run on a bench.
