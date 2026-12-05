# HAIR

A full admin interface for infrared and radio frequency device management in Home Assistant.

Built on HA's native `infrared` and `radio_frequency` platforms, HAIR handles capturing, organizing, and controlling IR and RF commands through a single sidebar panel at `/hair`. No YAML required.

## What you get

- **Native receiver support** - Captures IR through Home Assistant's `InfraredReceiverEntity` API and RF through receivers on the `radio_frequency` platform, hardware-agnostic.
- **RF remotes** - Keyfobs, ceiling fan remotes, plug handsets and doorbells on 433 MHz and the other common bands, heard and sent beside IR ones. A rolling code, such as a car key's, is filed by its remote and button so it can be a trigger, and HAIR never sends one it heard.
- **Devices and Remotes (new in 0.10.0 "Remotes Have Been Buffed")** - The Devices tab holds the things HAIR sends codes to and, beside them, the handsets HAIR recognizes: every Remote is its own Home Assistant device whose buttons show up in the automation editor, and pinning a Remote to a Device lets the handset drive it directly.
- **Air-conditioner handsets** - An AC remote can be a Remote too, showing the state it just sent on a live STATE MATRIX card with a LAST HEARD row, and a "State heard" trigger that hands mode, fan, swing, and temperature to your automations.
- **HAIR Sniffer** - Real-time IR and RF signal monitor with fingerprinting, deduplication, and hit tracking. Find a mystery remote in seconds.
- **HAIR Clipper** - Build virtual remotes by pasting codes (Pronto, or a Tuya or Broadlink base64 code), with live validation. For commands you have a code for but cannot sniff. The Create Remote dialog can also pick a known manufacturer and model from the device codes in your installed Home Assistant infrared library and pre-fill the buttons for you.
- **HAIR Plucker** - Pull IR and RF codes another integration has already learned into HAIR as native signals, without re-learning each one at a receiver. Reads the codes Broadlink (learned with `remote.learn_command`, infrared and radio), [Tuya Local](https://github.com/make-all/tuya-local) and [OpenIRBlaster](https://github.com/jaycollett/OpenIRBlaster) keep in Home Assistant, and can copy a Tuya Local code by replaying it into a silent listener. No IR is broadcast and no radio code is sent during a pluck.
- **HAIR Closet and Perfect Fit** - Portable code sets called wigs: one JSON file per remote, convertible on drop from SmartIR, Flipper Zero, LIRC, and Girr files. New in 0.8.0, wigs can be fitted: prove the codes on real hardware signal by signal, and the signed proof travels inside the file when you share it. Fitted wigs wear a green check in the closet.
- **Comb and Needs attention (new in 0.14.0 "Detangle")** - Every wig is combed on the way in: do its codes agree with each other? A device made from a flagged wig shows a Needs attention block above its commands, one row per code with a plain reason and a Fix button. Some fixes are ready to accept, some need a press from your remote, some ask you to pick between two buttons that share a name. Fixes are saved to your Closet as a repaired copy of the wig, and Perfect Fit waits until the block is empty.
- **Stateful air conditioners (new in 0.8.8 "Cold Cuts")** - SmartIR climate files convert into wigs carrying the full state matrix -- one complete code per mode / fan / swing / temperature combination -- and adopt as fully-controlled climate entities that transmit the exact state, the way AC remotes actually work. A STATE MATRIX card on the device page browses the lattice and saves any state as a command, and fitting a matrix takes 12 to 20 sends that stand in for the whole lattice. The honest edges: Xiaomi-controller Raw files are refused (a proprietary compressed format), a small fraction of corpus cells and modes with no Home Assistant equivalent are skipped with the reason noted on the wig, sparse matrices stay sparse, and files are treated as Celsius by convention unless they say otherwise.
- **HAIR Mirror** - A live audit of every IR and RF command your house transmits, heard back or not: which command, through which blaster, and which room heard it. Any send a receiver hears is one Assign away from living in HAIR, and triggers never fire on the house's own sends.
- **Protocol-decoded transmit** - When HAIR can read a captured signal as NEC, it sends clean re-encoded timings instead of replaying the captured ones, which fixes replay failures against destinations that expect undistorted timing. A per-command toggle keeps the captured timings when you want them.
- **Pronto editor** - View or edit a signal's or command's raw Pronto in one editor, or paste a replacement as Pronto or a Tuya or Broadlink base64 code, with live validation, protocol recognition, and a one-click snap of an off-standard carrier to the nearest IR standard.
- **Send N times** - Give a command a send count so HAIR transmits it more than once per press, for a device that needs the repeat to register.
- **Command rename** - Rename a device command inline on its row or in the editor; action mappings pointed at the old name follow it automatically.
- **Signal aliases** - Name any signal by clicking its diamond pattern, in both the Sniffer and Clipper.
- **IR and RF triggers** - Captured signals become native HA event entities. Any automation can listen for them, and triggers know which receiver and room heard the press, so the same remote can do different things in different rooms.
- **Device Management** - Create profiles for TVs, ACs, fans, lights, switches, screens, and more. One-click duplicate to clone a device's commands, mappings, and emitters.
- **Multi-Emitter TX** - Broadcast commands to multiple IR emitters. Zone the IR across rooms; sends are staggered per emitter so two blasters never garble each other in the air.
- **Action Mapping** - Bind captured IR commands to HA entity features via dropdown selection.
- **Auto Entities** - Devices get native HA entities (`media_player`, `climate`, `fan`, `light`, `switch`, `cover`, `remote`, `button`).
- **Command Templates** - Device-type-aware guided setup with predefined command names.
- **Twelve languages** - The panel and setup wizard ship in English, Spanish, French, Japanese, German, Polish, Portuguese, Dutch, Italian, Russian, Simplified Chinese, and Traditional Chinese, following your HA profile language automatically. Spanish and Traditional Chinese have native-speaker reviews; the other non-English translations are programming-assistant drafts, and native-speaker reviewers are very welcome.
- **UX polish** - Drag-to-reorder device cards, remotes, signals, and commands, NATIVE / BRIDGE badges to see migration state at a glance, Sniffer Test with an emitter picker, and a mobile-friendly nav button for phone users.

## Requirements

- Home Assistant 2026.6 or later
- **For capture:** any integration exposing an `InfraredReceiverEntity`, or a receiver on the `radio_frequency` platform (Home Assistant 2026.11 or later).
- **For send:** any integration on HA's native `infrared` platform (ESPHome, Tuya Local, Broadlink, SMLIGHT, and any future adopter), or a transmitter on the `radio_frequency` platform (a Broadlink RM pro or RM4 pro, or ESPHome).
