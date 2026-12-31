# Radio remotes

Home Assistant has a radio frequency platform beside the infrared one, and from Home Assistant 2026.11 it carries receivers as well as transmitters. HAIR listens to every radio receiver on it, the same way it listens to infrared receivers. Press a button on a radio remote, such as a keyfob, a ceiling fan remote, a plug's handset or a doorbell, and the code shows up in the Sniffer as a row of its own. From there it works like any other code: give it an alias, assign it to a device, or make it a trigger.

This page covers what HAIR hears, which receivers work, and what to expect from different kinds of radio remote. [Receivers](receivers.md) is the contract for integration authors.

## What you need

- **A Broadlink RM pro or RM4 pro** with [BroadSniff](https://github.com/DAB-LABS/broadsniff) 0.3.0 or later installed beside it, on Home Assistant 2026.11 or later. BroadSniff gives the Broadlink a radio receiver that is a capture device: it hears while a capture window is open.
- **An ESPHome radio receiver**, on Home Assistant 2026.12 or later (see [Versions](#versions) below). It is an always-on receiver: it hears all the time. [`esphome/`](../esphome/) has configs for two boards:
  - **The Athom RF IR Remote** ([folder](../esphome/athom-rf-ir-remote/)): its radio is fixed at 433.92 MHz. The [minimal config](../esphome/athom-rf-ir-remote/athom-rf-ir-remote-minimal.yaml) hears 433.92 MHz remotes; the [full config](../esphome/athom-rf-ir-remote/athom-rf-ir-remote-full.yaml) hears and sends.
  - **The ESP32 + CC1101, a receiver that tunes** ([folder](../esphome/esp32-cc1101-rf-proxy/), [minimal config](../esphome/esp32-cc1101-rf-proxy/esp32-cc1101-rf-proxy-minimal.yaml), [full config](../esphome/esp32-cc1101-rf-proxy/esp32-cc1101-rf-proxy-full.yaml)): listens anywhere from 300 to 348, 387 to 464 and 779 to 928 MHz (ASK/OOK), set from its Listen frequency, which HAIR shows on the receiver's pill. A tuning receiver hears one frequency at a time. The full config's RX attenuation select turns it down so it hears only nearby remotes. Both configs send on the frequency HAIR asks for, retuning first; HAIR refuses a send in one of the chip's gaps before it goes out. It was tested with one module, matched for 433 MHz, at 433.92 and 303.875 MHz, and it heard 315; other bands depend on the module and antenna. It hears rolling codes like any other receiver, and HAIR never sends them.
- **To send, a radio transmitter:** a Broadlink RM pro or RM4 pro through Home Assistant's Broadlink integration, or an ESPHome radio transmitter such as the Athom's full config or the CC1101 build, on Home Assistant 2026.11 or later.

HAIR picks up a new receiver on its own; there is nothing to turn on.

### Versions

- **Hearing through a Broadlink with BroadSniff:** Home Assistant 2026.11 or later.
- **Hearing through an ESPHome radio receiver:** Home Assistant 2026.12 or later. Home Assistant's ESPHome integration only creates radio receivers from 2026.12. On 2026.11 an ESPHome board shows its radio transmitter but not its radio receiver: the receiver is missing from the device page, HAIR has no pill for it, and nothing says why. With the Athom's minimal config, which has a receiver and no transmitter, the board shows no radio entity at all. Update Home Assistant; the receiver appears on its own, with no need to reflash the board.
- **The board's firmware:** ESPHome 2026.5 or later, the first release with radio. The configs in [`esphome/`](../esphome/) ask for more (2026.9.1 for the Athom, 2026.11.0 for the CC1101), and ESPHome says so when you build them on anything older.
- **Sending:** Home Assistant 2026.11 or later, through a Broadlink or an ESPHome radio transmitter.

On older Home Assistant releases, HAIR runs as before, with no radio. Radio in HAIR is beta.

## Listening from the Sniffer

The receiver row at the top of the Sniffer has one pill per receiver, IR and RF. A pill's `IR` or `RF` badge names the medium. A solid badge means the receiver is taking new codes right now; a light one means it is not. A pill glows each time HAIR takes a code from its receiver.

- **An always-on infrared receiver** is always solid. There is nothing to press.
- **A capture device:** press its pill to open a capture window. The pill turns green and drains until the window ends. The pickers on the pill set the next window's carrier, length and type, using the settings the integration names. They are inactive while a window is open, because a change applies to the next one.
- **An always-on radio receiver:** press its pill to open a capture window too. Without one, a radio receiver still hears the codes HAIR already knows: known rows keep counting and keep firing their triggers, but nothing new is filed. That keeps a neighbor's doorbell or a weather station from filling the Sniffer. HAIR keeps this window's length (5 seconds to 5 minutes) and type, set from the pill's pickers. The default is a sliding 30 seconds: every new code starts it over.

The glyphs at the right of the receiver row filter the remotes below: infrared, radio and hidden. The hidden glyph glows each time a hidden remote is heard.

### Finding the carrier (sweep)

A Broadlink can search for a remote's carrier itself. Pick **Sweep** in the pill's frequency picker, press the pill, then press and hold the remote's button until the pill shows the band. Sweep needs a remote that keeps transmitting while its button is held. Many keyfobs send one short burst however long the button is held, and never lock. For those, pick 433.92 MHz or 315 MHz instead.

## Bands

A radio row shows its **band**, such as 433.92 MHz. Receivers do not all report the same carrier for one remote: an RM4 Pro has reported 433.84 MHz for a keyfob that another receiver hears at 433.92 MHz. So HAIR moves a carrier within 150 kHz of a common band to that band. The bands are the list in [The wig format](wig-format.md#row-digests):

303.875, 310, 315, 318, 350, 390, 418, 433.42, 433.92, 868.35 and 915 MHz.

Any other carrier is shown rounded to the nearest 100 kHz. The same rule decides when two radio codes in a shared wig are the same code, so the band you see and the band a wig records always agree.

### Where the carrier comes from

HAIR records the best carrier it has for each code, in this order:

1. **The signal**, when the receiver measures the carrier and sends it with the code. A Broadlink with BroadSniff does.
2. **The window**, when the receiver names the carrier its open window listens on.
3. **The receiver**, when it declares exactly one frequency, such as an ESPHome receiver with `frequency:` set.

A code heard with none of these has no band until one is set in the code's editor. When a known code is heard again from a better source, the row takes the better carrier.

## How a press becomes a row

A radio remote repeats its code several times for each press. HAIR cuts what the receiver heard into frames and lets the whole frames vote; only a frame seen at least twice becomes a code. The winner is filed with its measured gap between repeats. When the receiver hands HAIR each frame on its own, so there is no gap to measure, a code from a known chip family (PT2262, EV1527 and the like) is filed with the gap that family uses, and any other code with 30 ms. A gap you set yourself in the radio editor always wins. Most cheap keyfobs, plugs and doorbells send a 24-bit code whose leading bits identify the remote and whose last bits name the button. HAIR puts those codes on one card by their first 16 bits, so one remote is one card however many buttons it has. Two different remotes HAIR can't read that send the same kind of code share one card, because HAIR can't tell which part of such a code is the remote's own number. A hidden card still takes the new codes of its kind: they are not shown or kept, so unhide the card before you press a button you want to see.

Receiver noise is kept out in three ways:

- a code needs two matching frames;
- a frame with too few edges to be a remote's code is counted as noise;
- an always-on receiver files new codes only inside a capture window.

## Keep receivers out of Home Assistant's history

A receiver entity's state changes each time it hears something. A busy radio receiver can do that hundreds of times a minute, and Home Assistant's recorder keeps every change, so its database can grow by gigabytes. To leave these entities out, add this to `configuration.yaml` and restart Home Assistant:

```yaml
recorder:
  exclude:
    domains:
      - infrared
      - radio_frequency
```

If you already have a `recorder:` section, add the two domains to its `exclude` list. These entities, emitters and transmitters included, then have no history graph and no activity entries. HAIR works the same: it doesn't read their history, and your buttons' recent presses come from other entities. From Home Assistant 2027.1 a receiver's state changes only for codes an integration recognizes, so it matters less there.

A simple 433 MHz receiver, like the one on the Athom, outputs noise when nobody is pressing anything. Its `idle` setting decides how often that noise becomes a capture. Leave it at ESPHome's default of 10 ms, as the Athom configs here do. On one Athom, a config with `idle: 3500us` sent Home Assistant about 890 captures a minute in a quiet room; the published config sent about 20. A shorter `idle` can help with a remote whose repeats are very close together. If you need one, exclude the receiver as above.

## Chip family labels

HAIR names the chip family of many radio remotes in the protocol pill, the way it shows an infrared protocol: EV1527, PT2262, HT12E, HT6P20 and KeeLoq. "PT2262/1527" means the code fits both chips and one press cannot tell them apart. Hover the pill for the fields the chip sends, such as the address and the button.

A KeeLoq label shows the remote's serial number and buttons only. KeeLoq codes change on every press, so each press still files a new row in the Sniffer.

The label is for reading only. Matching, triggers and sends all use the code itself. If a label looks wrong for your remote, open an issue with a capture from the Candy Drawer.

## Sending radio codes

A radio row sends the way an infrared one does: assign it to a device and press its button, test it from the Sniffer or the Clipper, or call it from an automation. HAIR sends through the transmitters on the `radio_frequency` platform.

- **Choosing a transmitter.** The emitter picker lists infrared emitters and radio transmitters in their own groups, and a device's radio codes go only to its radio transmitters. A transmitter that cannot send a code's band is shown but cannot be chosen for it, with the reason beside it. A transmitter that sends only at its own fixed carrier, such as 433.92 MHz for a code heard at 433.84 MHz, says so and sends there.
- **A transmitter that declares no frequency** cannot be matched to a band, so the picker asks for one. On an ESPHome transmitter, set `frequency:` in its YAML.
- **What `frequency:` does on an ESPHome transmitter** depends on the board. On the Athom it is a label for Home Assistant: the radio is fixed at 433.92 MHz and nothing is tuned. On the CC1101 build, the board retunes to the code's frequency for each send and goes back to its Listen frequency after. HAIR knows the CC1101's gaps (348 to 387 and 464 to 779 MHz) and refuses a code in them before it goes out. Anything else that sends through Home Assistant is told such a send went out; only the ESPHome log shows that the board refused it.
- **A refused Test** says so at the bottom of the panel, naming the transmitter and the band, and the row keeps its Test button.
- **How many times a press is sent.** A remote repeats its code several times for each press, and a receiver often needs more than one of them. A new radio command starts from the number of repeats HAIR heard in one press, from 2 to 10, or 4 when the press was not measured. Send times in the code's editor changes it.
- **The Mirror** shows each radio send with the band it went out on.
- **A captured rolling code is never sent.** HAIR keeps a KeeLoq, Somfy RTS, Security+ or MC64 code it hears, and it can be a trigger, but HAIR never sends a rolling code it heard on the air, whoever's remote it came from.

A send is bounded: HAIR never holds the air for more than 3 seconds, and never repeats a send on its own. Transmit power and the band rules where you live are the hardware's and yours.

## Pasting and sharing radio codes

The Clipper and the code editor take a radio code in three shapes: a Flipper `.sub` saved as RAW, a list of signed timings, or a Broadlink radio code. HAIR reads a paste the way it reads a press, frame by frame, and says how many frames agree. A paste that carries its own frequency brings it; otherwise set the band in the editor. The editor's copy icon hands the code back out as a `.sub`.

Radio codes travel in wigs too. A wig that holds one is written as `hair-wig/5`; [The wig format](wig-format.md#radio-signals-hair-wig5) has the details.

## Radio in the Candy Drawer

The Candy Drawer, at the top right of the Mirror, shows radio as well as infrared.

**Reading a radio block.** The first line names the receiver and says whether HAIR knows the code. `known:` is followed by what holds it: a device and command, a trigger (`known: trigger Doorbell`), or a remote and row. `new` means HAIR has never seen it. The second line gives the band and where it came from, the short mark, the gap between repeats, how many frames arrived and how many agreed, and the start of the frame's hash (`fp`). Next is the code as a `.sub`, identical to what the code editor's copy icon gives you, so you can paste it into the Clipper. The raw timings come last.

**Receivers that deliver one frame at a time.** Some receivers, including ESPHome ones, hand over a press as separate frames. The drawer prints a frame of a known code as soon as it arrives (`known: ..., frame`). It holds other frames until enough of them agree, then prints them just before the press (`frame, waiting`).

**The chips.** RX and TX, IR and RF, Known and Unknown. Known means HAIR holds the code somewhere: a device command (even an imported or pasted one it has never heard), a trigger, or a remote's row in the Sniffer or the Clipper. Unknown means this is the first time HAIR has seen it. Your browser remembers the chips.

**Static.** Static is radio hiss and frames that never repeated. It's hidden by default, and each receiver gets one line counting it ("17 static captures hidden"). Turn on the Static chip to see every capture. Use it when a remote isn't being picked up. Static starts off every time you open the drawer.

## What to expect

- **Fixed-code remotes** work best: one button sends the same code every time. Most plugs, fans, doorbells and cheap keyfobs are fixed-code, as are garage-door openers from before the mid-1990s.
- **Rolling-code remotes**, such as most car keys, modern garage doors and gates, and Somfy blinds, send a different code each press, by design. A saved one won't work a second time, so HAIR keeps the codes it hears but never sends them. For KeeLoq, Somfy RTS and MC64 remotes, HAIR files each press by the remote and the button, and for Security+ by the button's fixed code, so a button's presses land on one row and can be a trigger. A Security+ remote whose code layout HAIR knows gets one card with a row per button; any other Security+ button gets a card of its own, since HAIR can't tell which of those share a remote. Other rolling-code remotes still get a new row for each press.
  - Don't use a rolling-code trigger to unlock or open anything. HAIR can't check the code's encryption, and it only ignores a recording of a press it already heard.
  - A Somfy remote with several channels shows one card per channel.
  - MC64 is HAIR's name for the code of the SmartWave RE606 blind remote, at 433.92 MHz. Its presses are filed by the remote, the channel and the button, and a remote shows one card with a row for each channel and button. HAIR found no published description of this code; it reads what it measured on a real remote.
  - Security+ is the first version of Chamberlain's garage remote code, used by Chamberlain, LiftMaster and Craftsman openers with a red, orange, purple, brown or blue learn button (about 1997 to 2014). Red and orange are 390 MHz, which the RM4 Pro can't hear; a CC1101 tuned to 390 can. Purple and brown are 315 MHz, and blue is 433 MHz. A round yellow learn button is Security+ 2.0, which HAIR doesn't read yet.
  - Rolling-code rows captured by an earlier version of HAIR stay as they were; press the button again.
  - A rolling-code remote HAIR can't read makes a new row on every press. After five new codes in a row within ten minutes, none heard twice, its card says "Changing codes detected." and keeps only the last eight of those codes. HAIR never sends them. An ordinary remote can look the same when five different buttons are pressed once each: press any of them again a few seconds later and the line goes away. The x hides the line.

    **Recognize Remote**, on that line, is a test feature: it tries to sort the remote's presses into its buttons, and it will not manage that for every remote. The line asks how many of the remote's buttons send signals: choose the number and press **Recognize**. Press each button four times, one after another, then go once more round in the same order. If you chose the wrong number, press **Cancel** and choose again. A recognized remote gets a card of its own, which opens when the round ends: each button HAIR recognizes is a row there that you can name and use as a trigger. It is never sent. The remote's earlier codes leave the card they were pressed on, and that card goes when nothing is left on it. A recording of a recognized button would match it too, so don't use one to open or unlock anything. It doesn't work on remotes that hide the button inside the part of the code that changes, or that show too little of their own number to tell them from a neighbour's remote; the card then says "Couldn't recognize this remote." If an ordinary remote shares the card and one of its commands is refused after its row was deleted, press that button twice, a few seconds apart, and the command works again.

    Once a remote of a kind is recognized, HAIR keeps new codes of that kind without Listen, on a card that shows the line from the first code. A second remote of the same kind, or another channel of the same remote, is recognized the same way and gets a card of its own. If a recognized button stops firing, its codes bring the line back the same way: recognize the remote again and its buttons stay on the same card. Give them the same names as before to keep their triggers.
- **Some remotes appear as several cards.** A remote whose code length changes with the button pressed can spread over several cards in the Sniffer.
- **Remotes whose marks are all one length**, such as self-learning Nexa and KAKU (KlikAanKlikUit), are filed like any other radio code. For now they all share one card in the Sniffer, with a row for each button. A few with unusual timing are still not filed.

## Sync a rolling-code remote

A synced remote's counter is kept across restarts, so a recording of an earlier press fires nothing (a Wistar remote has a limit, below). Syncing isn't a lock: don't use a rolling-code trigger to unlock or open anything.

Security+ 1.0, Somfy RTS, MC64 and Wistar remotes sync with their counter. A KeeLoq remote can't be synced: HAIR reads its serial and buttons, but its counter is encrypted, so HAIR can't follow it.

On the remote's Sniffer card, click **Sync this remote**, the clock with a plus on its sync line. Then, within 30 seconds, press a button on the remote: once if HAIR heard it in the last ten minutes, otherwise the same button twice.

A synced remote shows a small clock after its name, and its Remote's settings list it under **Sync**. An old code is refused and counted on the card. A press more than 1,024 presses ahead (64 for a Wistar remote) fires nothing and shows "Out of step" until the next press brings it back. An MC64 channel first heard after syncing fires from its second press.

A synced Wistar remote's press, in step with its counter, is taken on a single clean copy, so it answers on a noisy receiver that catches only one copy of it. A remote that isn't synced still needs two copies that agree. A simple fixed receiver in a noisy spot may miss presses of longer rolling codes.

A Wistar remote's counter has only 256 values, so syncing stops a recording of a recent press but not of a much older one: a recording of a press made 192 to 255 presses earlier fires, and so do two recordings played in a row of presses made about 130 to 190 presses earlier. After that, the real remote is refused as an old code until its own counter catches up, which can take up to 127 presses.

**Unsync** asks first, then forgets the counter and the refused count. The buttons keep working, but a recorded press could fire them after a restart. HAIR never sends a rolling code it heard.
