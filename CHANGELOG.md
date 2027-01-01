# Changelog

All notable changes to HAIR will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- On phones, a small mascot sits at the right end of the top bar.
- The tab row stays on one line and slides sideways when the tabs do not fit, also beside an open sidebar.
- The Mirror counts radio receivers. With only a radio receiver it no longer says "no receivers", and it shows which receiver heard each send.
- A send in the Mirror reads "not heard" only when you have a receiver of its kind, infrared or radio.
- Labels that named infrared for both kinds now fit both: "Signal" on a code with no name, "Loading devices...", and "Device" and "Triggers" as the model on Home Assistant's device pages. An automation or template that matches the old model names, "IR Device" or "IR Triggers", needs the new ones.
- The docs show how to keep receivers out of Home Assistant's history, so a busy radio receiver doesn't fill the database.

### Fixed

- In the Companion app, an empty band no longer shows between the status bar and HAIR's top bar on Home Assistant 2026.8.2 or later. Reported by @chrisch4n (#416).
- HAIR hears more presses from remotes whose format it can't read. It compares such a press with the file by which gaps are short and which are long, and one odd gap at the start of the code could throw that off, so a good press matched nothing (#408).
- Some climate remotes start every code with the same opening. A rough press of any setting could then be heard as one particular setting, and could fire a trigger made from it. The shared opening no longer names a setting or fires a trigger.
- A short fragment ahead of the real code no longer counts as the code. In a few climate files every setting began with the same fragment, so a trigger made from one setting fired on all of them. Such a trigger now stays quiet, because HAIR can't tell those settings apart.
- A trigger on a climate remote no longer fires for a different setting whose signal looks the same to HAIR. If a file has different codes that look alike, a trigger on one of those settings now fires only when the press matches its code exactly, so some triggers that used to fire will go quiet. This affects about 1 setting in 12 across the 424 climate files checked, in 73 of them. In SmartIR 1107, 1109, 1111, 1116, 1122, 1141, 1189, 2780 and 7124 it is nearly every setting. Triggers on settings that share one code keep working. So do buttons you added by hand, unless the file uses their signal for different codes.
- A fan with a speed cycle and a power sensor no longer keeps pressing its speed button when the power settle time is 0 or very short. The sensor now counts again once the presses are done, and one speed request never sends more presses than the cycle has steps.

After the update HAIR rebuilds its index of each climate remote once. No trigger or pinned Device is removed.

## [1.8.1] - 2026-12-27 -- Power Fade

### Added

- A Device's power state can now come from a media player, remote, light, fan or humidifier as well as a binary sensor, switch, helper or device tracker. A media player counts as on when it is on, idle, playing, paused or buffering, and off when it is off or in standby. Unavailable or unknown keeps the current state. Typed Remotes take the same sources. Requested by @philkernick (#412).

### Changed

- The Closet shows a short animation while it loads, in place of the plain "Loading..." line. A load that finishes quickly skips it, and it holds still if your device is set to reduce motion.
- The Closet opens at once when you come back to it from another tab. It shows the list it had and updates it as soon as HAIR has checked for changes.
- The Sniffer's empty screen says what to do for the receivers you have, radio ones included, and names them: click a receiver's name there to listen, as you would its pill.
- The create dialogs show a source (Sniffer, Clipper, Plucker, Remotes, Devices) once it holds something to create from. The panel's main tabs always show.

### Fixed

- When none of a Device's emitters can send a command, the message says that all its emitters are unavailable. It used to show "'SignalMonitor' object has no attribute 'cancel_power_retry'". Reported by @philkernick (#410).
- An install with only radio receivers no longer says no infrared receiver is set up.
- The setup dialog lists radio transmitters among the emitters it found.
- A radio remote whose code changes on every press gets the "Changing codes detected." line on its Sniffer card also when HAIR can't read its format: five different codes in a row mark the card, which then keeps the last eight codes and never sends them. Recognize Remote is not offered on such a card. A button on the same card that HAIR can read, or has heard on two presses, stays and can still be sent. If the line appears on an ordinary remote after you press several of its buttons once each, press one of them twice, a few seconds apart, and the line goes. Reported by @snattanzi (#401).

## [1.8.0] - 2026-12-19 -- Clock-In

### Added

- Devices with a wattage sensor can optionally retry On and Off once if a fresh reading still shows the opposite power state after the settle time. In the device's Power settings, enable Retry On using power or Retry Off using power. Other commands, such as choosing an HDMI input, keep the retry's original deadline. Thanks to @jmcaracoche (#376).
- A radio remote whose code changes on every press, and that HAIR can't read, gets one line on its Sniffer card: "Changing codes detected." The card keeps the last eight codes. HAIR never sends them.
- Recognize Remote, on that card, is a test feature that tries to sort such a remote's presses into its buttons: choose how many buttons send signals and press Recognize, then press each button four times, one after another, and once more round in the same order. The remote gets a card of its own, where each button is a row you can name and use as a trigger. A second remote of the same kind, or another channel, gets its own card the same way. If a button stops being recognized the line comes back by itself, and recognizing the remote again keeps its card; the same names keep their triggers. It will not manage that for every remote. See [What to expect](docs/rf.md#what-to-expect).

### Changed

- Traditional Chinese covers the strings it still showed in English: the Settings list rows, a Remote's gone receivers and removing a receiver from a trigger. It also says 接收 for listen and 收到 for heard throughout, in the panel, the Mirror and Home Assistant's heard trigger and signal event. Thanks to @cornguo (#367).

### Fixed

- An infrared receiver is no longer offered as a sender in the Test dialogs and the other sender pickers, such as an IR proxy's Receiver beside its Transmitter. HAIR left receivers out only when it could load its receiver list, for example not while Home Assistant was still running the previous HAIR after an update; it now also leaves out anything Home Assistant marks as a receiver. Reported by @Phunkafizer (#394).
- A synced Wistar remote's press is taken from one clean copy, where it used to need two.
- Update Closet Wig saves the buttons you renamed on the Device. It used to leave them out, and when nothing else had changed it said there was nothing to save. The dialog now lists each renamed button, ticked; untick one to keep that name on the Device only. A name another button in the wig already has starts unticked, with a warning, and a name longer than a wig allows (200 characters) is shown but not saved. Only the names change, never the codes, so it stays the same wig and a Perfect Fit on it still holds. A wig carries each button's code and name, not what the button does: a Device or Remote made from it maps its actions from the names. Reported by @bdshields (#375).

## [1.7.0] - 2026-12-16 -- Bobby Pins

### Added

- A media player can have named inputs. On an amplifier or TV with one IR command per input, map each input's command to Named Input: the media player in Home Assistant then lists the inputs by their command names (TV, CD, AUX), and choosing one sends its command. The input shown is the last one HAIR sent, from the media player, the command's button, a script or a pinned Remote; IR does not confirm that the set switched. Rename a command to rename its input. Source/Input stays the one button that steps to the next input. Changing the device's type clears its inputs, and an air conditioner's presets do not become inputs. Requested by @duhow (#377).
- A media player can map Play/Pause, Next and Previous. One Play/Pause button gives the media player card both play and pause, and each press flips between playing and paused. Next and Previous drive the card's skip buttons; a TV with Channel Up and Down mapped and no Next or Previous uses its channel buttons for them, as Home Assistant's own TV integrations do. Commands named Play/Pause, Next, Previous or Prev map by themselves.
- Every action in a Device's Map action list now does something in Home Assistant. An action the device's media player, climate or fan has no control for, such as Up, Down, OK, Back, Menu, Guide, Fast Forward, Rewind or Timer, works through the device's remote entity: call `remote.send_command` with the action's name, for example `fast_forward`, or with the name a remote dashboard card uses for it, such as `up`, `center`, `back` or `volume_mute`. A card set up as a generic IR remote then drives a HAIR TV without renaming anything. A command's button takes the icon of the action mapped to it, and `remote.send_command` now honours `num_repeats` and `delay_secs`.
- An air conditioner without a state matrix gets Home Assistant's swing control, on and off, when a command is mapped to Swing Toggle, or to the new Swing On and Swing Off. Swing On and Swing Off are sent as asked. Swing Toggle is sent only when the louvres are believed to be the other way, and a swing pressed from its button, a script or a pinned Remote moves the card too. Commands named Swing On or Swing Off map by themselves.
- New actions in the Map action list: Home and Info on a media player, Timer on a media player, air conditioner and fan, and Power Toggle on an air conditioner.
- The Mirror shows when a button was held. A heard button whose latest press was held shows a small stopwatch and how many seconds it was held, such as 6.8, at the end of the row; a regular press shows nothing. The same mark shows on the button's code in the Sniffer. The caret at the end of a heard row now opens the button's recent presses, up to the last 50: when each started, which receiver heard it, and how long each held press lasted. They come from Home Assistant's own history of the button's entity, so HAIR stores nothing new and the list goes back as far as Home Assistant keeps that history. The row itself still opens the Remote.
- A device can send a second command after Off, for a unit that asks you to confirm before it turns off, such as a projector or a TV with one power button. In the device's Power settings, under Confirm off, tick "Send [Off] [1] seconds after Off" and choose the command (Off by default, or any of the device's commands) and the wait, from half a second to five. HAIR sends it whenever Home Assistant turns the device off, and the card stays off, even when Off is a toggle. Both sends show in the Mirror. Presses relayed from a pinned Remote are sent once, as heard.
- A Fan can run forward and in reverse. Map Direction Forward and Direction Reverse, or one Direction Toggle, or a reverse code for each speed (Speed 1 (Reverse) and so on) for a remote whose speed buttons carry their direction, such as a Summer/Winter ceiling fan remote. The fan card then shows Home Assistant's direction control, a speed goes out in the direction the fan runs, and a direction or reverse speed pressed on the handset moves the card too. A typed Fan Remote follows direction the same way. Names like "Winter Fan Speed 3", "Summer Mode" and "Reverse" map by themselves on a Fan. Thanks @exactmike (#349).
- The Mirror shows what your house hears as well as what it sends. Every button on a Remote or in HAIR Triggers that has been pressed gets a row, "heard 12 times, 2m ago, in Office" for example, with the count, the time and the receivers the Sniffer keeps for it, mixed with the sends, newest first. A small glyph stack at the left of each row tells the two apart: the IR or RF glyph over an up arrow for a send, over a down arrow for a press heard. A heard row has the same Assign, Test, Trigger, Edit and Delete as any other row. Delete clears it from the Sniffer too, and it comes back on the next press.
- A Mirror row opens where it lives: a heard button opens its Remote with the button in view, and a send from a HAIR Device opens the device at that command, or the device itself when the command is not known. A row that opens somewhere shows a chevron at its end and a dotted line under its name.
- An infrared board can carry a second receiver on the same sensor that reports every repeat of a held button as it happens, while the main receiver hands a held button over only after you let go. HAIR uses that second receiver only to time held buttons and does not count what it hears as presses, so a press is never counted twice. Hold timing is on by itself for a receiver HAIR recognizes for sure: its integration names it a hold receiver, as an ESPHome config does with a receiver named `IR Hold Receiver`, and its device has exactly one other infrared receiver. On an existing install this happens at the first start after updating, unless you had already turned it off. A stopwatch on the receiver's pill in the Sniffer shows it, blue when on and grey when off; click it to turn hold timing off if something is wrong, and click again to turn it back on. Off is remembered. Where HAIR is not sure, hold timing stays off and the stopwatch shows grey, ready for one click.
- Held buttons are told while you hold them on a board with a hold receiver, for every infrared remote HAIR decodes whose repeats it can split, including Samsung, Sony and JVC remotes, whose holds used to arrive only after you let go. Button held comes about half a second in, so Button held repeats step a dimmer while you hold, and Button hold ended comes when you let go. The hold's length (`duration_s`) is counted from the repeats the hold receiver heard, so a long hold is no longer cut short by the main receiver's buffer. If the main receiver misses the release, the hold ends 1.2 seconds after the last repeat. Each press still counts once, and the Signal entity fires as before.
- On an ESPHome board with only one infrared receiver, the receiver's pill in the Sniffer shows a grey stopwatch: "No Hold Receiver: Some ESPHome Boards Can Add One". Clicking it opens the Held buttons section of the receiver timing page, which says what a hold receiver does.
- HAIR reads the SmartWave RE606 blind remote's code, which it calls MC64. A press lands on its button's row instead of making a new row each time: the remote has one card in the Sniffer, with a row for each channel and button, named "Channel 6 · Button 1" until you rename it, and each row can be a trigger. Make a Remote names its buttons the same way, and both of a button's entities carry that name as a `channel_button` attribute. HAIR never sends an MC64 code it heard.
- A rolling-code remote (Security+ 1.0, Somfy RTS, MC64) can be synced from its Sniffer card. Click the clock with a plus on the card's sync line and press any button on the remote: once if HAIR heard it in the last ten minutes, otherwise the same button twice. HAIR then keeps the remote's counter across restarts, so a recording of an earlier press fires nothing and is counted on the card, and a press far ahead of the counter waits for the next one. A channel first heard after syncing fires from its second press. Unsync forgets the counter, and the buttons keep working. A synced remote shows a small clock after its name on the Sniffer card and on its Remote, and the Remote's settings list it under Sync. Syncing isn't a lock: don't use a rolling-code trigger to unlock or open anything.
- HAIR reads the Wistar RE30x blind remote (also sold as Alpha and Fortia). A remote has one card in the Sniffer with a row for each channel and button, named "Channel 1 · Up", "All channels · Stop", or just "Up" on a one-channel remote, in the panel's language, until you rename it. It is a rolling code: HAIR never sends one it heard. Sync it from its card as the other rolling-code remotes: it keeps one 8-bit counter for the whole remote, so a press up to 64 ahead fires, one further ahead waits for the next press, and one 128 or more ahead counts as an old code. With only 256 counts, syncing doesn't stop every recording: one of a press made 192 to 255 presses earlier still fires, and so can two played in a row from a little earlier. A Wistar remote that isn't synced is not checked for old codes at all.
- HAIR reads the UC7078T ceiling fan remote (also sold as RC-HD6R) when it is heard near its own 303.875 MHz; it used to label it HT12E, and a frame of the same shape on another band, or on a frequency HAIR doesn't know, still reads as HT12E. Each remote gets one card with a row per button, named High, Medium, Low, Reverse, Off and Light, and its codes send like any fixed code. Rows you already have stay on their card as they are and keep working; a button first heard after updating goes to the new card.
- A radio remote can be added with one file and, for most, no code: see `custom_components/hair/rf_maps/README.md`.
- A pinned Remote has an Ignore echoes box for each Device it drives, in the Device's settings after the pin's choice, checked by default. Uncheck it when the Remote's receiver can't hear the Device's emitter, and repeated presses of the same button are sent right away instead of waiting about two seconds. Reported by @Orionox (#378).
- A Remote's settings list the Devices it is pinned to, under Pinned devices, with the same choice and Ignore echoes box as the Device's settings, so a pin can be set from either end.

### Changed

- Device and Remote settings are one plain list: a grey heading per group (Power, Room sensors, Fan speeds, Cover, Pinned remotes, More) and one row per setting, its name on the left and its control on the right, on a phone the name above. They no longer open as cards.
- More command names map to an action by themselves, when you add a command or import a code set. Spacing, underscores, hyphens and a trailing space no longer matter, and a trailing + or - reads as up or down, so "Vol+", "VOL_UP" and "Channel -" map. The names other code sets use map too: LIRC's KEY_ names, Flipper's "Vol_dn" and "Ch_next", "FF", "REW", "Skip >>", "Track <<", "Home", "Info" and "Sleep Timer". A name now maps only to an action the device's type has, so a TV no longer stores "Speed 3" as a fan speed, and changing a Device's type maps its commands to the new type's actions by name. A name only ever fills an action nothing is mapped to: adding or re-learning a command no longer takes an action you mapped to another one. Mappings you already have are not changed, except that a typed Screen Remote with no Stop gets one at the next start from a button named like "KEY_STOP".
- Changing a Device's type now asks first. The confirmation says what happens to the device's entity in Home Assistant: it is replaced by one of the new type, so automations and dashboards that use the old one will need updating; a change from Other adds one, and a change to Other removes one. It also names the climate presets or named inputs that the change removes. Cancel leaves the type as it was.
- The remote entity HAIR gives every device turns it on and off with its Power On and Power Off commands, including ones mapped to those actions under another name. With only a Power Toggle mapped, it sends the toggle only when the device's own entity shows the other state, so turning off a set that is already off does nothing.
- The ESP32 + CC1101 ESPHome config (`esphome/esp32-cc1101-rf-proxy/`) now sends on the frequency HAIR asks for: it retunes before each send and goes back to its Listen frequency after. A send asked for in the chip's gaps (348 to 387 and 464 to 779 MHz) is refused by the board and nothing goes out; HAIR now refuses it before sending (below), while anything else that sends through Home Assistant is still told it was sent, and only the ESPHome log shows the refusal. It now comes as `esp32-cc1101-rf-proxy-minimal.yaml` and `esp32-cc1101-rf-proxy-full.yaml`. If you flashed the earlier `esp32-cc1101-rf-proxy.yaml`, which sent only on `tx_frequency`: take one of the new files, copy over your name and pins, and flash it.
- Every HAIR ESPHome config with an IR receiver now has an IR hold receiver: a second receiver on the IR pin that ends a capture after 10 ms, so a held Samsung, Sony or JVC button reaches HAIR one repeat at a time while the main IR receiver still hears air-conditioner presses whole. HAIR recognizes it by the word "hold" in its name and turns hold timing on for it by itself (above). On the Athom minimal config the IR receiver goes from 384 to 320 symbols to make room, which still holds the longest press HAIR reads. On the S3 and C3 boards (M5Stack IR Unit, KinCony AGv3, XIAO IR Mate, generic C3) both receivers now set `rmt_symbols`; ESPHome's default gives the first receiver all the receive memory, and a second one fails at boot. The Athom full config has it as an optional block, off. Re-flash to pick it up; see [Receiver timing](docs/receiver-timing.md#a-hold-receiver-both-at-once).
- The Athom RF IR Remote's minimal ESPHome config now has the 433 MHz RF receiver, so HAIR hears 433 MHz remotes through it on Home Assistant 2026.12 and later. Sending on 433 MHz stays in the full config. Both now use a plain device name in `substitutions`; keep your own when you update.
- An RF code a transmitter can't tune is no longer reported as sent. ESPHome tells Home Assistant one frequency range per transmitter, so a CC1101 board declares 300 to 928 MHz although the chip can't send between 348 and 387 MHz or between 464 and 779 MHz. HAIR now reads that range as the chip's three bands: a code in a gap is refused before anything goes out, the device's state doesn't change, the Mirror logs no send, and the transmitter picker greys out the CC1101 for that code. When one transmitter on a device sends a code and another can't take its band, Test now names the one that couldn't: Sent "Off". Office puck can't send 315 MHz.
- The Mirror's filters are now Emitters and Receivers. Each pill turns its rows on or off, and its arrow opens a list to tick the ones you want, with All and None. Sends follow Emitters, heard buttons follow Receivers. Not heard narrows to sends no receiver heard, and the IR and RF glyphs at the right of the row turn each kind on and off, as on the other tabs.
- HAIR now tells Home Assistant which infrared signals it recognizes: a code that reaches one of your triggers, one of your HAIR Devices' codes, a state of an air conditioner Remote, the echo of a code HAIR just sent, and anything heard while a Listen, Learn or Fix window, or a capture window HAIR opened, is open. From Home Assistant 2027.1, an infrared receiver's state (the time it last received a signal) moves only for signals at least one integration recognizes, so with this your triggers and Devices' codes keep moving it. HAIR still hears every signal, and the Sniffer, the Mirror and the Candy Drawer show them all. Older versions of Home Assistant ignore the answer. Asked for by @abmantis (#369).
- HAIR now tells Home Assistant which radio codes it recognizes, as it does for infrared: a code that reaches one of your triggers, one of your HAIR Devices' codes, the echo of a code HAIR just sent, and, while a Listen window or a capture window HAIR opened is open on that radio receiver, any code long enough to be a remote's (48 or more edges, so most noise is left out). An infrared Listen does not count for radio. From Home Assistant 2027.1, a radio receiver's state moves only for codes at least one integration recognizes, so with this your triggers and Devices' codes keep moving it. A rolling code heard before is not recognized. HAIR still hears every code, as before. Older versions of Home Assistant ignore the answer. Asked for by @abmantis (#368).
- A press heard by several receivers adds one hit to its row, not one per receiver, for infrared and radio alike. "Heard by" still lists every receiver, triggers fire as before, and counts already stored stay as they are.
- On a receiver that hands over a radio press one copy at a time, the press fires at its second matching copy instead of after the remote stops sending. A single copy of a code HAIR can read, or of one that looks like a remote's, waits up to a second for its twin.
- A radio card whose rows are on different bands says "Mixed bands" in its header.
- The Candy Drawer says what a synced remote's press was (in step, a new channel, an old code refused, out of step), notes a lone frame whose twin came too late, and prints no `.sub` for a rolling code.
- Holding a radio button counts as one press. Its Signal entity fires once and its Sniffer row takes one hit, where both used to repeat about every 1.5 seconds for as long as the button was down. The Button entity's Held and Released are unchanged; an automation that relied on the repeated Signal during a hold should use those.
- A radio code HAIR can't read is filed by its kind (how it is coded, its timing and its bit count) instead of by its pulse count, so a remote whose presses differ by a pulse or two lands on one card, whichever receiver heard it. A new code joins the nearest card of its kind. Cards already in the Sniffer stay as they are, and a new code from a remote filed before joins its old card when exactly one card holds codes of that kind. Two unread remotes of the same kind share a card, each button still a row of its own.

### Fixed

- Mute on a HAIR media player and Oscillate on a HAIR fan are sent only when they change something. Asking Home Assistant to mute a TV it believed was already muted used to send the Mute button again, which unmuted the TV while its card still said muted.
- A fan with Speed Up and Down mapped, and no Speed 1, 2, 3 or Speed Cycle, now shows its own number of speeds in Home Assistant, so each step of the speed slider is one press. That is four unless you set it: in the fan's settings, under Fan speeds, enter how many speeds it has. It used to show ten steps, and each step sent a whole press but moved the card by a tenth, so the card and the fan drifted apart.
- A HAIR media player no longer shows an input picker in Home Assistant because a command is mapped to Source/Input. That action is the one button that steps to the next input, so the picker was empty and choosing from it failed. The Source/Input command still works as its own button. Reported by @duhow (#377).
- A HAIR light with Brightness Up and Down mapped is now an on/off light in Home Assistant. The brightness slider it showed did nothing, because HAIR can neither set nor read a light's level over IR. Brightness Up and Down still work as their own buttons, from a dashboard or an automation.
- A Samsung32 code goes out once. It used to go out twice, so a toggle such as Eject, Menu or Info undid itself. The same applies to every IR protocol whose repeat is a whole second frame: Sony, Sharp, RC5, RC6, Marantz, RCA, NEC42 and TDC-38. The Ditto count, which is greyed out for these protocols, was still adding a frame; it now applies only to NEC, Apple, JVC and Kaseikyo, whose repeat is a short repeat frame, as the editor shows. If a command for one of these protocols stopped working after this update, set its Send count to 2 or 3. Reported by @nielssch (#356).
- An air conditioner that was off when Home Assistant restarted remembers the mode it was last on in. It used to forget it until it was turned on once, and meanwhile offered the fan and swing choices of the first mode in its file, which may have none, so setting the fan before turning it on was refused. If it was already off when you updated, turn it on once. Fixed by @vjt (#366).
- A new Sniffer card no longer takes a "Remote N" name another card still shows: it takes the next number after the highest one in use. Names you typed are left alone.
- On a receiver that hands over a radio press one copy at a time, a held button no longer reads as a tap and then a hold when a few copies are missed, and a remote that sends a fixed burst of about half a second reads as Pressed, not Held by chance. Such a press is Held once it has been on the air for 0.8 seconds.
- A rolling-code press heard by two receivers shows both under "heard by", not only the one that heard it first.
- A radio press handed over as exactly two copies in one capture is no longer dropped as a lone frame: the last copy counts too.

## [1.6.0] - 2026-12-02 -- Press and Hold

### Added

- Every remote button now has a pair of entities: a **Signal**, the code as it arrives, for working on the IR or RF code itself, and a **Button**, the press, to automate to. The Button, "Power - Button" for example, works the way a traditional button does: Home Assistant's own Button pressed, Button held (with a repeat interval while it stays down), Button hold ended and Button is being held all work on it, for IR and RF remotes alike. Its events show as Pressed, Held and Released, and each one says which Remote and button it was and which receiver and room heard it; Released also says how long the button was down. It brings more controllability in a button, a traditional button sense, to make automation much easier. Home Assistant's button triggers come with Home Assistant 2026.12; on an earlier version a state trigger on the Button reads its events, without the repeat while held.
- How soon a hold is told depends on the receiver. On HAIR's ESPHome configs, NEC, RC5 and RC6 remotes are told about half a second into the hold. Remotes that repeat with shorter pauses, such as Samsung, Sony and most RF keyfobs, are told when the button is let go. Receiver timing has the details.

### Changed

- The entity HAIR made for each button until now is the pair's Signal, and is shown as "{button} - Signal", "Power - Signal" for example, with its event shown as Heard. Only the name it shows changed: it keeps its entity id, its `ir_command_received` event and every field, and it still fires the moment a code is heard, so nothing you have built changes. A name you gave it yourself is kept.
- Traditional Chinese covers what 1.5.0 added: the Cover card and its kinds of cover, the Power card's headings and its wake-with-on checkbox, and the radio pluck results, and it says 無線電 for RF throughout. Thanks to @cornguo (#338).

### Fixed

- Two devices on one radio transmitter, sent together (one service call for both, for example), no longer talk over each other. HAIR now waits until the first code is done before it sends the next one to the same transmitter. A single device's repeats, and infrared sends, go out as before. Reported by @exactmike (#347).
- A remote plucked from a Broadlink store that holds radio codes is a radio remote, so Make a Device offers radio transmitters and Make a Remote offers radio receivers. It used to offer infrared ones, and the emitter had to be changed in Devices afterwards. A store name that holds both infrared and radio codes now plucks as two remotes, "Living Room (IR)" and "Living Room (RF)", and a file of both kinds clips the same way. Every Plucker remote shows its IR or RF glyph, as the Sniffer's do. Remotes already plucked are split or corrected when HAIR starts, and a Device or Remote made from one stays linked to the remote that holds its codes. Reported by @exactmike (#339).
- A SmartIR climate file written in Fahrenheit imports as Fahrenheit. A 61 to 86 °F file used to import as 61 to 86 °C, so a Fahrenheit install showed it as 142 to 187 °F. HAIR follows the file's `temperatureUnit` when it has one, and otherwise reads a lowest temperature of 50 or above as Fahrenheit, since no air conditioner is set that warm in Celsius. The import receipt says when it read the range. Reported by @pbarrette (#336).
- A Fan set to a speed now shows as on. The speed code went out and the fan ran, but HAIR kept showing it off. A Fan with speed codes and no Power On or Power Toggle now sends a speed when you turn it on: the speed you pick, else the last one, else the lowest. It used to send nothing. Reported by @exactmike (#343).
- A Light or Switch can have Power Toggle mapped, as a Fan or Media Player can. A remote with one button that turns the light on and off can map it once as Power Toggle, and HAIR then sends it only when the light needs to change, so turning off a light that is already off sends nothing. A light mapped with the same button as both On and Off can be remapped to Power Toggle in the device's mapping. Reported by @exactmike (#344).
- A Remote that listens through a receiver Home Assistant renamed follows the new name, and so does a HAIR Triggers row scoped to it. A receiver that is gone altogether (a swapped board, a proxy re-created on an upgrade) now shows on the Remote as a grey "gone" chip with an x to remove it, with a line saying what it means, and a warning when every receiver the Remote listens through is gone. Removing the last one asks first, since a Remote with no receivers listens through every receiver. It used to keep the old id and stop firing with nothing on screen to say why.

## [1.5.0] - 2026-11-28 -- Fresh Part

### Added

- Traditional Chinese (zh-Hant) for the panel, the setup screen and the README, translated by @cornguo (#290).
- A Security+ garage remote (Chamberlain, LiftMaster or Craftsman, with a red, orange, purple, brown or blue learn button) is filed by each button's fixed code, so each button is one row and can be a trigger. Where the code's layout says which remote sent it, that remote gets one card with a row per button; otherwise each button gets its own card, since HAIR can't tell which buttons share a remote. HAIR never sends its code.
- Remotes on the Devices tab can be dragged into any order, as Devices can. The HAIR Triggers card stays first, and a new Remote still lands at the end beside the "+" tile. Every list of Remotes elsewhere in the panel follows the same order.
- A screen can say what kind of cover it is: awning, blind, curtain, shade, shutter, garage door or gate. Pick it in the new Cover card in the settings of a screen Device, or of a Remote typed as a screen, and Home Assistant shows the matching icon and words. Shade is still the default. Asked for by @platini76 (#313).
- The Plucker plucks radio codes out of a Broadlink store, on any frequency the remote learned them at. They land on the same remote as that appliance's infrared codes, the same as if you had pasted them. A rolling code (a garage or gate remote) is kept so HAIR knows the button when it hears it, but is never sent.

### Changed

- The Devices, Clipper and Mirror taglines, the empty Devices, Sniffer and Plucker pages, and the setup screen say IR and RF where HAIR does both. The empty Sniffer no longer says only ESPHome devices are heard.
- The Plucker has no Add Blaster step. Under your plucked remotes it shows a faded tile for everything it could still pluck: one per appliance in a learned-code store, which you click to pluck, and one per blaster that pulls codes by name, which opens to an appliance and a command. A store HAIR can't read, or an appliance with nothing to pluck, shows why. A new remote goes to the top of the list.
- A radio code that fits two kinds of remote at once gets no family label, is never sent, and isn't filed by remote and button. The Sniffer asks you to press the button again. HAIR used to go by whichever kind it checked first.
- Cards can be dragged into place while a filter is on: under the IR or RF glyph on the Devices tab, and under the IR or RF glyph or the hidden-remotes eye on the Sniffer. The cards that show move among themselves, and the ones the filter hides keep their places. Dragging used to stop until every card showed.

### Fixed

- A Broadlink RM4 Pro radio code learned on a frequency other than 433.92 MHz can be pasted. A 315 MHz code used to be refused as "Not a Broadlink radio packet", and a 433.42 or 438 MHz code was saved at 433.92 MHz with a few stray timings at its start. It now keeps the frequency it was learned on.
- A Broadlink RM4 Pro radio code pasted into an infrared code box now says it's a radio code, with its frequency, and to add it with Add Signal. It used to be refused as unreadable.
- A radio code from a common plug or keyfob chip (PT2262, EV1527 and the like) that HAIR heard on a receiver that splits each frame off on its own now sends with the pause between repeats that its chip uses. It was sent with a 30 ms pause, which the device on the other end doesn't take as the start of a code, so it didn't respond. Codes already saved get the right pause on the next restart. A pause you set yourself in the radio editor is kept. Thanks to @kellcomnet2 for the report and for finding the cause (#4).
- A cover (screen or shade) now has Stop. A command or button named Stop, in any of the panel's languages, maps to the cover's own Stop instead of a media player's, and so does a French shade remote's "Arrêt". Up and Down map to open and close. Covers set up before this get their Stop back on the next restart. Reported by @platini76 (#313).
- A matrix air conditioner whose code file has its own "on" code now turns on from off when you pick a mode: HAIR sends On first, then the mode and temperature, as SmartIR does. It used to send the mode alone, which some units ignore while off. A new tick in the device's Power settings turns this off. Thanks @dsojoes (#323).
- A 40 kHz Pioneer infrared code pasted or edited into HAIR is sent as written, at 40 kHz, and its protocol chip shows it. It used to be rebuilt as a 38 kHz NEC code. Any NEC-shaped code stored at a carrier well away from 38 kHz is now sent as written too. Reported by @meisanerd (#325).
- A radio code in a Tuya Local store is set aside as radio when plucked. It could be read as a nonsense infrared code before.

## [1.4.0] - 2026-11-23 -- Waiting Room

### Changed

- A frequency typed into a radio receiver's "Other..." box that the receiver doesn't take is refused, and HAIR says which frequencies it does take. It used to be sent anyway.
- A new remote shows in the Sniffer on its first press. It used to wait for three.
- On the Devices page, a capture receiver's IR-RX or RF-RX badge shows its capture state: grey with no switch, gold when ready, green while listening.
- A matrix wig can be picked in the Closet tab of Add Device. It makes an AC device, as Adopt Device on the Closet card does, and the list shows its states where it used to show 0. The list also says signals, not states, for every other wig.
- The Closet opens faster, and so does the brand list in Create Remote. HAIR re-checks only the wigs that changed since the last look, not every wig every time.
- Device settings are laid out as cards. Each shows its name and a line saying what is set, and opens with a click. Inside the cards everything is in the panel's plain greys; blue marks only the open card's outline and its buttons. Power has one heading, with the Power button setting at its top.
- With an on/off power source (a binary sensor, switch, helper or device tracker), a Device or Remote that the source still disagrees with at the end of the settle time follows the source. A Power press the TV never got is undone even if the source never reports again. A new on/off source waits 180 seconds by default, enough for a presence tracker to notice; watt sensors are unchanged.

### Added

- A typed Remote that is a media player, fan, light or switch can have a power source, as a Device can: a power sensor with its two thresholds, or an on/off entity such as a presence sensor. The Remote's entity follows it, and after a Power press on the handset the source waits the settle time before it can overrule the press. Set it in the Remote's settings, which now have Save. A Device and its Remote each keep their own source.
- When a listening window hears a radio code HAIR can't read yet, such as a car key's, the Sniffer says so instead of showing nothing.
- An integration can tell HAIR how to set its radio receiver to any frequency, with a `frequency_number` (and `frequency_number_option` when the number feeds one of its presets). An always-on radio receiver can also report where it listens with `frequency_hz` at any time. The guide for integration authors is now [Receivers](docs/receivers.md).
- A KeeLoq or Somfy RTS remote's buttons can be triggers now. HAIR files each press by the part that doesn't change (the remote and the button), so every press of one button lands on one row and fires its trigger. A recording of a press it already heard is ignored. HAIR still never sends these codes. Rolling-code rows captured before this version stay as they were; press the button again.
- HAIR hears Daikin remotes that send one 64-bit frame and have one Power button (Daikin64). Every press finds its state on the card, whatever time the remote's clock is set to, and Power is heard as Power at any setting, so a device with "This device has one Power button" ticked follows it.
- A pinned remote can track a device without sending to it. In a device's settings, each pinned remote has one choice: send every press, send every press except Power, or track only. Track only is for a device that hears the handset itself: HAIR follows every press so the device's state stays right, and sends nothing, so volume, channel and fan speed no longer step twice. Requested by @dgaus (#294).
- An ESPHome config for an ESP32 dev board with a CC1101 radio module, in `esphome/esp32-cc1101-rf-proxy/`. It listens anywhere from 300 to 348, 387 to 464 and 779 to 928 MHz, set from its Listen frequency, and sends on one frequency you pick. Tested with a 433 MHz module.
- Grouped signals: a command on a device that sends other commands, from any device, in order, with a delay between each. Add one with + Grouped Signals on a device's page. It maps to an action, gets a button, and Test runs it. The delay counts from the end of the previous signal, 300 ms at least. Grouped signals stay out of a wig export and Save to Closet.

### Fixed

- In the Plucker, a remote read from a learned-code store no longer offers "+ Pluck signal". It has no blaster to replay a command by name, so the button only ever ended in "This blaster's integration is not available right now". Its codes come from the store: add one there and pluck the store again.

## [1.3.1] - 2026-11-18 -- Permanent Wave

### Added

- When infrared or radio is switched off in the Sniffer or the Remotes header, its glyph glows and keeps a blue dot as signals of that kind arrive, the way the hidden-remotes eye does.
- Radio commands and triggers show the short and long diamonds that infrared ones show, read the same way HAIR tells radio codes apart.
- The infrared code editor has Delete, as the radio one does: bottom left, only for a saved command or signal, with the same confirmation as deleting from the row.
- HAIR now hears self-learning Nexa and KAKU (KlikAanKlikUit) remotes, and others whose marks are all one length. For now they share one card in the Sniffer, with a row for each button.
- The radio code editor says when a pasted code is a rolling code, before Save: HAIR keeps it but never sends it.
- A radio receiver that can be retuned, like a CC1101, shows where it's listening on its pill in the Sniffer, and you can change it there. Codes it hears are filed at that frequency.

### Changed

- The radio code editor now looks like the infrared one: the code box, then the code's frequency with "Recognized as" and its pill, its address and data under that, then its diamonds.
- In both code editors the code's identity shows once, in the box, as "Recognized as" and its pill.
- The radio editor's Other frequency field shows "e.g. 433.92", offers common bands when clicked, and turns blue like a band button when it holds the frequency.
- The radio editor no longer says "Set by you." under the frequency, and clicking the band that is already picked no longer counts as a change.
- HAIR never sends a rolling code. A radio code from a KeeLoq or Somfy RTS remote cannot be a device command: Assign says so and stays off, and Make a Device, Adopt and wig export leave it out.
- The radio code editor names a pasted code's protocol as you edit it, the same as the infrared editor.
- When some frames of a pasted radio code do not match, the radio editor says which ones the code was read from: "6 of 8 frames agree; the code was read from those 6."
- A radio code's Send times has a short note, beside the field in the radio editor and under it in the Assign dialog: "As the remote sent it" or "Usual for this kind of remote". The note goes once the number is changed.
- The copy icon in both code editors copies the code in one click and shows "Copied", on plain http as well as https. Where the browser allows no copy at all, it selects the code as before.
- The Clipper has one Add Signal button for infrared and radio. Paste any code HAIR reads and the window shows the right fields for it; Add Radio Code is gone. A remote with no signals yet points at Add Signal and lists what can be pasted.
- Raw timings pasted into Add Signal show two chips, "Infrared, 38 kHz" and "Radio". HAIR picks one by trying to decode the timings as infrared; click the other to switch. Infrared reads them at 38 kHz.
- A radio receiver HAIR can't retune shows its one fixed frequency, or "auto" when it doesn't say where it listens.

### Fixed

- In both code editors, the copy icon no longer sits under the scrollbar of a long code.
- A Pronto code pasted into the radio code editor is refused as infrared, instead of being saved as a 315 MHz radio code.

## [1.3.0] - 2026-11-15 -- HARFing

### Added

- Radio codes show their remote's chip family in the protocol pill: EV1527, PT2262, HT12E, HT6P20 and KeeLoq. KeeLoq shows the serial and buttons only, never the encrypted part. If a label looks wrong, open an issue with a capture.
- The Candy Drawer now shows radio as well as infrared: presses, HAIR's own radio sends and their echoes, each with the band and the code as a `.sub` you can paste into the Clipper. Every received block says whether HAIR already knows the code (and what holds it) or whether it's new. New chips filter by IR or RF and by Known or Unknown. Radio static is counted on one line per receiver; turn on the Static chip to see it.

### Changed

- The add tiles on the Devices page have a plus button and a folder button. The folder opens a file to import, the same as dropping it on the tile.
- A command that a device has no emitter for now says which code, which kind and which device, for example "Power is a radio code and Bench Plug has no radio transmitter. Add one in the device's settings." When the device's radio transmitters cannot send the code's band, it says so with the band.
- Under a radio code's send count, the Assign dialog and the radio code editor say what the count starts at: as many times as the remote sent it when captured, or a usual count when that was not measured.
- The receiver and emitter pickers offer only the kind of hardware the work uses: radio for radio, infrared for infrared, and both when it holds both kinds or its kind is not known, such as a wig.
- A bright dot on an emitter or receiver chip now means it is picked. A chip that is not picked shows a dimmer dot in the same color, so connected no longer looks like on. Offline is still a hollow ember ring. A picked chip is the same green in every picker and on the device and Remote headers.

### Fixed

- A device of type Other is labeled Radio Device on its card when its codes are radio, IR Device when they are infrared, and Device when it has both or none yet. It said IR Device for all of them.
- Making a device from a radio Remote now gives commands that send. Remotes and devices made on 1.2.0 are repaired on startup; a button that can't be repaired waits for one press.
- A Remote made from the Sniffer, the Clipper, the Plucker or the Closet now shows on the Devices page without a reload.
- Make a Remote from the Sniffer, the Plucker and the Closet shows whether each receiver is online. Its chips were gray.
- A radio row in the Sniffer that a later press moves to a better carrier, such as a user-set 315 MHz back to a measured 433.92 MHz, now shows the new band at once instead of after a reload.
- A capture device's card on the Devices page shows its state again: gold when ready, green while listening, and gray until it has a switch.

## [1.2.0] - 2026-11-11 -- Blow Dry

### Added

- HAIR recognizes Proton remotes, the format of NEC Display projectors and televisions and of Proton and Audiovox equipment, and sends their codes as captured.
- The Closet builds irdb CSV rows in eight more protocols, Mitsubishi, RECS80, G.I. Cable, Dish Network, TiVo, Panasonic Old, Fujitsu and Proton, and reads rows named JVC{2} as JVC and RCA-38 as RCA at its 38.7 kHz carrier. About 93% of irdb's rows now import, up from about 84%.
- HAIR hears radio remotes on Home Assistant 2026.11 and later: keyfobs, ceiling fan remotes, plug handsets and doorbells, from any receiver on the new `radio_frequency` platform. On 2026.11 that is a Broadlink RM pro or RM4 pro with BroadSniff 0.3.0; ESPHome radio receivers follow with Home Assistant 2026.12, and ESPHome 2026.5 or later has the receiver side. Radio codes show in the Sniffer with their band, and alias, assign and trigger like infrared ones. An always-on radio receiver files new codes only inside a capture window opened from its pill. See [docs/rf.md](docs/rf.md).
- HAIR sends radio codes through any transmitter on the `radio_frequency` platform: on 2026.11 a Broadlink RM pro or RM4 pro, or an ESPHome radio transmitter. A device's radio codes go to its radio transmitters, a code's band is checked against what each transmitter can send, and a new radio command sends as many repeats as one press of the remote carried. The emitter picker groups infrared emitters and radio transmitters, and the Mirror shows each radio send with its band.
- The Clipper and the code editor take radio codes as a Flipper `.sub`, a list of timings or a Broadlink radio code, and wigs carry them as `hair-wig/5`.
- The top of the Sniffer shows every receiver as a pill. A solid `IR` or `RF` badge means the receiver is taking new codes now, and a pill glows when HAIR takes a code from it. A capture device's window opens from its pill, which carries pickers for the next window's carrier, length and type when the integration names them.
- The Sniffer filters infrared, radio and hidden remotes from three glyphs at the right of the receiver row.
- The homepage's Devices and Remotes headers each carry an IR and an RF glyph that filter the cards below them, and the Sniffer's IR and RF glyphs filter the receiver pills too, except a pill whose window is open. Both pairs are remembered in this browser.
- An air conditioner whose power code is its handset's one Power button, turning it on when off and off when on, can say so in Device Settings with "This device has one Power button." HAIR then sends that code only to change the power it shows, so turning off a unit that is already off no longer turns it on, and turns the unit on with the power code followed by the chosen setting. A setting changed while the unit is off is kept for the next time it is turned on, a state sent from the State Matrix card while the unit shows off goes out the same way as a turn on, and the power code sent from anywhere else flips the state HAIR shows. A power sensor or on/off entity set on the device keeps the shown state right. Thanks to @orthobots for the file and the report (GH #183).
- A remote pinned to a device whose power toggles no longer sends that device the power press it heard, since the device heard its own handset and a second press turned it back; the device's state follows the press instead. Pins made before this keep sending it, and each pin has a choice in the device's settings for a device that cannot hear the handset. A preset climate device now follows a toggle both ways, as every other device type does.

### Changed

- An air conditioner made from a climate wig now offers, in each mode, only the fan speeds, swing settings and temperatures that mode really has. A setting that never changes the code the unit is sent is not shown, so a dry mode stored with one code at every temperature shows no temperature, and a fan-only mode shows none either. The temperature range comes from the codes the wig still holds, so a thinned wig no longer offers temperatures it has dropped. After a mode change the card shows the fan and swing that actually went out, and goes back to the ones last chosen when the unit returns to a mode that has them. Requested by @marcos-mvs (GH #168).
- A fan speed or swing setting that the current mode does not offer is now refused by Home Assistant, rather than sent as a different setting.
- The Devices tab's hardware cards list one row per capability, with when each last sent or heard. Capture moved from the cards to the Sniffer.
- Editing a code in the Sniffer, the Clipper or the Mirror no longer marks it as heard just now. Its last seen stays with the last press, and so does a radio remote's band.
- A quick double press of a remote button now counts as two presses in the Sniffer, in triggers and through pinned Devices, for remotes whose frames mark a new press (NEC and JVC remotes and RC5/RC6 remotes, among others). An automation on such a button runs twice for a quick double press, as it already did for two slower presses. A held button still steps about three times a second, as before. Reported by @pbo10 (GH #237).
- A trigger with min hits above 1 counts a quick double press on such a remote as two hits, so a trigger set to 2 now fires on one quick double press.

### Fixed

- Proton remotes no longer read as GE-AC air conditioners on Home Assistant releases whose infrared library decodes GE-AC. The two formats are one frame layout on slightly different timing, and HAIR now tells them apart by it. Buttons and triggers saved from such a remote under GE-AC are read again on the first load after the upgrade.
- A radio trigger can no longer be limited to an infrared receiver, where it never fired. The trigger dialog's receiver list offers only the trigger's own kind of receiver, shows IR or RF beside each one, and lists always-on radio receivers too. A trigger already saved with the wrong kind is fixed by opening it and pressing Save.
- On an air conditioner's State Matrix card, the temperature tile that Send will use is shown as selected when the card opens, as the mode, fan and swing chips already were. It used to look unselected until a click, though Send always sent the right temperature. Reported, with the fix, by @mode0192 (GH #116).
- The Assign dialog's New Device tab on a radio row now asks for a radio transmitter instead of an IR emitter when none is chosen, and its header shows the row's band instead of an infrared carrier.

## [1.1.1] - 2026-11-07 -- Flat Ironed

### Changed

- HAIR keeps using its own decoder for a protocol until it has checked that the library's decodes the same codes the same way.

### Fixed

- A Dyson fan no longer ignores a press from HAIR after a different button. The fan's rolling counter belongs to the remote, not to each button, and has three values, so HAIR now keeps one counter per device, steps it in the order the handset uses, and picks up from a handset press that a receiver hears. Thanks to @channafam for the captures that settled it (GH #33).
- A climate set-temperature call that also names a mode now switches to that mode, so "heat to 26" sent while the unit is in cool or off goes out as heat at 26. Setting a temperature with the mode off turns the unit off and keeps the temperature for next time.
- After a long send of repeated frames, the last frames HAIR's own receivers hear are no longer mistaken for a press of the remote. The window that recognises HAIR's own sends stays open for as long as the send itself.
- A fan, TV, light, switch or air conditioner whose only power code is a toggle no longer turns on when asked to turn off while HAIR already shows it off, or off when asked to turn on while it shows on; HAIR now sends nothing in that case, and separate on and off codes are still always sent. A power sensor or on/off entity set on the device keeps the state HAIR shows right, so the toggle goes out when it is really needed. Reported by @channafam (GH #229).

## [1.1.0] - 2026-11-04 -- Volumizer

### Added

- HAIR recognizes JVC remotes, the 16-bit format of JVC televisions, video recorders and audio equipment, and sends their codes from the decoded value. A trigger made on one of these remotes before this release now also fires when the button is held long enough to repeat, not only on a single press.
- The Closet reads irdb CSV files. Each row names a protocol and its device, subdevice and function, and HAIR builds the code from them: NEC and its variants, RC5, RC6, MCE, Sony, Sharp, Denon, Denon-K, Panasonic, Pioneer, RCA, Aiwa and JVC. Rows in any other protocol are listed in the wig's notes, grouped by protocol. Requested by @felipecrs (GH #235).

### Changed

- The oldest supported Home Assistant release is now 2026.6, the first whose infrared library HAIR is tested against.

### Fixed

- The Closet writes the `pre` and `post` pulses a LIRC remote block states, between its pre data and the button code and after the button code, so such a remote's codes are stored as the remote sends them.
- RC6 remotes no longer read as Sony. Buttons and triggers saved from such a remote are read again on the first load after the upgrade, so each button is its own signal again and a device sends the RC6 code it was taught.

## [1.0.0] - 2026-11-03 -- Grown Out

HAIR is out of beta. 1.0.0 is the first release with a written promise of what stays the same across every 1.x release: entity ids, event names and data, device triggers, reading every wig format, and forward storage migration. The list, and what is internal and may change, is in [docs/stability.md](docs/stability.md). From here, patch releases fix, minor releases add, and anything that would break a setup waits for 2.0 with notice in the release before it.

### Added

- The Candy Drawer: a button at the top right of the Mirror opens a live, raw console of everything your receivers hear and everything HAIR sends, in a window of its own that can sit beside Home Assistant, or as a dialog over the panel where a separate window cannot open (the companion app, a phone, a blocked pop-up). Every press is its own block, repeat frames included, with its decode, Pronto and raw timings, and HAIR's own sends coming back are marked as echoes of the send above. Nothing is saved. Pause it, filter RX or TX, and use Copy all to paste the log into an issue. Suggested by @tr4nt0r.
- A Device's state can come from an on/off entity as well as a power sensor: a binary sensor, switch, input boolean or device tracker, such as the network tracker of a TV that joins Wi-Fi. On and home mean on; off and not_home mean off; any other state leaves the Device as it is. The settle time after each command applies as it does to a power sensor, and covers a presence or network sensor that is slow to notice the device switched off. Pick it in the device's settings, under Power state, from a searchable list. Requested by @broyuken (GH #232).
- [docs/stability.md](docs/stability.md): what every 1.x release keeps, and what is internal.

## [0.19.1] - 2026-11-01 -- Split-End Repair

### Fixed

- The paste box offers to correct a Broadlink code whose length field counts the whole packet, as some IR blasters write it; the code is converted only after you press Correct it, and is worth testing before you rely on it. Reported by @LBrinston (GH #216).
- On Home Assistant 2026.11, HAIR's climate entities no longer log deprecation warnings for their temperature unit, current temperature and target temperature. Reported by @NorbertHD (GH #231).
- The code editor keeps a converted code's notes on screen, such as the repeat count a Tasmota or Global Cache code carries.

## [0.19.0] - 2026-10-28 -- Extensions

### Added

- Fans whose one speed button steps through the speeds can now have their speed set. Map the button to the new Speed Cycle action, then enter the number of speeds in the fan's settings, along with whether off is one of the steps and, if not, whether turning the fan on resumes the last speed or starts at speed 1. HAIR presses the button as many times as it takes, half a second apart. The speed is HAIR's own count of presses, including presses sent through a pinned Remote, so a press the fan misses leaves it a step out; turning the fan off and on lines it up again. Requested by @broyuken (GH Discussion #201).
- A Remote can be given a type (media player, fan, light, switch or screen) under its name, the way a Device has one, and each of its buttons can be mapped to an action with the same ACTIONS label a Device's commands use. A typed Remote gets its own entity of that type, named as the remote, that follows the Remote's own handset presses. Its controls change only its own state and never send IR, so you can correct it by hand, and it comes back after a restart. A Device keeps its own state from what HAIR sends; the two are never synced, so you can automate against either. Picking a type maps the buttons for you when none are mapped yet: from the Device the Remote is pinned to, or by the buttons' names. The panel says before every type change what will be added, removed and mapped, and a typed Remote with nothing mapped says why its entity will not move. Changing or clearing a Remote's type removes its old entity. Make a Remote gives the new Remote its Device's type, mapping and settings (a fan's speed cycle among them), and Make a Device from a typed Remote copies them back. Requested by @broyuken (GH Discussion #172).
- The Closet reads Logitech Harmony device files and code sets.
- The Closet reads Global Cache code sets as Control Tower mails them, and the code box takes a single `sendir` code.
- The Closet reads Tasmota IR codes kept as text (`IRsend` commands, `IrReceived` console lines, raw timings), and the code box takes a single one. A file mixing codes of two formats HAIR cannot tell apart is refused with a note naming both.
- Auto-map recognizes more common button names, such as Power Toggle, Direction Up, Select and Stop.

### Changed

- The ESPHome configs protect over-the-air updates with OTA encryption, using the API encryption key you already have, in place of an OTA password, as ESPHome now recommends. They need ESPHome 2026.9.1 or newer, and `ota_password` (`ir_proxy_ota_password` for the M5Stack configs) can come out of your secrets. A device whose firmware is older than ESPHome 2026.9.0 takes one extra install: flash its current config once with 2026.9.1 or newer, then the new one. ESPHome stops accepting that older route in 2027.3.0. The full Athom config also puts a login on its built-in web page, from `web_username` and `web_password` in your secrets, since that page still takes firmware uploads that OTA encryption does not cover.

## [0.18.1] - 2026-10-21 -- Deeper Condition

### Added

- Every named Remote has a "Last pressed" event entity whose event types are its buttons, so one automation can react to "Last pressed: Power" or any other button. The event carries the button's name, its trigger id and its own event entity; the event type is the button's name as written, so renaming a button renames its event type, and an automation that must survive a rename can use the button's own event entity instead. A Remote with no buttons yet has the entity too, so it shows up in Home Assistant as a device with one entity.

### Changed

- A Device's media player, fan, light, switch or screen entity now follows every send HAIR makes to that Device, as the air-conditioner card already did: a HAIR button entity, `remote.send_command`, a send from the panel or a pinned Remote's retransmit moves its state, read through the Device's mapped actions. A command mapped as a toggle flips the state, and a power sensor, where one is set, still has the last word on on and off.
- The windowed-receivers guide for integration authors now recommends exposing the capture window as a switch rather than a button: a switch's state says whether the device is listening and lets HAIR stop a window early.

### Fixed

- A media player that was playing, paused, idle or buffering when Home Assistant stopped now comes back on after the restart. It came back off, so the next press of a toggle showed it on while the TV went off. Off, standby, unknown and unavailable still come back off.
- The first code HAIR sends through an emitter that had never sent, or was offline when Home Assistant last stopped, is now recognised as HAIR's own when another receiver hears it. It was taken for a press of the remote, so a Remote's trigger fired and a pinned Remote sent the code again; every later send was already recognised.

## [0.18.0] - 2026-10-21 -- BroadSniffed

### Added

- Simplified Chinese (`zh-Hans`) for the panel and the config flow, drafted by a programming assistant, marked "reviewer wanted" in both files and shipping a truncated `README.zh.md` like the other translated READMEs. The dictionary carries every key `en.json` has, keeps HAIR's brand names in English, and gives HAIR's own words functional Chinese terms rather than the barbershop metaphor. Contributed by @wrj97 (GH #207).
- A Broadlink remote set up with [BroadSniff](https://github.com/DAB-LABS/broadsniff) can now listen from inside HAIR. The Sniffer has a Listen row with one chip per remote: gold while the remote is not listening, green while it is, and a click starts or stops it. The chip drains over the listening window BroadSniff sets and glows each time a code is heard, and the glyph after its name opens the remote's settings in Home Assistant. On the Devices tab, the Broadlink's receiver card shows the same chip as an RX-CAPTURE badge, so a click there starts it listening too, and a core Broadlink emitter links to BroadSniff while BroadSniff is not installed. In the Sniffer, a signal now glows blue on its own row as it arrives, and the row heard last keeps a faint blue tint until the next one lands.
- Capture devices from any integration. A receiver that hears only while a capture window is open can say so with a `capturing` attribute on its receiver entity, and HAIR now treats any such receiver as it treated a BroadSniff Broadlink: a Listen chip in the Sniffer, an RX-CAPTURE badge on its Devices card, and the window opened and closed for you. The RX-CAPTURE chip on the card is split: the main part starts and stops a capture, and its caret opens a menu of the switch that opens the window. A switch the receiver names itself is final, even while the receiver is offline; otherwise the menu offers the switches on the device and any switch or toggle helper. Until a switch is set the chip and the card's icon are grey and a click opens the menu; then both turn gold. A capture device that goes unavailable keeps its card, shown offline, with the chip in ember and disabled. The chip now glows when HAIR hears a code from that receiver. The contract for integration authors is in [Windowed receivers](docs/windowed-receivers.md), with BroadSniff 0.1.0 and 0.2.0 as the worked examples.

### Changed

- Emitter and receiver chips show whether each device is online, selected or not: a green dot when Home Assistant can reach it, a hollow ember ring when it cannot, and an ember edge and wash on one that is selected but offline, in place of the amber the emitter chips used. This covers the device and Remote headers, the emitter picker (Add Device, Assign, Promote, Test emitter), the receiver picker (Add Remote, Duplicate, Make a Remote, the trigger dialog) and the Sniffer's Listen chips, which also cannot be pressed while their Broadlink is offline. On the Devices tab's Emitters, Receivers and Proxies cards the badges carry it instead: TX-NATIVE, RX-NATIVE and RX-CAPTURE each turn ember while their own entity is unavailable, so a proxy's TX and RX read separately, while each card's icon is solid when the part it shows answers and a hollow outline in ember when it does not: an Emitters card follows its emitter, a Receivers card its receiver, and a Proxies card every part, going ember if any one is down. Online icons are green, and a capture receiver's keeps the pointer finger and follows its Listen chip, gold when ready and green while listening; a card whose infrared entities are all unavailable also gets an ember edge and OFFLINE in its corner. The dots follow Home Assistant live, so hardware coming back turns green without a reload.
- The panel works on a phone. Below 768px the tabs are one row that scrolls sideways, with the active tab brought into view and a soft fade on the edge that has more; the panel draws its own menu button only when Home Assistant's is not on screen, so a phone no longer shows two; every tab's header keeps its title and count on one line with the tagline under it; a Sniffer remote keeps its stats on the line under its name, with Hide and Delete moved into the open row; and a Mirror row is laid out for the width instead of folding into single words. The Mirror's filters, the Closet's filters and the Closet picker in Add Device now share one chip style with the device pages' chips, at the same size, with their search boxes at the chips' height, and the Mirror names an emitter once when its entity name already repeats the device's name ("KinCony AGv3 1 TX", not "KinCony AGv3 1 KinCony AGv3 1 TX"; rows already stored keep their text). The header wrap is @myml's, from #209.
- Listen in the code editor and in the Fix window picks a receiver. The receiver it will use is named beside the button, with a menu of the others that says which open a capture window and which are always listening; Listen then hears only that receiver, and on a capture device opens its window for the listen and closes it after, even if the tab is closed. The last receiver used is remembered in the browser. Where HAIR hears only through the ESPHome event bridge, Listen hears everything, as before.
- In the code editor, Replace this code and its Listen now sit above the code box, and the box says what it takes: Pronto, Broadlink or Tuya, saved as Pronto.
- XIAO Smart IR Mate full config: the status LED stays dark while connected, blinks dim red while WiFi is down, and is now internal, so area-wide light commands no longer turn it on. Remove `internal: true` to control it from Home Assistant (see the README's note on areas). Touch fires once per press, and secrets come from `secrets.yaml`. Reflash to pick this up.

### Removed

- The Learn dialog, which nothing in the panel had opened since May, with the capture sessions and websocket commands only it used. Devices saved with its two capture fields still load, and the fields are dropped on the next save. Diagnostics no longer include `is_capturing`.

### Fixed

- The panel no longer breaks when a new version of HAIR loads over a page that is already open, as on a phone after an upgrade and restart.
- The device page's Emitters chips, the emitter picker in Add Device, Assign, Promote and Test emitter, and the Devices tab's Emitters cards name an emitter once when its entity name already repeats the device's name, as the Mirror does ("KinCony AGv3 1 TX", not "KinCony AGv3 1 KinCony AGv3 1 TX"). Hovering a chip or card still shows the full name.

## [0.17.5] - 2026-10-12 -- Root Touch-Up

### Added

- TDC-38 remotes now decode. These are the remotes of the Telekom Media Receivers, such as the MR401, and of Magenta boxes. HAIR had no decoder for them, and the way it tells undecoded codes apart could not see the difference between their buttons, so buttons whose codes had the same length shared one identity: the Clipper accepted one code of each length and refused the rest as already on the remote, the Sniffer would merge those buttons into one row, and a trigger fired on any of them. Each button is now its own signal, including a capture that the receiver cut off partway through its last frame. A trigger made on one of these remotes before this release now fires only on its own button, and a Sniffer row that had collected several buttons keeps the button of its stored code. Existing TDC-38 commands are sent from their decoded value after the upgrade, except one stored at a carrier other than about 38 kHz, which is still sent as captured. A press that does not decode at all is still matched the old way. Reported by @MaxRower (GH #206).
- The paste box in the Clipper, the code editor and Needs attention now accepts a Tuya base64 code (the `ir_code_to_send` value from Zigbee2MQTT) or a Broadlink base64 code and converts it to Pronto. The converted Pronto is what is stored and sent, and it is the same code a SmartIR import of it produces. Neither format records a carrier, so 38 kHz is assumed and the editor says so. A code copied with line breaks, or in the URL-safe base64 alphabet, is read as one code. A paste that holds several codes is refused with a pointer to the Closet, and a Broadlink RF code is named as one, since HAIR sends infrared only. Pronto pastes behave exactly as before.

### Fixed

- A command or catalog signal recognized as Symphony, such as a Dreo fan button, now sends the signal that was captured instead of one HAIR rebuilt from the decoded button. The rebuilt signal sent one or two frames where the remote sends four to ten, dropped the lead-in frames some of these remotes send first, and ended each frame in a way some emitters, including Broadlink, play as a 7 ms burst of signal rather than a pause. The button is still recognized as before; only what goes out on the air changes. Commands already set to use the captured timings are unaffected.
- A command or catalog signal set to send more than once keeps the pause between sends it was given when the code it sends changes length. The spacing is stored as the time from the start of one send to the start of the next, so a longer code left a shorter pause: a Dreo button set to send three times at 160 ms before the Symphony change above now sends a code of 157 to 266 ms, and went out with only the 10 ms minimum gap between sends. HAIR now records the length of code each spacing was worked out for. In the signal editor, changing the code, the ditto count or Bypass moves the spacing by the change in length before you save, and the spacing is saved with the length it belongs to. A length change made outside the editor, such as Bypass toggled on a row, is caught when the row is sent, which moves the spacing by the same amount. A spacing set before this release, or carried in from a wig, whose sends now run into each other is replaced when the row is sent by the spacing HAIR would suggest for that code today; one that still leaves a pause is sent as stored. The number of sends never changes, and when a spacing is raised, it is raised only as far as the 3 s limit on a press allows, and never cut below its stored value. The signal editor opens on the spacing the row is sent with and says when it was adjusted; saving keeps it. When a spacing is refused for that 3 s limit, the message now says how many sends fit.
- A lone Daikin settings frame closed by a receiver's short idle time is now recognized by its settings. A receiver ends every capture with its own idle as the last silence, and at ESPHome's default of 10 ms that silence is shorter than the gap a Daikin 216 frame ends with, so the settings identity took it for one more pulse, refused the frame, and the press was recognized only by the shape of its waveform. HAIR's settings identity now treats the last silence of a capture as its end, the way it already did for every stored code, so a press finds its state from its settings whether the receiver idles 10 ms or 80 ms.
- A press that only the receiver-tolerant match can place is no longer named as a neighbouring state when the remote's field map reads that press, and every state sharing that match, as other settings. That match rounds a press to a few timing levels so a receiver's drift cannot lose it, which also lets a drift across one level make a press look like its neighbour: with a TCL code file sent through a Broadlink to an ESPHome receiver, a heat_cool press at 83 was heard as 72. Only settings the code file varies are compared, and a press or a state the map cannot read is placed as before. Stored state indexes rebuild once on upgrade.

## [0.17.2] - 2026-10-08 -- Deep Condition

### Added

- A Mitsubishi Electric 144-bit handset press is recognized as the button you pressed, whether the receiver hands over the whole press or only the frame that carries the settings. These remotes join the Daikins among the families HAIR identifies by the settings their field map reads, so a press finds its own state even though the handset writes its own clock into every press and the air moves every edge. The field map was corrected first: it read fan only as cool and auto as i-feel, because it ignored one bit of the mode; it judged the Fahrenheit labels some of these remotes use as Celsius temperatures, and now reads them as Fahrenheit labels; and it said i-feel carries a temperature, which it does not. A press the file stores under several temperatures, such as dry or fan only, is named for what it pins down, and a pinned unit's card keeps its temperature, as for the Daikins. On a code file built from captures, a press may now be named for another capture of the same setting, and a pinned unit is sent that capture, which carries the same setting. Because the map now reads these codes differently, findings you had answered on a Mitsubishi Electric 144-bit remote come back once to be answered again. Stored state indexes rebuild once on upgrade. Existing commands and triggers keep matching without being re-learned, and a trigger learned from one press now fires on every press of that setting, including presses that did not fire it before. Sniffer rows of one setting that this makes one signal merge into the oldest row, which keeps every name the rows had, joined with " / ".
- [Receiver timing](docs/receiver-timing.md) explains the receiver settings every ESP32 config in `esphome/` ships: what `idle` does, the hardware ceiling on it, why `clock_resolution` has to move with it, which values work on which chips and which pass validation but break on the device, and how to check a config with `esphome config`. [Recommended IR hardware](docs/recommended-hardware.md), the buying guide for the boards HAIR has configs for and a few it does not, now has a photo of each board and is linked from the README and from `esphome/README.md`.
- An ESPHome config for the KinCony KC868-AGv3 (ESP32-S3) IR and RF controller, in `esphome/kincony-kc868-agv3/`: IR send on the seven tubes inside the box, IR receive, and the two IR extension cable ports ready to uncomment, with the same receiver timing as the other configs. It passes `esphome config` on ESPHome 2026.9.1 and has not yet been run on the hardware. The receiver pin settings follow the config Simon Says Home Assistant shows working on his unit.

### Changed

- A `hair_state_heard` event for a press whose code the remote's file stores under several settings now carries `null` for each setting the press does not pin down, and a new `spanned` field lists what each of those could be, for example `{"temp": [18.0, 19.0, ..., 30.0]}`. Its `cell_name` names the range ("dry / fan: auto / 18-30"). Those fields used to hold the last of the stored cells in the file, so an automation that passed `trigger.event.data.temp` to a service was handed a temperature nobody pressed; it never had the right number, and now it has to check for `null` before using one. Every event carries `spanned`, empty for a press that pins down every setting, and such an event is otherwise unchanged. The remote's last-heard row keeps all four settings, so + Trigger works as before.
- The Athom RF IR Remote configs carry their own receiver and transmitter blocks instead of taking them from Athom's package, so HAIR's receiver timing applies to them. The minimal config no longer imports the package at all and sets up IR only, with Athom's board settings, pins and ids; the BLE proxy, climate IR, RF, status LED and button it used to get from the package are in the full config. Like the other minimal configs, it now protects its fallback access point and OTA updates with `ap_password` and `ota_password` from your secrets file, where the package left both open. The full config already had its own receiver, but it set no `idle` and so ran ESPHome's 10 ms default, which splits an air-conditioner press into several codes; it now ships the same values as the other configs.

### Removed

- The legacy `on_pronto` event-bus bridge is gone from the ESPHome configs and the README. It sat in every config, commented out, for Home Assistant 2026.4 and 2026.5; on 2026.6 and later HAIR receives through the native infrared receiver entity those configs already register. Raising HAIR's minimum Home Assistant version is a separate change.

### Fixed

- A heard state whose code the file stores under several temperatures or fan speeds no longer moves a pinned unit's card to whichever of them the file lists last. Code files often store dry mode, and in some families fan only or another mode, as one code repeated under every temperature, because the unit ignores the temperature there; ten of the fifteen field packs do this somewhere. HAIR heard every such press as the last of those cells, so dry pressed at 24 on the handset was shown as dry at 30, the thermostat moved to 30, and the next cool from Home Assistant went out at 30. The press is now named for what it pins down ("dry / fan: auto / 18-30") on the last-heard row, the card and the Mirror, and a trigger made from it is offered under that name. A pinned unit's card keeps its own temperature, fan or mode wherever the result is still a cell carrying that code, and keeps its temperature where the file stores the whole branch as that one code, so the next cool goes out at the temperature you set. The code sent to the unit is exactly the one it was sent before. Stored state indexes rebuild once on upgrade. Found on the Daikin 152 remote from GH #183.
- A code file built from one capture per state no longer refuses its own states when two captures of one state differ outside the bits the field map reads. Such a file stores, for example, dry once per temperature with each cell its own capture of the handset, and no two captures are the same waveform even where the air conditioner reads exactly the same settings from them. HAIR counted every such pair as two different codes claiming one state and answered neither, so a press of that state was often heard as nothing at all. Captures that decode to the same bytes in the same mode of the same lattice now count as one code: a press that was heard as nothing is heard as that state, a press that was already heard is heard and sent exactly as before, and the cells are named and dialed as one group, as cells sharing one code already were. Captures that read the same in two different modes, or a preset's capture beside a main state's, are still refused. This helps files built from captures, for the families HAIR identifies by the settings their field map reads; the published code files for those families already heard every state. Stored state indexes rebuild once on upgrade.
- A press that a receiver splits into its frames is recognized from the frame that carries the settings for every family HAIR identifies by the settings its field map reads, not only the Daikins. A frame on its own now carries the same identity as the whole press when that family's field map says the one frame holds every setting and no other family claims it. The Mitsubishi Electric 144-bit remotes are the first family this reaches: an ESPHome receiver at its default idle setting hands over their two frames separately.
- A capture that opens with a stray burst is no longer heard as a stored state that happens to open with one too. Some code files start a few codes with a single short mark and a long silence, left over from the capture that made them, and HAIR identified such a code by that burst alone. On a remote whose file had one such code, any capture that began with a similar burst and could not be read otherwise was heard as that state, and a pinned unit was sent that state's code. HAIR no longer identifies a code by such a burst, so those captures, and a replay of such a code with its burst, may now be heard as nothing. The codes themselves still send as before. In the same way, a stored code that does not read as its family's field map describes is no longer identified by the part every code of that family shares.
- A Fujitsu code built in Needs attention from one press of the real remote now carries a check byte the air conditioner accepts. Fujitsu closes its frame with 0xD0 minus the sum of the seven bytes before the check byte, and the repair wrote 0xD0 plus that sum, so every code it built read as the right setting but carried a check byte the unit would reject. The repair now computes every check byte exactly as HAIR's reader checks it, and a built code that still breaks a check its field map vouches for is no longer offered as a fix.
- A press on a preset such as Eco heard after a restart is reported and re-sent as the preset's state, not the main state. The stored state index kept each state's coordinates but not which lattice it belonged to, so once Home Assistant restarted, an Eco press at cool / fan: auto / 22 was marked as the main state at the same coordinates, which is a different code. A remote pinned to a unit also sent the unit's main-lattice code for a preset press even before a restart; it now sends the unit's own code from that preset lattice, or nothing when the unit has no such lattice and no code with the same bytes. Stored state indexes rebuild once on upgrade.
- A pasted or pressed code for a Needs attention row on a Daikin 216 remote's swing or a Daikin 152 remote's powerful setting is now checked on that setting: a code that sends the wrong vane or the wrong powerful setting is answered as a press that did not match, where before it was accepted whatever it sent. Such a row is offered a fix only where another cell of the remote already sends that setting; most of these rows are copies of a neighbour and still ask for a fresh capture. Fixes are also judged by what the field map says applies in each mode, so a fix for a dry or fan-only cell is no longer refused for a fan speed or temperature the unit ignores there, a fix that would leave a setting wrong (such as a trimmed Daikin 216 code that sends swing off for a vertical swing label) is no longer offered, and a Daikin 152 fan code built from one press is no longer built from a neighbour whose powerful or economy setting it would carry along.
- The ESP32 ESPHome configs in `esphome/` validate again. Since 0.15.0 they set `idle: 100ms`, but the ESP32's receiver can only count so much silence at ESPHome's default clock, about 32 ms on the C3 and S3 and 65 ms on the original ESP32, so `esphome config` stopped with `config 'idle' exceeds the maximum value of 32767us` (`65535us` on the original ESP32) on six of the eight configs, and a user on a KinCony KC868-AGv3 (ESP32-S3) had to drop to 20 ms, which splits air-conditioner presses again. They now ship `clock_resolution: 400000` with `idle: 80ms`, which validates on every ESP32 variant, converts timings exactly, and still clears the longest air-conditioner gap we know of, about 35 ms on a Daikin, by more than double. A slower clock such as 250000 also passes validation, but reports every timing 25 percent long and cannot run on the original ESP32; [Receiver timing](docs/receiver-timing.md) has the details. The README's ESPHome example carries the same values.
- The ESP32 ESPHome configs in `esphome/` now give the IR receiver room for the longest air-conditioner presses HAIR reads. ESPHome keeps 192 mark-and-space pairs per capture by default, and a Daikin 152 press is 293, a Mitsubishi Electric 144-bit press 292, TCL 112 228 and Panasonic 216 220, so on the shipped configs those presses stopped partway and never reached HAIR whole: a test receiver on an original ESP32 cut every capture at 193 pairs. The configs on the S3 and C3 now set `receive_symbols: 384`, which costs about 1.5 KB of RAM. On the original ESP32 the capture also ends when the receiver's share of the RMT memory is full, so those configs set `rmt_symbols: 384` as well, 6 of the chip's 8 shared blocks. The Athom RF IR Remote full config, whose IR and 433 MHz RF transmitters and receivers share that memory, gives the IR receiver 320 and cuts the RF receiver to 64, still about twice a 433 MHz code. [Receiver timing](docs/receiver-timing.md) explains the limits on each chip and what a board that runs out of RMT memory logs. The README's ESPHome example carries the same buffer.
- Needs attention now opens on a remote whose temperature labels its field map cannot encode, such as a Fahrenheit TCL remote, where before it failed to open. On any remote, a temperature label the map cannot encode is no longer reported as a wrong temperature: a Fahrenheit Gree remote showed every temperature cell as sending the wrong temperature. The comb report now counts those cells as outside the range the map covers.
- A code pasted for an air conditioner cell in Needs attention that the remote's field map cannot read at all, such as a code from another remote, now needs the same Use it anyway a code reading as a different setting needs. Before, it was written silently, and a damaged code of the right shape could clear the row without a trace. A pressed code the map cannot read already needed Use it anyway. The record of a code written that way, pasted or pressed, now says why it could not be read. A pasted code that reads as a different setting now offers Use it anyway too, where before the refusal showed as a plain error, and the question it asks is about the code you pasted, where before it said it kept hearing a different press.
- A device with a power sensor no longer flips back to its old state on the plug's next report after HAIR sends it a command, and forward again on the report after that. Smart plugs report every 10 to 30 seconds, so the first report after a send usually still shows the old draw, and HAIR took every report as the device's real state. The sensor now gets a settle time after each send, 20 seconds unless set otherwise in the device's settings, and a report that agrees with the command ends it early. If the device did not respond, the sensor still corrects it after the settle time, with the first report the plug made after the command. A settle time of 0 keeps the old behaviour.

## [0.17.1] - 2026-09-30 -- Tidy Up

### Changed

- Every air-conditioner frame description now states which of its frames carry settings, not just which one carries the main block. Two families keep a setting outside that block -- TCL carries a quiet flag in its first frame, and Gree carries the vane position in its second -- and nothing reading the descriptions could tell, which meant two different presses could be treated as the same one.
- An answered comb finding on an air-conditioner remote now stays answered until the description that raised it changes the way it reads that code. Keep, Keep Both and Keep on the Unusual card were tied to the whole description file, so editing a note or a measurement figure in it brought every answered finding for that family back. They are now tied only to the parts that decide what the description reads and judges. Working that out differently moves every description once, so on the first start after upgrading, findings you had already answered come back one last time to be answered again. From then on, edits to a description's notes leave your answers alone.

### Fixed

- A Daikin handset press is recognized as the button you pressed. 0.17.0 stopped Daikin presses being heard as Off by having them match nothing, because every Daikin 216 code opens with the same preamble. HAIR now builds a press's identity from the frames that carry the settings, as the air conditioner's field map names them, so a press finds its own state whether the receiver hands over the whole press or only the frame that carries the settings. The same applies to Panasonic 216, TCL 112 and Daikin 152, the families whose setting frames have been measured against their maps' own source files. Every other family is identified exactly as before. Stored state indexes rebuild once on upgrade, and existing commands and triggers keep matching without being re-learned.
- Daikin 152 codes are read whether or not they start with the short leader burst a handset sends first. Some code files for these remotes write every state without it, while their Off, captured from a handset, has it, so HAIR read the Off and none of the states: nothing in the states could be checked against its label, and a handset press could not find its state. The field map now says the burst is optional, and HAIR reads a code the same way with or without it, from the same frames, so a handset press whose settings match a stored state finds that state. Only this family changes. Because the map now reads codes it did not read before, findings you had answered on a Daikin 152 remote come back once to be answered again.
- Daikin 152 powerful, economy and sleep are read as settings of their own rather than as fan speeds. The field map read powerful as fan auto, so every powerful code sent at another speed was reported as a wrong fan speed, 84 of them on one remote. Each code now reads the speed it actually sends, with powerful on or off beside it, and fan-only codes are checked against their fan label like the other modes. Swing, economy and sleep are read but not checked yet, because no handset capture that turns them on and off is on file.
- A trigger learned from one Daikin state no longer fires on every Daikin press. The trigger matcher trusted a decode of that shared preamble before anything else; it now sets aside a decode that does not cover the whole press, so the comparison reaches the part that differs. Triggers in other families match as they did.
- A Daikin handset press finds its state even when the handset writes bytes the imported code file does not, and a press the receiver splits into frames is recognized from the frame that carries the settings. A handset puts its own clock and timer into every press, so its codes never matched a file byte for byte; HAIR now compares only the settings the field map reads, which the handset and the file agree on. This covers Daikin 152 and Daikin 216 remotes. Stored state indexes rebuild once on upgrade, and existing commands and triggers keep matching. Reported by @orthobots (GH #183), whose remote file and handset capture are what the fix was measured against.
- Deleting a command or a trigger now removes its entity from Home Assistant for good. HAIR took the entity out of the running system but left its entity registry row behind, so the deleted button or event stayed in entity pickers as unavailable, still attached to the device, and survived restarts. Both delete paths now remove the row as well. Rows that earlier versions left behind, including those of deleted devices, are cleared once at startup: only rows whose unique id is one of HAIR's own button, trigger or device-entity shapes are considered, only when their command, trigger or device is gone from the store, and never when the store failed to load or came up empty while the registry still holds HAIR rows. Reported by @kilrah (GH #186).

## [0.17.0] - 2026-09-28 -- Layers

### Added

- The Plucker reads OpenIRBlaster code libraries. OpenIRBlaster keeps every code it learned in `.storage/openirblaster_<config entry id>`, and HAIR now imports them read-only, the same way it reads Broadlink and Tuya Local stores. From OpenIRBlaster 1.3.2 the file stays when the integration is removed, so it can still be plucked afterwards; on 1.3.1 and earlier, deleting the OpenIRBlaster entry deletes the file, so pluck first or update before removing it. That file is a flat list of codes rather than the subdevice map the other two use, so the whole library becomes one plucked remote, named after the store itself ("Den Blaster", not "Den Blaster: OpenIRBlaster"). Each code keeps the carrier OpenIRBlaster measured when it was learned, which matters because a code re-learned through ESPHome comes back at 38 kHz; a code with no usable carrier falls back to 38 kHz and is recorded as assumed. An entry that cannot be read is counted in the landing summary and never costs the rest of the library. The store is named after the OpenIRBlaster config entry's title, found through the entry id in the filename. The Plucker's empty card mentions OpenIRBlaster only on an install that has the integration loaded or a library on disk. Contributed by @jaycollett (GH #169, #175).
- Thinning: remove the states a unit does not have. A matrix wig imported from a file often carries combinations the hardware ignores or the handset never sends, and the only way to get rid of them was to repair cells one at a time or leave HAIR and edit the file. The STATE MATRIX card on a device now has an edit pencil. It turns the card into a list of lattices and modes where every value is a keep or remove toggle: narrow an axis, drop a mode, drop a whole preset lattice, or drop the separate On code. Off cannot be removed. Saving writes the device once and makes a new wig beside the original, the same way a repair does, so the original stays in the closet and re-adopting it is the undo. The save retires every fitting on the old lattice, including your own, and says so before you press it. A trimmed wig carries a record of what was removed, with no codes in it, and its card's summary line ends with what the trim cost ("trimmed from 143 to 77"). Comb portholes on removed cells go with them.
- The Save dialog's exclusion picker says where a state the unit does not have belongs: removed on the STATE MATRIX card, not excluded on the checklist.
- Preset lattices are on the fitting checklist. A wig that carries extra lattices signs them along with the rest of its codes, but the checklist only ever walked the main lattice, so a Perfect Fit could mean every row of the main lattice while a signed preset nobody pressed rode along. Each extra lattice is now sampled by the same rule the main one is, grouped under its own name in the Save dialog, and TEST sends that lattice's code rather than the main lattice's at the same coordinates. A bundle that covers only the main lattice is no longer complete on such a wig. The checklist grows by five to eleven rows per preset on the files measured. A wig without extra lattices has exactly the checklist it had, the same digests and the same completeness answer, and nothing already signed changes.
- Preset lattices are reachable from the device card. A climate wig that carries extra lattices -- a complete mode / fan / swing / temperature set for a preset the main lattice has no axis for -- could be imported, validated and signed, and then nothing could show or send one of those codes. The card now has a lattice row above the dimension browser: pick a preset and the browser redraws from that lattice's own vocabulary, which is usually narrower than the main one. A cell picked there sends, saves as a command, and mints a trigger exactly as a main-lattice cell does, and a saved one is an ordinary command that dashboards, buttons and the preset star all work on with no knowledge of lattices. A device whose wig carries no extra lattices shows no lattice row and is unchanged in every respect.
- A state heard off the handset is recognized when it belongs to a preset lattice. Those codes were not in the listener's index, so pressing Eco on the remote raised nothing and drew no last-heard row, while the card could browse that same state and mint a trigger on it that would then never fire.

- An Unusual card in Needs attention. Some findings mean a code looks unusual rather than that it is wrong: its frames are shaped differently from the rest of the remote, or a capture ends in a stray burst HAIR cannot trim. Those rows used to ask for a fresh press, and a button that really sends that shape sends it every time, so the row could never clear and kept a Perfect Fit waiting. They now sit on their own card with Send, Fix and It Works, Keep It. Keep opens once you have sent that code from the same window, records the same kind of answer Keep Both does, and holds until the code's bytes change. Unusual codes no longer hold up a Perfect Fit. A stray burst HAIR can trim stays under Fixes ready. Raised by @nbarnard (GH #177).
- HAIR reads the settings inside Panasonic and Fujitsu air conditioner codes. Two new field maps: `PANASONIC216` (two frames, 64 and 152 bits; temperature and mode ratified, fan speed and power provisional, swing not mapped because only one source file carries it) and `FUJITSU128` (one 128-bit frame; mode and swing ratified, fan speed provisional). Fujitsu temperature is deliberately left out: the value counts from each remote's own minimum, so no fixed reading is right for all of them. With a map, Needs attention can check each code against its label. A Fujitsu or Panasonic device may show new rows after upgrading: those are codes whose label and contents disagree, which HAIR could not see before. On one real Fujitsu AR-RY4 file, every cool / quiet and fan only / high code labelled swing off turned out to send swing on.
- The field-map schema is v0.4: a `checksum_sum` rule takes an optional `scale`, for check bytes that fall as the payload rises (Fujitsu's is 0xD0 minus the sum). Every existing map computes exactly as before.

### Changed

- The ESPHome configs for the M5Stack IR Unit and the XIAO Smart IR Mate (full variants) set the status LED with `channel_colors`, which replaced `rgb_order` in ESPHome 2026.8.0, and declare `min_version: 2026.8.0` so an older ESPHome says why instead of failing validation. Contributed by @Didgeridrew (GH #167).
- CONTRIBUTING asks contributors to leave the built panel bundle (`frontend/dist/`) out of pull requests. It is rebuilt from the merged source at merge time.
- A cell in a preset lattice reads with the lattice in parentheses first: "(eco) cool / fan: auto / 22". A main-lattice cell's name is unchanged. This is what keeps two lattices saving the same coordinates from minting one command that the second save quietly replaces.
- A saved state row records which lattice it came from, so sending it later moves the card to the state it actually transmits. A row saved before this carries no lattice and reads as the main one, which is what it was.

### Fixed

- A Daikin handset press is no longer heard as Off. Every Daikin 216 code opens with the same constant frame, the protocol decoder reads that frame as a valid code on its own, and the cell index kept whichever cell it filed last under that shared key, which was Off. So every press of every button was recognized as Off, and a Daikin remote pinned to its unit sent Off on every press: on a test bench, pressing cool 24 on the handset turned the unit off. This has been the case since v0.10.0, when the matrix listener arrived. Daikin 152 had the same problem and collapsed onto one wrong cell. The cell index now refuses any key that two different codes share, on every tier, and never trusts a decode that does not cover the whole capture. Daikin presses therefore match nothing in this release, which is safe; recognizing the button actually pressed needs HAIR to read the frame that carries the settings, and that comes next. Stored indexes rebuild once on upgrade.
- Two Daikin field maps read nothing. `DAIKIN152` identified none of its own codes because a 5-bit leader block closed a frame early; the map now declares its four frames. `DAIKIN216` accepted Panasonic and Mitsubishi Heavy codes at the layout step and refused them later; a wider frame-gap window now separates the families. Across the public code libraries, the share of air conditioner codes HAIR can identify rises from 45.3% to 58.6%, and no code changed family.
- A Fujitsu Off code is no longer flagged as malformed. Fujitsu sends power as a 7-byte command while its state frames are 16 bytes, and the comb judged Off against the state frames. Power codes now sit outside that comparison, a power row in Needs attention can be tested, repaired and kept as a power code, and the repair no longer says the cell is gone. Findings are re-combed live, so a stale mark clears without re-adopting the wig.
- Captures heard in the last half minute before Home Assistant stops are kept. A graceful stop does not unload config entries, so the signal store's flush on unload never ran and anything still inside its 30-second write delay was lost. The store now also writes at Home Assistant's final write stage.
- HAIR no longer uses the device registry lookup Home Assistant deprecated. An identifier is unique inside one config entry rather than across a whole install, so 2026.8 replaced that lookup with entry-scoped ones, and 2026.9 logs a warning every time an integration still uses the old one: a test instance collected 46 of them. HAIR now asks for its own devices by its own config entry, and for the Broadlink blaster behind a pluck source by Broadlink's, which is the more precise question in both cases. The old call is kept only for Home Assistant 2026.4 through 2026.7, which do not have the new ones, so the supported range is unchanged. Home Assistant removes the old lookup in 2027.8.0, where it would have broken every device lookup HAIR makes.
- A wig saved from a device keeps its brand, model, notes and identity anchors. A device holds none of those, so every wig the repair and trim write-through minted arrived without them and the next person adopted an unbranded copy.
- A comb porthole is no longer written into a saved wig as a flat signal. A porthole is a view of a lattice cell, so the wig carried the same code twice, and adopting it gave the next person a plain command beside a lattice that already had that state.
- Deleting a comb porthole tells the running climate entity. It removes a lattice cell, and the entity kept offering that state until the next restart.
- A state heard off the handset rings only in its own lattice on the remote's card. The card matched the heard state by coordinates against whichever lattice was on screen, so pressing Eco at cool / auto / 22 lit the main lattice's cool / auto / 22 tile, which is a different code.
- The thermostat no longer follows a preset-lattice send. Those coordinates name a cell in a preset lattice, and the same coordinates in the main lattice are a different code, so the dial would have moved to a state nothing transmitted. The readout says what went out; the dial stays where the main lattice put it. A starred preset-lattice row no longer restores as the preset after a restart, for the same reason.

## [0.16.0] - 2026-09-17 -- Walk-Ins

### Added

- Apple remotes decode. An Apple remote sends an NEC-shaped frame whose last two bytes are not the checksum NEC expects, so every press used to be refused. HAIR now reads them: the third byte carries the button and a parity bit, the fourth carries the remote's pairing id, and the id becomes part of the signal's identity because a paired box acts on it. Two remotes paired to two boxes are therefore two identities for the same button, and re-pairing a remote mints a new one, which is honest but does mean a trigger built on the old pairing has to be pointed at the new one. The ditto control is available on these rows, since an Apple remote repeats the way any NEC remote does. The parity rule the decoder checks holds on 432 of the 465 frames measured at Apple's address; the 33 it does not hold on (renderings with the parity bit left unset, and one accessory's own button table) stay raw rows rather than being guessed at, so a device carrying one of those tables can show some buttons decoded and others raw.
- The 42-bit NEC frame decodes, in both the readings in circulation: one that checks the two complements it carries and one that reads the same 42 bits as a wider address and command with no check at all. The checked reading is tried first.
- Flipper files carrying NEC42, NEC42ext and Pioneer lines now import instead of being turned away, and they import with or without the optional protocol library installed. A Pioneer line is read the way the Flipper wrote it, as an 8-bit address and an 8-bit command with the two inverse bytes implied, and is stored at its 40 kHz carrier with the protocol bypass set so that carrier is what goes out. A field too wide for its protocol is refused by name rather than quietly trimmed, so a line HAIR cannot represent is reported instead of transmitted wrong.
- RC5 and RC6 remotes import from LIRC configuration files. A `lircd.conf` block flagged RC5, RC6 or SHIFT_ENC used to be skipped, because its rows are stated as protocol fields rather than as timings. HAIR now reads the address and command out of the file's own fields and rebuilds each row through its own RC5 or RC6 encoder at 36 kHz. The toggle bit, which a real remote flips on alternate presses and which means nothing on its own, is located from the block's `toggle_bit_mask` or `toggle_bit` and pinned to zero, so a button is one code rather than two. RC6 mode 0 and the mode 6A customer form both read; a field too wide for the protocol it is going into is refused by name rather than quietly trimmed.
- Flipper files carrying RC6, RC5X and RCA lines now import, at the field widths the Flipper firmware itself writes them in. Kaseikyo lines are still skipped: the firmware's own code contradicts itself on how wide the command field is, and a code guessed at is worse than a code left out with a reason.
- Climate files that declare presets at the top level now import whole. Such a file carries a complete mode / fan / swing / temperature lattice under each preset name, so the lattices are peers rather than cells of one another. HAIR reads the first declared preset as the matrix and keeps every other preset as an extra lattice beside it, in the file's own words, instead of flattening the preset level into the fan or swing vocabulary. A wig that carries extra lattices declares the new `hair-wig/4` and will not load on an older HAIR; that is the price of having those codes covered by the same signature as the rest of the file. A file that carries them under an older stamp is refused by name, because the two readings would hash it differently. A wig without them is still `hair-wig/3` and hashes to exactly what it always did. Documented in [the wig format](docs/wig-format.md).
- Codes with no carrier are read, stored and sent as themselves. A learned Pronto code whose header is `0100` states a time base where an ordinary code states a carrier frequency, which is how some equipment writes a code that has to go out unmodulated. HAIR refused those codes as malformed; it now accepts, validates, stores and exports them, and when one is sent, whether from a device command or from the catalog's Test button, it is offered only to an emitter that can transmit without a carrier. If no emitter can, the send is refused with that reason instead of going out modulated and looking successful.

### Fixed

- Dropping a file that files more than one wig now says what landed. A LIRC file holding four remotes filed four wigs and the panel said nothing at all, so a successful import looked like a dead drop. The closet now names what it filed, up to four names with a count for the rest, and reloads the list. A drop that files nothing says that too, instead of saying nothing.
- A Flipper NECext line no longer loses its fourth byte. HAIR rebuilt that byte as the complement of the third, which is right for an ordinary remote and wrong for any file that states something else there: an Apple remote's pairing id was being replaced with a number the remote never sends. Files whose fourth byte was the complement are unaffected and produce exactly the code they always did. Two kinds of file change: one whose fourth byte is not a complement, and one written as NECext with an address of 255 or less. For both, the frame on the air now matches the file: the importer checks every line it renders against what HAIR's own encoder would rebuild from the decoded identity, and where the two differ the row is stored with the protocol bypass set, so it transmits the stored bytes rather than a re-encode. The identity shown for a low-address NECext row changes as a result (the address reads as the file wrote it rather than as an 8-bit address with its complement), so a trigger or pin built on the old identity of such a row has to be re-pointed. Reported by @zelch (GH #124).
- A 42-bit signal can no longer be rebuilt as a 32-bit one. The label lookup matched "NEC42" against the NEC family's bit-count rule, so a stored 42-bit identity would have transmitted a truncated frame.

### Changed

- A universal remote library file dropped on the closet is turned away by name now. These are the one-per-device-type files that carry the same handful of buttons for hundreds of models; HAIR files one remote per wig, so the refusal says what the file is, how many models it holds, and how to make a single-remote file out of the block you want.
- Every imported row records the carrier it will transmit on and where that number came from: the file's own declaration, the protocol's nominal frequency, or HAIR's 38 kHz assumption when nothing states one. The assumption now lives in one place instead of eight, and it applies only when a value is genuinely absent. A file that states zero is a code with no carrier, not a file missing a number.
- The new readers go through the same check every other reader already does. A row whose decoded identity cannot rebuild the code as the file wrote it is stored with the protocol bypass set, so it transmits the stored bytes rather than a re-encode.
- A fitting no longer has to cover the whole wig to be saved. The save dialog records the rows you proved, however many that is: check some and the button reads Save Fitting, check all of them and it reads Save Perfect Fit, check none and it is a plain Save that writes the wig and no claims. Nothing signs without the oath, and nothing signs an empty checklist.
- There are two names for a wig now, and only the second is earned. A wig is a wig, with no suffix and no badge, whether it carries no fitting or one that covers part of it. A Perfect Fit is a wig one person proved every row of in one fitting, and it keeps the green tick, the -perfect-fit download name and the top of the shelf. Two fittings never add up: somebody else proving half the wig leaves your checklist starting empty, and the closet still reports what everybody proved between them.
- The route that opens the checklist is called Fit This Wig, since it records a fitting of any size rather than only the best case. The closet's Fitted and Not fitted filter chips are replaced by one Perfect Fit chip, and the claims ledger calls a bundle that covers part of a wig a Fitting rather than Incomplete, beside the row count it already showed.
- Replacing a wig that carries a fitting covering part of itself now says so before the replacement, naming who fitted it and how far they got. Only a Perfect Fit said so before; a partial fitting retired in silence.
- **Dyson identities have moved, and stored rows are migrated on the first start after upgrading.** The rolling counter is in the last two bits of the frame, not the two just after the device code, which is what the protocol definition, the upstream code table and the rendered codesets all say. Reading it in the wrong place split one button across as many as four identities and is the likely cause of the reported one-in-three reliability. Every saved Dyson row is recomputed so it keeps transmitting the frame it always did; wig files store the code itself and need nothing. The reported values for a fan change as a result, so a Dyson row will show a different function number than it did before. Whether the counter cycles through four values or alternates between two is still open, and the transmit side is deliberately unchanged until a hardware capture settles it. Reported by @Esp32-zapper (GH #33).
- Pioneer remotes are still reported as NEC, on purpose. What separates the two protocols is the carrier, which a receiver strips before HAIR sees anything, and every remaining timing sits inside NEC's tolerance. A Pioneer line imported from a file is stored with its correct 40 kHz carrier; its identity still reads NEC, because that is all the air can honestly say.
- Kind is a dropdown now, from one list. The Closet editor's free-text box and its self-growing suggestion list are replaced by the same dropdown the save dialogs show, and the save dialogs grew a kind field they never had. Twenty-six words plus Other, with the device type each one seeds when you adopt the wig, so two people filing the same kind of remote file it under the same word and the Wig Shop can find both. Your files are not rewritten: a wig whose word is not on the list keeps it, reads as Other with its own value shown beside it, and only changes if you pick something.

## [0.15.0] - 2026-09-12 -- Even Cut

### Added

- A send spacing you can set. A command or signal that sends more than once now takes a millisecond gap between those sends, measured start to start, and the editor opens on what the code is spaced at today so the number you adjust is the cadence it already has. On ESPHome and Broadlink emitters the whole burst goes out in one call and the gap is exact; other emitters keep sending one frame per call at their own pace, which the editor says plainly rather than promising a cadence it cannot hold. It also names the two ways a value can be refused: a code longer than the gap asked for, and a combination that would hold the air for more than three seconds. Rows saved before this transmit exactly as they always did until somebody opens one and saves it. The value travels in wig files beside the send count, and stays out of every code digest, since what a gap does to the waveform depends on the emitter rather than on the code.

### Changed

- The remote rows in the Sniffer, Clipper and Plucker lost their inline controls. Delete is an X in the row's top-right corner, the Sniffer's hide and restore are an eye in the bottom-right corner, and both stay faint until you hover the row (on a touch screen they sit at half strength all the time). The expand chevron is a plain stroked mark with a little weight to it, and the Sniffer's footer button now reads Show hidden. "Hidden" replaces "dismissed" everywhere the panel says it.
- Save in the signal editor is enabled whenever the row is valid, not only after a change, so you can open a row to check it and leave through Save.

### Fixed

- A repeated send no longer leaks its own echo into the trigger pipeline. HAIR's echo ticket was worth one claim and lived for a fixed window, which is right for a single frame and wrong for a command that fires eight times over more than a second: the frames the ticket could not cover came back looking like somebody pressing the handset. The ticket is now sized to the send that minted it, so every frame of a burst is recognized as HAIR's own and a genuine press after it still reaches the triggers. Thanks avbfr, whose bisection of a repeating Pioneer amplifier command is what located this.
- The shipped ESPHome receiver configurations now end a capture after 100 ms of silence instead of 10 ms. Ten milliseconds is shorter than the gaps inside a single air conditioner message, so one press arrived split into several codes and could appear as several remotes. The README explains the value and its trade-off. Existing devices keep whatever is in their own YAML until it is updated.
- The transmit gate no longer lets a second emitter key up while the first is still radiating. A service call returns when the blaster accepted the bytes, not when it finished sending them, so the gate now waits on the send's planned air time rather than on the acknowledgement alone.

## [0.14.2] - 2026-09-05 -- Loose Ends

### Fixed

- A wrong protocol label can no longer transmit the wrong signal, anywhere. 0.14.1 stopped air conditioner state codes from being rebuilt from a false label, but only for codes born on a climate matrix. HAIR now checks every label against the whole captured signal at the moment the label is assigned: a label that does not account for every frame of its capture is kept for display and matching but never trusted to rebuild the signal on send, and the code always transmits exactly as stored. This closes the remaining doors from the original report (Sniffer assign, saved captures, wig adopt, catalog Test) and covers long multi-frame codes such as Daikin state messages. Existing stored codes are checked once on the first restart after upgrading. Closes the rest of GH #134.
- Codes copied out of HAIR now work in other tools. Stored codes end in a zero-length trailing gap on purpose, which keeps signal identity stable across captures, and HAIR added the real gap only at the moment of transmit. Every code the panel shows a person now carries that real 50 ms gap, so a copy pasted into another tool arrives complete. Stored codes and wig files are unchanged. Closes GH #144, thanks lpuser13.
- The NEC salvage reader now requires a frame to end where NEC ends. It could previously read the first 32 bits of a longer signal and call the whole thing NEC.
- Duplicating a device no longer silently drops fields: comb marks, plucked command names and porthole links all survive the copy now.
- A repair receipt's disagreement note only records what the reader actually said; empty sections are no longer written into the wig.

### Changed

- The protocol chip on a row whose label is not trusted for transmit renders as a plain label rather than a control, the same way state-row chips have since 0.14.1.

## [0.14.1] - 2026-09-04 -- Touch-Up

### Added

- The whole repair happens in one Fix window. Each Needs attention row has one Fix button opening a window that leads with the reason, then one plain sentence, with Listen in the footer beside Create. Listen keeps the full press flow: read-back, plain-words mismatches, Use It Anyway after three misses, timeout honesty. A corrected code can be pasted into the same window, so a repair no longer requires the remote in hand. Skip for now is retired; closing the window skips and records nothing.
- Trailing-debris fixes: a matrix cell with one stray burst hanging off its last frame gets a ready-made fix that trims the dangle and keeps everything the hardware emitted, with the prior bytes kept for revert. The trim refuses any code whose Pronto header carries a repeat sequence, since that would be a rewrite rather than a deletion.

### Fixed

- A clean decode now settles the repeat question. Captures from protocols whose decoders vote across repeat frames (Symphony and kin) legitimately carry differing raw frames, and the byte-level repeat check flagged them forever, including after a correct repair. The check now stands down when the decoder accepted the whole capture, in the comb, the capture-time warning, and the repair listing, with the receipt recording why. Reported by kno-te (WigShop poll 18).
- A command holding an air conditioner state never transmits a decoded re-encode. A long state code can contain a short valid frame of another protocol by coincidence, and re-encoding that false match transmitted a meaningless frame. State-carrying commands now always replay their stored bytes; decoded names remain for matching and display only, and the protocol chip on those rows is informational rather than a toggle. Reported by @bp-alex (GH #134).
- A press that a mapped wig cannot read as any of its states now climbs the did-not-match ladder instead of being accepted, with Use It Anyway as the deliberate exit. A flat wig's press is accepted as before, since it has no reading to disagree with.
- A repaired row leaves the Needs attention listing the moment its fix applies, instead of waiting for a reopen.
- Saved state rows send with the same repeat count as their matrix cell.
- Swing row names no longer repeat the dimension word, and the repair cards say plainly what HAIR built and ask for a test and an accept.

## [0.14.0] - 2026-08-31 -- Detangle

There is no 0.13.0; the version number skips from 0.12.1 to 0.14.0.

### Added

- Needs attention: a device made from a wig with comb findings shows a block above its commands, one row per flagged code with a plain reason line (fourteen reason keys, with the field map's own labels on a field mismatch). Rows cluster into three cards, each with one Fix button. Fixes ready: the correct bytes already exist in the file, as a donor cell or as a frame synthesized under a ratified field rule and read back before it is offered; accept one or Accept All. Listen: a press from the real remote is needed; the heard frame is read back against the row, a mismatch is reported in plain words up to three times, and Use It Anyway keeps the press and records the answer. Decide: two buttons share a name or two states share a code; rename, delete, or Keep Both.
- Repairs write back to the Closet. A fix on an adopted device mints a repaired copy of the wig beside the original and never edits the original; later fixes supersede the repaired copy. Each repaired cell carries a repair record (source, prior bytes for a one-step undo, sends fired, and an accepted or air-tested tier), and answers recorded through Use It Anyway and Keep Both ride inside the comb receipt as attestations keyed to the bytes and the field-map version, so they expire on their own when either changes. A Repaired chip marks the command.
- Perfect Fit waits for a clean device: the fitting refuses to open while any finding is open, and the dialog says how many codes need attention.
- Second-pass frame identification for protocols whose repeats are identical by rule (Mitsubishi 144 and Midea Coolix), so a two-frame press reads as one code instead of an unreadable frame.
- Matrix names show in your install's temperature unit everywhere, including what a listen heard and the row it names.

### Changed

- Flagged matrix cells stay in the matrix and are fixed there. Adopting a wig no longer pulls them out as separate comb-flagged command rows.
- Dropping a wig you already have offers the newer copy (or import anyway, or cancel) instead of filing a duplicate.
- Comb stamps rederive the moment a repair lands or a device comes clean, so a Repaired chip stays put across renders and the closet glyph agrees with the device.
- An attested row reads clean on the surface; the record is kept in the receipt. A mark is an unanswered doubt.
- Newly minted commands land at the top of the list on the three mint paths and are appended everywhere else.
- Tests run on Python 3.13 and 3.14, matching the Home Assistant 2026.4 floor; the 3.12 leg was skipping the decoder tests that need infrared-protocols.

### Fixed

- The receive counter no longer runs ahead of itself: the panel subscribed twice on connect, so one press counted as two. Reported by @philippegu56 (GH #125).
- A flat recapture accepts a decoded press when the reader has no verdict to compare against, instead of refusing every press.
- Listen closes cleanly on timeout and on teardown, and says so instead of hanging.
- Duplicate-label pairs on flat wigs are clustered on payload digest, so the same code under two names is one Decide card.

## [0.12.1] - 2026-08-26 -- Undercut

### Fixed

- Raw PRONTO signals were re-minted as new Sniffer rows on every reload, restart, or update, and triggers bound to the old rows went quiet. Identity hashing now ends at the last real pulse, so a stored code, its capture, and a padded render share one identity. Stored raw identities recompute once at first load; duplicate rows collapse with hit counts combined; triggers re-key on the same load. Reported by @philippegu56 (GH #125).
- The Sniffer catalog load-time migration now persists to disk instead of silently re-running on every boot, and a row that can never be repaired no longer keeps the store marked dirty.
- Pronto rows with no protocol stamp no longer collapse onto one shared fingerprint at load; a malformed stored code costs one row rather than the whole catalog; manual codebook imports mint the same canonical identity as every other path.
- The climate cell index is versioned to hair-cell-index/3 and rebuilds once, so stored indexes cannot answer with pre-migration identities.

## [0.12.0] - 2026-08-24 -- Read the Label

### Added
- Field readers: a read-only tier that decodes AC state frames against twelve vendored field maps (data files with confidence markings). Two new comb checks: field-mismatch (a cell claims one thing, its bytes send another) and frame-integrity (each family checksum and complement rule, which also runs on flat wigs). Findings join the comb gate on the Perfect Fit checklist. Identification is a whole-wig vote, frame splitting is map-driven, and an unreadable frame is never guessed at. The Combing Report gains protocol and field coverage, and a wig no map covers draws a hollow comb so an unchecked wig never looks like a clean one.
- State restore completeness: covers remember whether the screen is closed, fans restore speed and oscillation, media players restore volume and mute, climate restores its cell readout and restores a preset only when the restored settings still match it, and remote entities stay deliberately always on. Restoration never transmits. Thanks @mode0192 for the report and the audit push (#115).

## [0.11.1] - 2026-08-23 -- More Protocols

### Added
- RCA decoder (TCL Google TV remotes and classic RCA handsets): 24-bit frames carrying a built-in complement checksum, repeated whole while a button is held. Captures collapse to one identity at any repeat count, triggers fire on every press, and existing duplicate rows merge on the next restart. Transmit keeps the captured carrier (a 38.7 kHz RCA variant is documented).
- RC-6 decoder (Philips gear, Windows Media Center remotes, Sky and VU+ set top boxes): modes 0 and 6A, with the press-to-press toggle decoded out of signal identity so alternating codes land on one row and sends flip the toggle like the original remote. Requested with captures by @MaxRower (#33).

### Fixed
- Trigger rows with several emitter chips, or one very long receiver name, no longer escape the card; chips wrap inside the row at any width.

## [0.11.0] - 2026-08-23 -- Frizz Control

### Added
- Frame self-consistency comb check: a code is compared against its own repeat frames, clustered by length class; disagreement is flagged with the vote shown (frames, readings, disagreeing positions). Findings feed the existing comb gate on matrix cells. Where a repeat boundary cannot be trusted the check declines with a coverage reason instead of guessing.
- Capture-time notice: the same check runs on a fresh capture in the Sniffer assign dialog and the command editor, warning while the remote is still in hand. It never blocks a save or an assign.
- Comb receipt version 2 with a coverage block: which checks ran, which declined and why. Version 1 receipts still parse; combing again upgrades in place. The Closet renders a partly checked wig distinctly from a clean one.
- The Dreo and Komeco WigShop files (CC0) join the test suite as permanent regression fixtures.

### Fixed
- Mobile layout pass: the tab bar wraps instead of overflowing so all six tabs are reachable at phone widths, with the brand mark hidden below 400px; remote headers keep emitter chips and actions inside the card; command row action buttons wrap instead of leaving the card; signal lists drop a grid override that left a wide dead band and gain a width floor that stops rows collapsing at narrow widths.

## [0.10.3] - 2026-08-21 -- Broad Sweep

### Added
- Learned-code store pluck: the Plucker reads the IR codes other integrations have stored inside Home Assistant. Broadlink (broadlink_remote_* stores) and Tuya Local (tuya_local_remote_* stores) ship as the first two providers. One card per discovered store in the Add Blaster dialog; one click imports every subdevice as a named plucked remote. Decoded codes re-encode canonically on transmit. Toggle commands import as named pairs. RF codes are counted and set aside with a receipt; failed learns receipt instead of importing; re-plucking a store is idempotent. Store files are opened read-only, always.
- Pluckable registry schema v2: a mechanism field (replay or storage); existing replay YAML is unchanged.

### Fixed
- The Plucker tab now shows when storage-pluck sources exist even with no replay vendor installed.
- Plucked command names now seed the signal alias, so store imports arrive named instead of as bare diamonds.
- The Add Blaster dialog renders its title again on current Home Assistant (headerTitle slot); other dialogs follow in a later pass.
- Plucker signal rows show the protocol pill and TX knob indicators (send times, ditto) like the Sniffer and Clipper.

## [0.10.2] - 2026-08-20 -- Fresh Scent

### Added

- **HAIR reads Tuya codes.** Files for a UFO-R11 or another Tuya IR
  blaster store their codes in Tuya's own compressed form, which HAIR
  could not open, so importing one gave you nothing usable. HAIR now
  reads that form and turns it into an ordinary code like any other,
  which means it can go out of any emitter you have, not just the
  blaster it came from. Sending through a UFO-R11 itself needs nothing
  from HAIR: Home Assistant 2026.8 added infrared support to MQTT, so a
  Zigbee2MQTT blaster shows up as an emitter HAIR already finds.

### Fixed

- **Importing a file HAIR cannot read no longer breaks the panel.** A
  SmartIR file whose codes are in a format HAIR does not understand
  could produce commands with nothing in them, and one of those was
  enough to make the Sniffer, the wig list and every device page answer
  with an error until you restarted, at which point the commands you
  were meant to repair had not been saved at all. A code with nothing in
  it is now simply treated as having no identity, one unreadable command
  is skipped with a note in the log instead of taking the page down with
  it, and cells that cannot be converted are reported as skipped at
  import time rather than turned into codes that transmit nothing.
  Closes #108.
- **The Sniffer files a new signal by what it actually is.** New captures
  used to be grouped by the shape of their radio burst, which two
  different handsets can share, so a new remote's buttons could end up
  spread around or land on another remote's card. A signal HAIR can read
  is now filed by what it says it is, so a new remote's buttons group
  together and stay off everyone else's card. Cards you already have are
  left exactly as they are: nothing is renamed, moved or regrouped, and a
  button you have pressed before goes on landing where it always has,
  keeping its name and its count. If you do want a signal refiled under
  the new rules, delete it and press the button again.

## [0.10.1] - 2026-08-19 -- Split Ends

### Fixed

- **The first press after a restart.** An air-conditioner Remote
  reads its lattice of states the first time it hears something, and
  that read used to happen while the press was arriving, so the press
  itself could be missed. Codes that send a single frame, which is
  most codes from a file, were the ones that lost it. HAIR now loads
  every lattice before it starts listening.
- **Deleting a Device left the Remotes pinned to it looking pinned.**
  The Remote kept the deleted Device on its list, so its card, its
  settings and the Mirror all said it was driving something, while a
  press went nowhere. Deleting a Device now unpins it everywhere, and
  a Remote carrying a pin to a Device that is already gone is tidied
  up on the next restart.
- **Changing a Device's type now gives you the new entity straight
  away.** Setting a Device adopted as Other to Fan, or to an air
  conditioner, saved the change but grew no Home Assistant entity
  until a restart. The old entity is now retired and the new one
  created as soon as you save, on the same device page. Closes GH
  #106.
- **The Remotes add tile reads the same at every count.** On an
  install with no named Remote yet, the dashed tile at the end of the
  Remotes section showed a different, larger, untranslated version of
  itself, and switched to the normal one as soon as a Remote existed.
  It is now the one tile, in your language, always.
- **HAIR now tells you when its catalog stops saving.** If Home
  Assistant refuses to write one of HAIR's files, HAIR raises a
  notification naming what stopped saving and warns in the log, once,
  and clears the notification itself when saving works again. Before
  this, saves could fail silently and captures were quietly not kept.
  One cause of that is closed too: a decoded value too large to store
  can no longer block the file, and the signal is simply kept
  undecoded, with the raw timings that are authoritative anyway.
- **Newer fields survive an older build's save.** Going back to an
  earlier HAIR and returning no longer strips settings the older build
  did not know about.

### Changed

- **The thermostat card follows every HAIR send.** Sending a state
  from the STATE MATRIX card, a saved state, a preset, a command row,
  a button entity, or a press on a pinned handset now moves the
  thermostat card in Home Assistant to what was sent, in the same
  breath as the send. Before, only the card's own controls moved it,
  so the air conditioner and the card could disagree. It follows what
  HAIR sends, not what it hears, and only when the send actually
  reached a blaster. Where a Device has power monitoring, the power
  sensor still has the last word on whether the unit is on or off.
  Closes GH #105.

## [0.10.0] - 2026-08-18 -- Remotes Have Been Buffed

### Added

- **Devices and Remotes.** The Devices tab now splits in two.
  DEVICES are the things HAIR sends codes to, a television or an air
  conditioner. REMOTES are the handsets HAIR recognizes: press a
  button on one and it fires a trigger you can automate on. HAIR
  Triggers, the catch-all that has always been there, is simply the
  first Remote in that section, and every Remote you make is its own
  device in Home Assistant, so its buttons appear by name in the
  automation editor's Device trigger list. The "+ Add" buttons are
  gone: the last tile in each section is a dashed tile you click to
  add, or drop a code file onto (a wig, a SmartIR file, a Flipper
  .ir, a LIRC conf, a Girr export) so the add dialog opens already
  filled in. One dialog serves both, with a source picker (the
  Closet, the Sniffer, the Clipper, the Plucker, an existing Device
  or Remote, or Manual) and the hardware in the same place: emitters
  for a Device, receivers for a Remote. Wherever HAIR shows a set of
  codes the button now reads USE and asks which of the two to make,
  with a count dot saying how many you have already made from that
  set. A Device's settings can build the matching Remote, a Remote's
  settings the matching Device. Making a trigger now asks which
  Remote owns it, HAIR Triggers by default; only HAIR Triggers
  offers a receiver picker, since a named Remote's triggers follow
  that Remote's own receivers. Requested by @Spamfast (GH #69), whose
  EyeTV-remote-as-keypad thread on the HA forum started this whole
  release, and by StePhan McKillen on the same thread.
- **Pin a Remote to a Device.** Pressing the handset then sends the
  matching command out that Device's emitters, with HAIR working out
  which button matches which command. Open the PIN row on a Remote's
  header or the PINNED row on a Device's and tick the other side.
  One Remote can drive several Devices and one Device can be driven
  by several Remotes. HAIR never re-fires its own transmissions, so
  a pinned handset sitting next to the receiver does not loop; if a
  pairing ever does run away, HAIR cuts that one pairing for a
  minute and writes a warning naming the Remote, the Device and the
  command, while the handset keeps firing its triggers throughout.
  The Mirror marks pinned sends with their own chip. Requested by
  @bwarden (GH #90), who wanted a DVR remote heard in one room to
  drive the DVR in another.
- **Air-conditioner handsets can be Remotes.** An AC Remote carries
  the same STATE MATRIX card an AC Device has, but for listening:
  press the handset and the mode, fan, swing and temperature it sent
  light up together and stay marked, with a LAST HEARD row naming
  the last state, when it arrived, and which receiver heard it.
  Browse to a state and click + Trigger to fire on exactly that
  state; the trigger carries a STATE chip. For every state at once,
  the Remote's Home Assistant device offers a "State heard" trigger
  that fires on any state and hands mode, fan, swing and temperature
  to your templates. Pin an AC Remote to an AC Device and every
  state the handset sends is re-sent by the Device, so Home
  Assistant and the wall remote never disagree. There is no SEND on
  a Remote's card by design; the handset is the test.
- **Thermostat presets by star.** Every command row on an
  air-conditioner Device has a star. Click it and that command
  becomes a preset on the thermostat card in Home Assistant, named
  what the command is named; click again to remove it. It works for
  learned commands and for states saved out of the STATE MATRIX card
  with + Command. Presets are local to the device and do not travel
  with a wig. Requested by @mode0192 (GH #96) as native AC favourites;
  the listening side of an AC Remote covers the state-tracking half of
  that request.
- **Ten languages.** Every new word in this release is translated in
  all ten panel languages, including the "State heard" trigger name
  as it reads in the automation editor.

### Changed

- **Codes that came from a file now recognize the real handset.**
  Remotes and triggers made from a wig, from the Clipper or from the
  Plucker now match the real handset over the air, and a Device made
  from a wig recognizes its own handset's presses for pinning.
  Before this release only codes HAIR had learned through a receiver
  matched reliably. HAIR compares the shape of the signal for
  file-sourced codes, which is tolerant of the small timing
  differences every receiver adds; codes learned through a receiver
  are unchanged. Air-conditioner handsets send the longest codes,
  and this is where the difference shows most.
- **Mirror filter, settings, headers and finish.** The Mirror's
  filter row is now four pills, Search, All, Not heard, and an
  Emitter dropdown listing every emitter with its count, and it
  neither grows nor wraps however many emitters you have. Device and
  Remote settings share one layout: sections with dividers, and a
  footer reading Delete on the left, Duplicate and Save on the
  right. Device and Remote headers line their rows up, with a
  Device's type under its name and the close and settings controls
  in the same corners on both. The dashed add tile sits back until
  you hover or drag onto it and names the file types it takes,
  Create is green in every create dialog, and a long emitter name
  shortens with the full name on hover.

### Fixed

- **A tap counts once, a hold steps.** A single tap on a handset
  now counts once and holding a button steps about three times a
  second, through its trigger and through any Device it is pinned
  to, where handsets that repeat their whole code while held
  (Samsung televisions among them) could previously count one tap
  two or three times.

## [0.9.10] - 2026-08-10 -- Quick Wash

### Fixed

- **Broadlink RM4 Pro commands work again.** The 0.9.8 change that
  trimmed the leftover capture pause for Zigbee blasters left
  outgoing codes with no trailing pause at all, and RM4 Pro
  firmware garbles codes that end that way. Sends now finish with
  a short bounded pause that satisfies both the RM4 Pro and the
  Zigbee 16-bit limit. Files imported under 0.9.8 or 0.9.9 heal
  automatically; nothing needs re-importing. Reported by
  @Lilian877 (GH #98).

## [0.9.9] - 2026-08-10 -- Straight Iron

### Fixed

- **Linked room sensors now update the climate card the moment the
  sensor changes.** The 0.9.8 sensor mirror read the linked
  temperature and humidity sensors correctly but never announced a
  new reading to Home Assistant, so the climate card kept showing
  the last value it had been told about until the next command or
  power correction happened to refresh it; the HAIR settings
  dialog, which reads the sensor directly, looked right the whole
  time. The card now updates the instant the sensor does, including
  right after a restart. Reported by @mode0192 (GH #91) the same
  day the feature shipped.

## [0.9.8] - 2026-08-09 -- Wig Primping & Device Settings

### Changed

- **A wig is a perfect fit or it is nothing -- the fitted tier
  retires.** The Validate for Perfect Fit checklist now starts every
  row grey and unchecked instead of pre-checked: the click is the
  attestation, so the default claim is nothing until you make it.
  Signing only arms once every row carries a claim; there is no
  longer a partial "fitted" save on a flat wig. Exclusion reasons
  ("not on my device", "could not make it work") are now offered
  only on a matrix's dimension checklist, where a lattice genuinely
  cannot be edited cell by cell the way commands can -- a flat wig's
  rows are either checked or left for another day.
- **Download names, closet ticks, and supersede warnings all speak
  the same two words now.** The `-fitted` download suffix, the
  amber "scoped" closet tick, and the matching supersede-warning
  tier are all retired along with the fitted tier itself. A wig's
  download is `-perfect-fit` or plain; its closet row shows the
  perfect check or nothing. Older files that already carry a
  partial attestation still parse, still count in the ledger, and
  still show there as "Incomplete" -- this only changes what the
  authoring UI can produce going forward.
- **Command rows keep a constant height now.** The code fingerprint
  (the S/L diamond pattern on a captured Pronto command) moved to
  its own line under the row instead of stacking under the name, so
  a long AC/matrix code no longer stretches the row taller than its
  neighbors. The drag handle moved up to sit beside the name that
  goes with it, rather than floating at the center of however tall
  the row happened to be.
- **Sends no longer carry the leftover pause from a Broadlink
  capture.** A code learned on a Broadlink RM ends with about 100ms
  of silence baked in by the device's own capture timeout, not part
  of the signal. HAIR used to send that pause along with the code;
  some 16-bit emitters (Tuya and ZoSung blasters reached through
  Zigbee2MQTT, for example) rejected the whole code outright once
  the pause pushed a value over their format's limit. Sends now stop
  at the last real mark instead. A newly imported SmartIR file also
  stores its codes without that pause, so the same source file
  imported before and after this version yields two distinct wigs --
  deliberate, and supersession is there to resolve it if the two
  ever meet in the same shop. Reported by @yacinbm (GH #93).
- **State-matrix devices get a Power row, and their type stops being
  editable.** The STATE MATRIX card now shows an Off chip above Mode
  (and an On chip too, for the rare unit that needs an explicit wake
  code) -- pick one to send or save a power press the same way a cell
  already could; picking a power chip and picking a cell are mutually
  exclusive, and the Set line always names whichever one Send would
  actually send. A matrix device's Type field is now a fixed label
  instead of a dropdown: the lattice only exists because the device
  is an air conditioner, and changing the type out from under it used
  to tear the climate entity down mid-flight and orphan the cells, so
  the control that could do that is gone.

### Added

- **The comb gate.** A comb-flagged cell now has to be attested
  before a matrix fitting can sign: on a matrix, flagged cells join
  the checklist as their own coordinate-named rows, check only, no
  exclusion picker. Testing a flagged code and finding it works is
  enough to check it and move on; a code that really is broken gets
  fixed on the device and the repair rides the usual porthole path.
  Flat wigs mark a comb-flagged row so the fitter can see which ones
  earned the suspicion, though every row there needs a check either
  way.
- **A settings button on the device detail page, and a power sensor
  behind it.** Devices that can plausibly draw current (AC, media
  player, fan, light, switch) now show a small settings icon beside
  the emitter picker. It opens a dialog where you can point a power
  sensor at the device and set two thresholds in watts: the device
  is treated as off at or below the lower one and on at or above the
  higher one, with a live reading shown once a sensor is picked.
  Readings from a configured sensor override the device's assumed
  on/off state, including across a Home Assistant restart -- so a
  device switched off with its own remote no longer sits there
  claiming to be on until the next command is sent.
- **Assumed state now survives a restart.** Switches, lights, fans,
  media players, and climate devices restore their last-known state
  when Home Assistant restarts, instead of resetting to a blank
  default. A configured power sensor still gets the final say once
  it reports in.
- **Climate devices can show a room's actual temperature and
  humidity.** The same settings dialog gains a second section on
  matrix-based climate devices: point it at a temperature sensor, a
  humidity sensor, or both, and the thermostat card shows a live
  reading under each once picked. Display only -- nothing here
  changes what HAIR sends or assumes, and a sensor reporting in a
  different unit than the installation converts automatically.

### Fixed

- **A state-matrix climate device's saved temperature could drift to
  nonsense across repeated restarts.** Home Assistant reports a
  climate entity's temperature in the installation's display unit;
  restore was storing that number straight into the entity's native
  setpoint without converting back, so a matrix device whose file
  unit differs from the installation's display unit compounded one
  unconverted conversion every restart (23C became 73.4, then 164,
  then 327, and on). The entity's target temperature now persists in
  its own native unit across restarts, converts only on the one-time
  fallback for an entity that has never done so yet, and clamps to
  the device's own range regardless of source, so any setpoint
  already corrupted by this self-heals to a sane value the next time
  Home Assistant restarts. Preset-mode climate devices were never
  affected. Flagged by a live bench review after this release's other
  changes had already been verified; caught before release.

## [0.9.7] - 2026-08-07 -- Second Fitting

### Added

- **Save to Closet now asks what you mean, up front.** Clicking SAVE
  TO CLOSET opens a small decision window with three routes and a
  one-line summary of how your device differs from its wig. **Save
  as New** mints a fresh wig and leaves the existing one alone --
  with a name prefill that steps around collisions. **Update Closet
  Wig** brings your existing file up to match the device: a simple
  edit when nothing changed, a full replacement when it did, with
  the stakes named before you commit -- which signals are added or
  removed, and whose fittings would retire. **Validate for Perfect
  Fit** is the ceremony: every signal vouched with TEST in reach, a
  "Changes with new fitting" section showing exactly what this
  fitting adds and removes, and your signed claim bound to the file
  it describes. A device that never came from a wig simply offers
  Save and Perfect Fit; there is nothing to update.

- **A wig remembers where it came from.** A replacement carries its
  full ancestry, so a closet that still holds any ancestor
  recognizes the successor on arrival and offers to replace rather
  than file a twin: the old file steps aside, devices repoint to
  the successor, and the new commands can be sent to those devices
  in the same step. Importing an ORIGINAL after its successor is
  already on the shelf warns the other way around. Keep Both and
  Cancel are always one click away, and nothing is ever deleted
  without saying so first.

- **One person, one current word.** Fitting a wig you already
  proved -- same install, unchanged content -- now replaces your
  earlier signing rather than stacking a duplicate, and the fitting
  window says so before you sign: "You've already proven this wig."
  Your green check, and who counts as "you", now key on the
  install's signing key rather than the typed name.

- **Download names come from the wig itself.** Composed from brand,
  kind, and model, with the fitting tier as a hyphenated suffix
  (`-fitted`, `-perfect-fit`) drawn from the wig's own claims -- so
  the filename can never disagree with what the file proves, and
  the shop accepts it as named.

- **Air conditioners are full citizens of all of this.** Matrix
  wigs walk every save route, and a TEST press on a climate cell
  now reports sent/heard like any other signal when the receiver
  hears the echo.

### Changed

- **The panel got a smaller hat.** The banner image is replaced by
  a compact brand block aligned with the content, returning that
  screen space to your devices.
- A general polish pass across the save dialogs and receipts:
  replace receipts are a single plain notification, warnings say
  their piece before the save instead of after, helpers and combing
  reports sit where and how you expect them, and copy is tighter
  across all ten languages.

### Fixed

- Saving a matrix wig through the new routes could fail with an
  unknown error while still writing the file.
- The confirmation after a save could be torn down before it ever
  painted, on all three routes.
- The Update route could stay hidden until a hard page refresh
  after saving a new wig.
- Deleting a wig left devices holding a pointer to the deleted
  file.
- The closet's "used by" chip could light up on both an ancestor
  and its successor for the same device; the device's own record
  now decides.

## [0.9.6] - 2026-08-04 -- Hotfix: unknown is not down

### Fixed

- **A fresh install could not send its first command, ever.** An infrared emitter's state is the timestamp of its last send, which means it reads "unknown" until the first command goes out. HAIR's emitter pre-skip treated "unknown" like "unavailable" and skipped it, so on a clean setup every emitter was skipped and every send failed with "All emitters unavailable" -- the first command could never happen because no command had happened yet. Existing setups hit the same wall after a restart. Only genuinely unavailable emitters are skipped now; a never-used emitter gets its chance, and an emitter that is actually dead is still caught by the per-send guard that was always the real protection. Reported by @Lilian877 and @Warpshock (GH #83), whose cross-hardware reports made the diagnosis quick.
- **The emitter picker painted never-used blasters amber.** The same wrong assumption in the panel: a brand-new emitter showed as Unavailable before it had ever been asked to send anything. It now shows as On, which is the truth -- unproven is not broken.

## [0.9.5] - 2026-08-03 -- The Fitting Room

### Added

- **Proving a wig is now something you do on the device, not in a dialog.** The old fitting room was a separate session with its own row of controls, its own send button and its own idea of what "worked" meant, and it sat between you and the device rather than on it. It is gone. You adopt a wig, press the buttons on the real device the way you would use it, and sign once at SAVE TO CLOSET. The attestation is a checklist of the rows you are claiming, next to the tick that arms it.
- **An attestation is now a set of claims about rows, not a claim about a file.** Every row carries a digest of its transmit recipe -- the bytes, the repeat frames, and whether the encoder is bypassed -- and a claim binds to that. Edit one code and every other claim on the file survives, where before a single change invalidated the whole attestation. Renaming a row survives too, because names were never in the digest.
- **A row you do not have is no longer a row you failed.** A claim can say a code worked, or that it is not on your device, or that you could not make it work. The last two are exclusions rather than failures, so a person with the two-button version of a remote can honestly attest the buttons they have.
- **The fittings count on the save dialog is a door.** It said how many people had proved the wig and left them unreachable. Clicking it opens the ledger: who attested what, when, whether they signed, and per-row verdicts including the rows they deliberately excluded. A claim about a row whose bytes were edited afterwards is shown as orphaned rather than quietly dropped, because somebody really did prove that recipe.
- **The comb report leads with what a finding does to you.** Three buckets, worst present first: will do the wrong thing, will be ignored, cosmetic. Only one class of finding makes a device answer a press and land in the wrong state, and it now says so instead of sitting in a card that looks like all the others. An empty bucket does not render, because a card reading "0 will do the wrong thing" is reassurance wearing the costume of a warning. The count carries a denominator, since 48 findings is catastrophic on a seven-button remote and unremarkable on a 750-cell lattice.
- **Combing a class opens into facts rather than repetitions.** Twenty-two frame-shape findings on one air conditioner turned out to be three facts: eleven codes sending one burst pair too many, ten sending two, one sending three. Findings that say the same thing are now grouped under that sentence once, with their coordinates listed beneath it.
- **The comb report says where the flagged codes actually are.** Under the footer there is now a line telling you either to adopt the wig, and that every flagged code becomes a row on the device wearing a comb glyph, or that they are already rows on a named device, with a button that takes you there. That a comb suspect surfaces as an ordinary command row is the thing nobody would guess.
- **Some codes have to be sent exactly as captured, and a wig can say so.** When HAIR recognises a signal it rebuilds it cleanly from the decoded value instead of replaying your recording, which strips receiver noise and is almost always the right thing. It is the wrong thing when a remote's repeats are baked into the capture: a fan that wants six frames gets one and does nothing. The per-command raw switch already existed, but it lived on the device and nowhere else, so the knowledge died the moment you shared the codes. Signals now carry the choice themselves, from the Sniffer or Clipper where you first meet the problem all the way into the wig, and it sits inside each row's transmit recipe, so a claim binds it. A wig you repaired arrives working for the next person.
- **A wig carries the whole recipe for sending its codes, not just the codes.** Some receivers refuse a lone frame: they want the repeat pattern a real remote sends when you hold a button down, and a code rebuilt as one clean frame does nothing. That repeat count now travels in the wig and sits inside each row's digest, so a code proven with its repeats is proven with its repeats on every install.
- **Send counts stopped being part of a wig's identity, on purpose.** How many times to press is about your room, not about the device: distance, blaster power, the angle through a cabinet door. Five people proving the same codes at three, four and five sends are proving the same rows, so their claims accumulate on one file instead of forking it five ways. The count still travels as the author's suggested floor.
- **The protocol chip is everywhere the codes are.** The pill that shows what a signal decoded as, and lets you switch it to raw, sits on Sniffer rows, Clipper rows and device commands alike. It reads BYPASS when a code is pinned to raw, and it is not there at all when nothing decoded.
- **Set a signal to send twice and you can see that you did.** The send-count and repeat markers that device commands have always shown appear on Sniffer and Clipper signals too, following the same rules everywhere, including staying hidden on a code pinned to raw, where repeat frames never reach the air and showing a count for them would be a lie.
- **Combing runs itself the moment a wig arrives.** Drop a file into the closet, or adopt one into a live device, and the report opens on its own. Those codes have never been checked against each other on your install, and finding out that 48 of them disagree is worth knowing before you start pressing buttons rather than after.

### Changed

- **Emitters are cards you turn on and off.** The dropdown that spent a chip announcing what it had just added is gone. Every emitter you have is shown, and being assigned is simply the chip being on. They were never a choice between blasters -- HAIR broadcasts to all of them and succeeds if one lands -- and the old shape said otherwise.
- **An unreachable blaster now says so.** Home Assistant already knew which emitters were unavailable and HAIR already skipped them when sending, and the panel had never mentioned it: a device could list a blaster that had been unplugged for a week with nothing on screen to say why nothing happened. An assigned emitter that is not answering is amber now.
- **Row-level DELETE is a trash can.** Nine of them, in the Sniffer, Clipper, Plucker, Mirror, closet and device rows, where a word cost more room than it earned among four other controls. Everything that deletes is now the same ember colour whether it wears a word or a can. The seven page-level and dialog deletes keep their words, and so do the three CLEAR ALLs, which mean something different.
- **The device page's type and emitters stopped looking like a form from 2004.** An 80px column was reserved for two words, leaving the controls floating in whatever was left. Each label sits above its own control now.
- **The install instructions moved above the fold in all ten READMEs,** and HAIR is in the HACS default store as of 2026-08-01, so they no longer tell you to add a custom repository.
- **Wigs written by this release need this release.** The file's format stamp moved to `hair-wig/3` and older HAIRs refuse it with a message asking you to update. That refusal is the feature: this release changed how a row's identity is computed, and an older install would compute the old answer and tell you a perfectly good file looked tampered with.
- **ADOPT DEVICE is now just ADOPT.** The noun was doing no work next to a device card, so the Sniffer, Clipper, Plucker and Closet buttons all shortened together.
- **Repeat frames are an NEC feature, and HAIR says so.** The ditto count used to be offered on any signal HAIR could decode. Only NEC appends the short repeat frame the setting describes; on other protocols the same number either duplicates the whole signal, which send times already do, or does nothing. The setting now appears only where it means something, and existing values are still shown wherever they were set.
- **The closet takes one file at a time.** It used to accept a whole handful, hang every one of them, and then tell you about the last, with the others arriving unreceipted. Dropping more than one now politely declines the lot, so nothing lands that you did not see land.
- **The protocol chip moved off the command name and into a column,** so it stops sliding left and right down the page as command names change length and lines up with the edit glyph the way the Sniffer and Clipper chips already did.

### Fixed

- **A matrix wig could never show which device it was adopted into.** The match between a wig and its devices walked the wig's flat signals, and an air conditioner wig has none -- its codes are lattice cells, and cells are not commands, so there was nothing on either side to compare. Every matrix wig read as adopted by nobody, forever: the closet's linked chip stayed dark and the adopt popover never appeared, no matter how many times you had adopted it. Devices have recorded which wig they came from since 0.9.5, and the match now uses it.
- **Exporting a matrix device dropped the lattice.** A device export of an air conditioner wrote the flat extras and left the state matrix behind, so the file described a remote with a power button and nothing else. **Anything you exported from an air conditioner before this build should be exported again.**
- **The ledger opened behind the dialog that opened it.** Home Assistant 2026.7 moved its dialogs into the browser's top layer, which sits above every z-index there is, so the ledger was both invisible and unclickable. Closing it also used to close the save dialog with it, losing the form you were filling in.
- **The Plucker's CLEAR ALL was never translated.** It shipped a hardcoded English string where both its siblings did the right thing, so it read "Clear All" in nine languages.
- **The device page's DELETE DEVICE wore a dialog heading's label,** which meant neither surface could ever be worded for where it sits.
- **The trigger trash in the device list was not a button,** just an icon with a click handler, so it had been unreachable by keyboard for as long as it had shipped.
- **A comb report on a large lattice ran off the bottom of the screen** with nowhere to scroll, losing both ends of itself on a laptop.
- **Closet rows line up.** Library rows carry no DELETE and no comb glyph, and because a row's buttons anchor to its right edge, every absence dragged the rest sideways. Missing controls now hold their places, empty.
- **Code-checker findings sit next to their explanation.** The finding's name and its diagnosis were separated by a gutter sized for the longest name any remote could produce; the column is now as wide as the names actually present.
- **A raw pin on an air-conditioner state is refused, not swallowed.** A state matrix has nowhere to record a per-cell raw pin, so the request used to be accepted and silently discarded. The API now refuses it and the panel no longer offers it.

## [0.9.1] - 2026-07-31 -- Smart Perm

### Added

- **Fix a bad code from inside the fitting.** Every fitting row grows a fourth button, REPLACE, alongside Send / Worked / Did not. Open it and a strip appears under the row with a box for a Pronto code and a LISTEN button: press LISTEN, point the real remote at one of your receivers, press the button, and the capture lands in the box for you to look at before anything is saved. On a matrix wig the strip tells you which state to set the remote to first, which is what makes a captured cell the strongest repair there is -- the remote's own display is the state, so what it sends is the cell, whole and correct. A capture that did not decode cleanly is flagged and still allowed; the button reads "Replace anyway" and the send-and-judge loop is right there to settle it.
- **Your other verdicts survive the repair.** Replacing a code changes the wig, so its identity changes with it and fittings that attested the old codes are marked outdated. That is the tamper evidence doing its job, and it used to mean starting over. Now the session you are in follows the change, and the next session you start seeds itself from your last fitting for every row whose code is byte-for-byte what it was. Only the rows that actually changed come back untested. One bad button on a 288-signal remote is fit-one-and-re-sign, not fit-288-again.
- **Changed codes get proved.** On a matrix wig, a replaced cell that the dimension checklist does not already sample is listed in a new **Changed codes** section at the bottom of the session, with the same four buttons as any other row. The checklist samples dimensions; this is where the cells you touched by hand get their own confirmation.
- **And you can take a replacement back.** Every replaced row keeps the code the wig came with. Hover its chip and it offers to put that code back; click twice, and it does. It reaches past however many times the row has been replaced, so it always returns the file's own original rather than the last repair attempt, and it stays available after you have signed a fitting -- a capture you proved and later found wrong is still fixable. Putting a code back rolls the identity to what it was, which correctly marks any fitting that attested the replaced code as outdated.
- **Discard means none of this happened.** Discarding a session now puts back the codes it replaced, not just the verdicts about them. Signing is what makes a repair permanent to the session; a row somebody else has replaced since is left alone.
- **The ledger points at what failed.** A failed count on a ledger row is now a link: it opens the session at the first row that fitting failed, with Replace one click away.

- **Combing: find out what is wrong with a file you just imported.** Five of six real SmartIR climate files carry defective codes, and they survive conversion perfectly because conversion is a transcode and transcodes are supposed to be faithful. They are invisible to a human reading the file and invisible to a fitting, which attests dimensions rather than individual cells. HAIR now **combs** every wig as it is imported and tells you what it found: frames that are short or malformed (the device silently ignores the press), a cell that sends its neighbour's code (the device responds and looks like it worked while setting the wrong state), holes in a temperature run, states nothing advertises, and duplicate coordinates. None of it needs a protocol decoder, so it works on vendors nobody has written one for.
- **A comb in the closet row.** Every wig row grows a comb beside the download glyph, in the same quiet grey as the others. It picks up a yellow glow when combing found something and a red one when a cell is sending its neighbour's code, which is the class worth interrupting you for. Clicking it combs the wig and opens the report. A wig nobody has combed looks the same as a clean one deliberately, because absent is not the same as clean, and the tooltip says which.
- **Bigger files can be dropped.** The drop zone accepted 1 MB of text where the format itself allows 16, so the largest climate files -- exactly the ones most likely to carry defects -- could not be imported by dropping them. That is now 4 MB. Anything larger still goes in through the `hair/wigs` folder.

### Changed

- Replacing a code with the code already on that row is refused rather than silently recorded, so a provenance marker in a wig file always means the codes genuinely changed.
- SmartIR sequences that repeat one code are still folded into a send count, but the fold is now named in the import receipt instead of happening quietly. It is the one place import transforms rather than transcodes.

## [0.9.0] - 2026-07-30 -- Fine-tuned Fittings

### Added

- **A device that needs three presses can now say so.** Some devices miss a single IR send and respond every time at three -- a fact about distance, blaster power, and angle, not about the codes. The fitting session grows a **send times** control: raise it when the device misses, and every send in the session transmits that many times. What you used is recorded on the fitting as `send_times_used`, inside the signed entry, so the evidence travels with the wig. The record only ever rises during a session (a signal proven at three stays claimed at three, even if you drop back down for the next one), and it survives a Home Assistant restart mid-fitting.
- **The next person's adopt picks it up.** ADOPT DEVICE now seeds new commands -- and every cell of a matrix wig -- from the highest send times any fitter needed, so a wig fitted at three answers the first press on a fresh install with nothing to tune. The wig's own per-signal `send_count` still wins where it is higher, and the value is clamped to 1..10 everywhere it is read.
- **The ledger shows the evidence.** Fittings that carry the field display "at N sends" alongside their coverage. Fittings recorded before this release show nothing there, deliberately: absent means unknown, not 1, so old fittings never silently claim a measurement they did not make.

### Fixed

- **The startup freeze at flood scale.** `SignalStore.async_load()` ran its duplicate-healing pass directly on Home Assistant's event loop, and the pass was quadratic. Once the unknown-signal store grew large enough, every boot froze all of Home Assistant -- HTTP included -- for the duration; at 104,000 stored signals that was about 15 minutes of apparent death per start, with no warning from HA's blocking-call detector because the work is pure CPU, not I/O. The load transform now runs off the event loop in an executor job, and the heal is rewritten from pairwise rescans to hash lookups with identical merge results (pinned by test against the old algorithm). The same 104k-signal store now heals in under a second, and a store of any size can no longer stall the rest of Home Assistant. Reported by @carlmiller99 (GH #72) with a py-spy-profiled analysis that isolated both the freeze and its root cause; this release exists because of that report.

### Changed

- **HAIR no longer listens to RF receivers.** Combined RF/IR hardware (Athom's RF IR Remote and similar ESPHome `ir_rf_proxy` builds) can expose its RF receivers as `infrared` platform entities, and HAIR subscribed to every receiver in the domain. That was the root cause behind the freeze above: ambient radio chatter is not IR, never decodes, and on the reporting install minted 500 phantom remotes and 340MB of stored noise in 33 hours. HAIR now skips receivers that read as RF (by registry naming: an `rf` token or an MHz-band token such as `433mhz`, without an `ir` token) at subscription, in capture-provider discovery, and in the receiver picker, logging each skip once. Stated plainly: if you were deliberately sniffing RF remotes through one of these receivers, those captures stop with this release, and there is no toggle to bring them back yet. RF as a proper, explicit opt-in is on the roadmap; excluding it silently by default is the honest interim, because HAIR cannot decode or replay what it was storing. The Home Assistant core platform currently exposes no attribute distinguishing RF from IR receivers, so naming is the discriminator available; if a receiver of yours is wrongly skipped, the log line names it and an `ir` token in its name restores the subscription.

### Added

- **The unknown-signal store is capped.** Two new bounds on sniffed signals: 200 per remote and 20,000 total (the existing 500-remote cap stays). When a cap is hit the oldest signals are evicted first, aliased rows last, and a warning names the remote and the receiver it was heard by. Clipped and plucked remotes are user creations and are never touched. Eviction is capacity protection, not hiding: an evicted signal reappears the moment its button is genuinely pressed again. A store already past the caps is trimmed once at load, so an install sitting on a flooded store recovers on its first boot after upgrading with no manual `.storage` surgery.

### Added

- **SmartIR climate files now import.** Dropping a SmartIR climate JSON on the closet converts it into a wig carrying a structured state matrix instead of refusing it. The importer walks the file the way the corpus is actually shaped -- mode, then fan, then swing, then temperature, with depth detected per branch -- keeps every mode, fan, and swing word verbatim, and brings the file's flat extras (sleep timers, LED toggles, one-shot codes) across as ordinary buttons riding alongside the matrix. Matrix wigs write the new `hair-wig/2` format; everything else stays v1, so older installs keep reading the wigs they already have. Documented in [the wig format](docs/wig-format.md). Together with the adopt path below, this answers the standing stateful-remote request (GH #62, thanks @avonpohle).
- **Adopt a matrix wig and you get a fully-controlled air conditioner.** ADOPT DEVICE on a climate wig creates a real `climate` entity where every combination of mode, fan speed, swing, and temperature is one complete IR code: each change resolves to its exact cell and transmits the whole state, the way AC remotes actually work. Swing and temperature controls light up only when the matrix carries those dimensions. The matrix is stored as its own file next to the device, so renaming a device never rewrites megabytes of Pronto.
- **Dimension-check fittings.** Fitting a 300-state matrix does not mean 300 sends. The session builds a checklist of 12 to 20 sends that walk every mode, every fan speed, every swing position, and the temperature extremes -- each dimension proven along its own axis stands in for the lattice, and the claim sentence in the dialog says exactly that. A fitted matrix wig keeps the green check and wears a cold blue glow, the stateful signature.
- **The state matrix card.** A matrix device's detail page grows a cold-blue STATE MATRIX card: browse the lattice one branch at a time (mode, fan, and swing chips, then that branch's temperatures as tiles, with the state the entity last transmitted wearing the glow), set a state and SEND it, or press "+ Command" to save the state as a named command. Saved states land in the commands list with a small STATE chip and work everywhere a command works. The Map action is absent on matrix devices on purpose: matrix climate reads the matrix, never the mapping.
- **CLIP on matrix wigs, gated.** Clipping a matrix wig onto the Clipper is back, behind a confirm that counts what it will mint -- "up to" N signals, an honest ceiling, with a slow-to-browse warning on the big ones -- because 2,689 rows should be a choice, not a surprise. Minted rows are named in the state grammar ("cool / fan: auto / 22"), and the clipped remote carries a stamp back to its source wig.
- **The adopt signpost.** Adopting a wig-stamped Clipper remote flat now passes a signpost first: the dialog names the source wig and the flat cost in real signal counts, then offers "Adopt the wig instead" beside the quiet "Adopt flat anyway". A wig that has since left the closet drops the wig road and says so.
- **Temperature units handled properly.** The climate block carries an optional `unit` ("C" or "F", default "C" -- the SmartIR corpus is Celsius by convention). Machine keys stay file-native forever; the entity declares the file's unit and Home Assistant converts the thermostat display both ways; panel displays convert dynamically to your install's unit; and names minted from a cell (the matrix clip, saved state commands) freeze in the install's unit at that moment and never rewrite. Preset-mode ACs are untouched and stay unit-agnostic -- the design splits the two on purpose, applying the lesson @ripolltata's metric report taught us back in GH #45.

### Changed

- On all three acquisition tabs (Sniffer, Clipper, Plucker) the expanded card's footer actions moved up into the card header, next to ADOPT DEVICE, and the footer row is gone: ADOPT DEVICE, ADD TO CLOSET, DISMISS (Sniffer only), DELETE, delete last everywhere. The delete button drops the "remote" / "blaster" wording for a bare Delete -- the card header already names the thing.

### Limitations

Stated plainly, because an importer that oversells is worse than none. Files from Xiaomi-controller sources whose codes are Raw are refused: that Raw is a proprietary compressed format, not timing data, and HAIR will not pretend to convert it. Roughly half a percent of corpus cells are unconvertible for other reasons and are skipped, with the reason written into the wig's notes; modes with no Home Assistant equivalent are skipped the same way, with receipts. Sparse matrices are honored -- a state absent from the file stays absent in HAIR, which never invents a cell. The dimension check attests that each dimension works along its own axis, not that all several hundred cells were individually fired. And imported files are treated as Celsius by convention unless they say otherwise, matching the corpus; there is no unit guessing.

The state model also explains a long-standing capture confusion (GH #16, @akikun21's TCL split AC): an AC remote's "buttons" capture as near-identical codes because every press transmits a full-state snapshot, not a button. Capturing one press is capturing one cell of the matrix; for a unit with a published SmartIR climate file, the matrix import above is today's answer.

## [0.8.1] - 2026-07-28 -- Adopt Device

### Added

- **Adopt Device.** Every code set now becomes a HAIR device in one step, from wherever you meet it. Closet wigs, Sniffer remotes, Clipper remotes, and Plucker blasters all carry one green ADOPT DEVICE button. A numbered dot on the button shows how many HAIR devices already run those codes; clicking through lists them with navigation to each, plus an entry to adopt again. Adopting from a wig copies every signal as a named command with protocol identities stamped fresh and recognizable names auto-mapped to entity actions, and the device type dropdown is seeded from the wig's kind.
- **The code library joined the closet properly.** Built-in library rows (rendered from the infrared-protocols codes package) now carry FIT, ADOPT DEVICE, and download alongside CLIP. Fitting a library codebook first snapshots it into your closet as a wig, since fittings live in wig files; repeat fittings land in the same file by content hash, so its ledger accumulates. Adopting creates the device directly with nothing written to the closet, and download hands you the rendered wig file. Snapshots carry origin `library` with the codebook id and library version in the notes, and the render is deterministic, so fittings of the same library version are comparable across installs.
- **A dead emitter now tells you** (follow-up to the GH #65 resilience fix). When a send skips or fails an emitter, HAIR raises one persistent notification naming the blaster and the reason. One notice per emitter that replaces itself instead of stacking, and it dismisses itself the next time that emitter answers a send.
- Closet search now matches the kind and product identifier fields, so a UPC typed straight off the box (or "candles") finds the wig.

### Changed

- The Clipper's "+ Add Remote" and the Devices tab's "+ Add Device" buttons are now simply "+ Add", ahead of a planned split between controlled devices and trigger remotes. The docs say "+ Add" now too.
- The "Make HAIR Device" and linked-count chips on Sniffer, Clipper, and Plucker cards retired in favor of the ADOPT DEVICE button described above.
- Closet row buttons reordered and recolored for consistency: ADOPT DEVICE green and first, FIT blue, CLIP copper, DELETE last. Button spacing in the closet and the Mirror now matches the signal rows everywhere else.
- The v0.6.1 changelog entry about fused Samsung32 end pulses was reworded with a dated correction note; an earlier version asserted an emitter replay mechanism that code review could not support. The captures and the fix stand.

### Fixed

- SmartIR imports whose Base64 codes arrive with their padding stripped (a common shape in circulated files) convert now instead of being refused.
- The kind hint in the wig editor no longer overlaps its input box.

## [0.8.0] - 2026-07-28 -- Perfect Fit

### Added

- **Fittings.** A wig can now be proven on real hardware, and the proof travels with the file. FIT on any closet wig opens a fitting session: pick an emitter, send each signal, mark WORKED or DID NOT. Marks persist into the wig file as you make them, so a fitting survives closing the dialog, restarts, and updates; pressing FIT again resumes with untested signals first. When every signal works the session turns green and FINISH records the fitting under your name, with an optional GitHub handle. Complete fittings ride inside the wig on download and share; partial or in-progress fittings stay local, so a shared wig never carries half a claim. The closet shows a green check on fitted wigs, yellow while partial (your own perfect fit gets a small glow), with fitted and not-fitted filter chips, and each wig keeps a ledger of every fitting, opened from the status chips in the session.
- **Fitting signatures.** Recorded fittings are signed with an ed25519 key generated on the install (the `cryptography` package Home Assistant already ships). A signature proves a fitting was not altered or forged after recording; the ledger shows signed, unsigned, and signature-mismatch states distinctly. Unsigned fittings remain valid as self-reported records. No Home Assistant identifier, raw or hashed, is ever written into a wig.
- **Wig kind.** An optional `kind` field says what the device is ("candles", "soundbar", "tv"). Asked once at the signing screen when a wig has none, editable in the wig editor, auto-stamped when exporting fan, AC, light, and screen devices. Suggestions plus free entry; values squash to one lowercase word.
- **Product identifiers.** Wigs can carry FCC ID, UPC, ASIN, and verified-OEM anchors (single values or lists, for rebadged device families sold under several listings), editable in the wig editor and Add to Closet. Off-brand hardware stays findable when its brand and model mean little. Documented in [the wig format](docs/wig-format.md).
- A Fitting Send provenance chip in the Mirror, so a long fitting session never reads as mystery traffic.

### Fixed

- **One unavailable emitter no longer fails a multi-emitter send** (GH #65, thanks @rvgfox). Sends now succeed when at least one emitter fires, skip emitters Home Assistant already knows are down, log exactly which emitter failed and why, and only error when every emitter is unreachable, with a plain message instead of a raw driver string. RC-5 toggle and Dyson counter state now advance when at least one send lands, so a late emitter failure cannot desync a device that already received the frame.

### Changed

- The Spanish panel translation was reviewed by a native speaker (thanks @Waterbrain, GH #67), and the German README summary by @EckeFL (GH #64).

## [0.7.2] - 2026-07-24 -- HACS Haircut

### Changed

- The Dyson protocol decoder, shipped as a beta in 0.7.1, is now part of the stable release. The code is unchanged from the beta: HAIR decodes each Dyson frame, keeps device and button as the signal's identity so the rolling mod-4 counter does not split one button into many, and advances that counter on every send so consecutive presses are always accepted.
- Packaging and validation. The manifest now declares its `http` dependency and has its keys sorted, and an invalid `icons.json` was removed, so HAIR passes Home Assistant's hassfest checks. None of this changes how HAIR runs; it clears the last requirement for listing in the HACS default store.

## [0.7.1] - 2026-07-20 -- Blow Dry

### Added

- A Dyson protocol decoder (beta, hardware verification in progress). Dyson fans rotate a mod-4 counter in every IR frame and reject a replayed value, which is why stored captures only worked about a third of the time (reported by @Esp32-zapper, GH #33). HAIR now decodes the frame, treats device+button as the signal's identity so rotating presses collapse to one signal, and advances the counter on every send so consecutive commands are always accepted. Applies to sends from HAIR devices and to catalog Test presses.

### Fixed

- Girr import accepts all four root elements the spec allows; a file whose root is a bare commandSet or command now imports as one remote named from the file.
- Girr files that hoist protocol parameters to the commandSet level now skip with the accurate "re-export with Pronto included" message instead of "no usable representation".

## [0.7.0] - 2026-07-20 -- Big Wig

### Added

- The Closet: a new panel tab for portable code sets, called wigs -- one JSON file per remote, raw Pronto as the payload, in a small documented format anyone can write (`docs/wig-format.md`). Library codebooks and your own wig files hang on one shelf, organized by brand, searchable, with signal-name peek on every entry.
- An import funnel on the Closet's drop bar: SmartIR JSON (all four encodings; climate files refused with an explanation), Flipper Zero `.ir` (raw and parsed), LIRC `lircd.conf` (raw codes and space-encoded remotes), and Girr exports from IrScrutinizer all convert into wigs on drop. Anything a conversion skips is written into the wig's notes with a reason.
- Add to Closet on every Sniffer, Clipper, and Plucker remote and on HAIR devices; CLIP on every closet entry to materialize it as a working Clipper remote. Re-clipping updates the existing remote instead of duplicating it.
- Make HAIR Device (formerly Promote) now carries the whole remote: every signal arrives as a named command, recognizable names auto-map to entity actions, and the new device stays linked to its source remote with a live device chip on all three catalog tabs.
- Direct fan speed levels: map Speed 1 through Speed 10 commands and the fan entity gets a real percentage slider that fires the matching level in one send. Contributed by @feiming (#54).
- Per-remote delete on the Sniffer, with confirmation; a deleted sniffed remote returns if a receiver hears it again.

### Fixed

- Climate devices with only a power command mapped now expose a synthetic AUTO mode so they can be turned on from the climate card; the mode retires itself once a real HVAC mode is mapped. Reported by @Mesmer88 (GH #58).

### Changed

- Tab order is now Devices, Sniffer, Clipper, Plucker, Closet, Mirror, with uppercase tab labels and a per-tab accent color (Devices green, Clipper copper, Closet oxblood, Mirror silver).
- Device cards on the Devices tab truncate long names before they reach the corner actions.

## [0.6.9] - 2026-07-20 -- Trim

### Fixed

- The panel footer reported v0.6.7 on v0.6.8 installs. The version constant in the panel source missed the release bump; it now reads the shipped version, and a new test pins the footer constant and the compiled bundle to manifest.json so the footer can never drift from the real version again.

### Changed

- Fresh README screenshots: the device detail and action mapping shots now show the current UI (including the Custom... action entry), the Mirror tab appears in the README for the first time, the assigned and trigger popovers get a row, and a Japanese panel screenshot shows the ten-language support doing its job.

## [0.6.8] - 2026-07-19 -- French Braid

### Added

- HAIR speaks ten languages. The panel and the setup wizard ship in English, Spanish, French, Japanese, German, Polish, Portuguese (pt and pt-BR), Dutch, Italian, and Russian, following your Home Assistant profile language automatically with English fallback. Every non-English locale was drafted by a programming assistant and is marked "reviewer wanted" inside its dictionary file; native-speaker reviews are one-file PRs, and the reviewer's name goes in the file. See "Adding a language" in CONTRIBUTING.
- Command vocabulary localizes end to end. Template names and action labels render in your language, an accepted template stores the localized name (your data, your language), and assign-time auto-mapping recognizes the vocabulary of every shipped language at once, so a command named "Allumer", "Einschalten", or "電源オン" wires itself the same way "Power On" always has.
- Plural grammar done properly. Polish and Russian counts render through CLDR plural rules (1 sygnał / 2 sygnały / 5 sygnałów), not English-shaped if/else. Dates and timestamps follow the panel language too.
- The Map action popover gains a Custom... entry: type any action key (temp_30, and the like) directly, no re-import needed to fix a mistyped mapping.
- Nokia32 (RC-MM) decoding, the first guest decoder in the registry, contributed by @rohrsh with identity support for Foxtel boxes. Captured Nokia32 signals now carry decoded identities like the other seven local protocols.
- A parity test suite makes translations safe to contribute: key parity, placeholder parity, brand-name preservation, and vocabulary coverage all fail CI before a stale or broken translation can ship blanks.

### Fixed

- The stray "Templates" button in the Assign dialog's custom-name mode is now a Cancel button, which is what it always did.

### Changed

- Every string in the panel now lives in one dictionary file per language instead of being scattered through the components; 428 strings extracted at pixel parity.

## [0.6.7] - 2026-07-19 -- Shampoo

### Added

- Multi-emitter sends are staggered. Two blasters keying up at the same instant superimpose in the air, and any receiver in range of both hears a hybrid pulse train that decodes as nothing. HAIR now serializes every transmission it originates and inserts a short quiet gap whenever the transmitting emitter changes, so multi-emitter device commands and multi-emitter tests each come out clean. Same-emitter bursts are unaffected, and sends from other integrations remain outside HAIR's control.
- Garbled echoes are recognized as the house's own voice. A HAIR send that comes back damaged (reflections, marginal range, protocol timing quirks) used to miss the echo claim and mint a junk Sniffer row per mangle. Send expectations now carry the transmitted frame's shape; an unclaimed, undecodable capture arriving inside the send window that resembles what just went out is claimed as a garbled echo, marks the Mirror row heard, and never reaches the Sniffer. Captures that decode cleanly are never swallowed, so pressing a real button moments after a test is safe.
- "+ Mirrored Signal" joins Sniffed and Clipped in the device footer. The third road for getting codes into a device gets its road sign.
- Unknown-send rows explain themselves. A foreign send that no receiver heard now reads "Unknown IR signal sent" with a plain sentence naming the blaster and what to do about it, in place of a mysterious grey row with disabled buttons.

### Fixed

- The Promote dialog's name field could render as an empty, unfocusable shell. It was the panel's last dialog built on a lazily-loaded Home Assistant element; rebuilt on the same plain input every other dialog uses. The suggested name pre-fills and Enter creates.
- The Mirror's silver bloom now follows the trigger glow's exact lifecycle: bright, fade, one last pass, gentle exit.

### Changed

- Eleven dialogs now draw from one shared style module, the third extraction after the popovers and the action chips. Roughly 700 lines lighter at pixel parity, and groundwork for translations: every shared style and string now lives in exactly one place.
- Mirror rows are individual rounded cards, and a send that lands while you watch blooms the whole card. Count dots render digits on tabular figures so every number sits identically in its circle. Heard-back wording says "last heard", describing the most recent send. Add-signal actions in the Clipper and Plucker are quiet accent-colored text buttons matching each tab's color.

## [0.6.6] - 2026-07-18 -- Mirror

### Added

- The Mirror tab: see what your house transmits. Every IR command sent through Home Assistant now appears as a row in a new panel tab, whether anything heard it or not -- HAIR device commands, catalog tests, automations, and even other integrations sending through the native infrared platform, caught the moment their emitter fires. Each row shows the send's identity (the assigned command name when there is one, else the decoded protocol identity), which emitter carried it, whether a receiver heard it back and in which room (resolved through the receiver's Home Assistant area), how it originated, and the running send count. A send that lands while you are watching blooms the row silver. Rows carry the same Assign, Test, and Trigger actions as everywhere else, plus the code viewer, so the Mirror doubles as a third way of importing codes: press a button in any vendor app whose blaster transmits through the infrared platform, and if a receiver hears it, the code lands in the Mirror one Assign away from living in HAIR. Delete on a Mirror row clears the entry, and the row returns the next time that signal is sent -- the same come-back-when-heard behavior signals have everywhere else, so clearing out old experiments never damages the audit. Homes with no receiver at all simply see their sends without heard-back detail, and "not heard" reads as neutral information rather than an alarm, because plenty of setups are transmit-only on purpose.
- Triggers never fire on the house's own transmissions. When HAIR sends a command and a receiver hears the echo, that capture is attributed to the send and routed to the Mirror instead of the trigger and Sniffer pipeline. A trigger bound to a signal now means "when this arrives from the outside world", a physical remote or another app, and cannot feed back on HAIR's own output. The trigger dialog says so when you create one from a Mirror row.
- Clicking the Assign button on a signal that already has assignments opens a small picker: add another assignment, or click an existing one to jump straight to that device's card on the Devices tab. Exactly the flow the Trigger button has had since v0.5.7. The hover tooltip still summarizes the assignments for a quick glance.

### Changed

- Assigned signals stay visible in the Sniffer. Since v0.4.0, once a signal was assigned to a device command, re-pressing that button on the physical remote was silently swallowed, which made the Sniffer look broken exactly when everything was working: you assign a button, press it to celebrate, and nothing flashes. That suppression existed to keep HAIR's own transmissions out of the feed, and the Mirror's echo attribution now does that properly, so the suppression is gone. An assigned button flashes in the Sniffer forever, and a deleted signal row comes back the next time the button is pressed, the same way any signal appears when heard. Dismissing the remote remains the one way to hide activity you do not want to see.
- The row action buttons (Assign, Test, Trigger, Delete, Dismiss) now share one style module across every tab, so the chip anatomy and colors cannot drift apart again.

### Fixed

- The v0.6.1 known issue is retired: a trigger no longer loses its yellow badge when the startup heal merges duplicate rows. The identity matching was already in place end to end; the badge was orphaned because the merged-away row was gone from the Sniffer and the old suppression kept it from returning. With assigned signals staying visible, the next press of the button recreates its row and the badge re-attaches through the decoded identity, which also survives any future heal.

## [0.6.1] - 2026-07-18 -- Hot Towel Finish

### Fixed

- A single jittery pulse no longer splits an NEC button into two rows. Real receivers occasionally deliver a capture where one pulse measures in the dead zone between the protocol's two legal widths while every other pulse is fine; the strict decoder rightly rejected the frame, so the capture fell back to byte-level identity and became a second row for the same button. When the strict decode fails, HAIR now re-reads the frame leniently and accepts the result only if NEC's own built-in checksum validates, so a one-pulse wobble cannot fake a different button and a genuinely corrupt frame still decodes as nothing. Reported by @blalor with two captures of his Previous Track button, which are now permanent fixtures in the test suite.
- NEC captures that start with leftover repeat chatter from a previous press decode now. The decoder used to require the capture to open on the main frame's leader; HAIR now seeks forward past a stray repeat marker or partial burst to the true frame start. This was the class behind several bench remotes whose buttons never decoded.
- Air conditioner devices finally expose real target temperatures. The climate entity has supported temperature presets since the entity work landed, but nothing could create them from the UI. Commands named like "Temp 22" or "Temperature 26" now map themselves to the matching temperature step and register the degree value on the thermostat, the same way "Mode: Cool" and "Fan: High" have always self-mapped. Deleting a temp command retires its step. Found by @ripolltata (GH #45), who read the source and correctly identified a half-shipped feature; thank you for the precise report.
- The thermostat dial is draggable from the start. Without an initial target temperature the dial rendered no handle, and nothing could ever set the first target, so a preset-equipped AC was stuck read-only. The entity now starts at the middle preset; nothing transmits until you actually move it.
- The climate entity follows your installation's temperature unit instead of assuming Fahrenheit. Metric users' presets are Celsius now, as they always should have been.
- Samsung32 captures whose end pulse arrives fused with a following frame decode now. Real captures show the end pulse can arrive welded to the next frame's leader with no gap at the junction; the decoder tolerates the fused pulse while the protocol checksum keeps gating every decode. Found on the bench with real captures, which are now fixtures. (Wording corrected 2026-07-28: an earlier version of this entry asserted a specific emitter replay mechanism that later code review could not support; the captures and the fix stand.)

### Changed

- The most-recent-hit Assign button in the Sniffer wears a mint rim, and each new hit blooms it into a mint ring. The old pulse used the same green as the button fill, so the halo disappeared into it.
- The adopters table gains SMLIGHT Ultima native receiving (HA 2026.7), the second receiver source after ESPHome.
- The infrared-protocols test dependency cap moved from <8.0 to <9.0; upstream's 8.0.0 changes only Edifier code sets and keeps the command contract.

### Known issues

- When the startup heal merges duplicate rows, a trigger created on one of the merged rows can lose its yellow badge in the Sniffer, because the surviving row carries a different waveform identity. The trigger itself keeps firing normally; only the row badge and count display are affected. A proper fix (triggers following decoded identity, the way commands already do) is planned as its own release.

## [0.6.0] - 2026-07-17 -- Shave and a Haircut

### Added

- HAIR now decodes seven more protocols: Sony SIRC (12, 15, and 20-bit), Symphony (the ceiling-fan family), Philips RC-5 (including the RC5X extension), Samsung32, Sharp, Kaseikyo (the Panasonic family), and Marantz Extended. Until now only NEC signals got a decoded identity; every other remote leaned on the byte-level tiebreaker, which is exactly where the remaining rough edges lived. A decoded signal gets the strongest identity HAIR has: stable per-button matching that survives receiver jitter, clean re-encoded transmit instead of replaying captured timings, and the protocol name on the Sniffer row.
- The decoders live inside HAIR and are written in the shared infrared-protocols library's own style, because that library is their long-term home. Each one is headed upstream as a pull request; whenever a Home Assistant release bundles a library version that can decode one of these protocols itself, HAIR automatically defers to the library for that protocol, no update required. Until then the built-in decoder covers the gap. The diagnostics download lists which source is serving each protocol.
- RC-5 and Marantz remotes alternate a toggle bit between key presses so the receiver can tell "held" from "pressed twice". HAIR now tracks that state per command and flips it on every send, the way the original remotes do.

### Fixed

- One button is one row again, even on remotes without a decodable protocol in yesterday's HAIR. Day-one v0.5.8 reports showed the strict byte-level identity could split repeat presses of a single button into many Sniffer rows: the press length varies, so captures contain different numbers of repeated frames, and on some receivers the pulse widths wobble across a quantization edge between presses. The new decoders read the actual bits instead: a capture is split into its frames, each frame is decoded, and the majority decides, so a two-frame capture, a three-frame capture, and a jittery capture of the same button all produce the same identity. Reported by @loic.gouraud (twelve rows for twelve presses of one button) and @blalor (a duplicate row on an NEC remote) within a day of v0.5.8 -- thank you both for the fast, precise reports.
- Sniffer catalogs that already fragmented heal at startup: the existing load-time merge now runs with decoded identity available, so the split rows collapse into the oldest row, keeping its alias and summing its hit counts.
- The ceiling-fan class from GH #38 decodes now. Symphony remotes send a preamble frame or two and then repeat the button code for as long as the button is held, so every capture used to look different. The majority vote discards the preambles and the truncated tail, and all captures of a button collapse to one row. Thanks @mvdwetering for the ESPHome log that identified the protocol and the preamble detail; your captures are in the test suite.
- Sony remotes transmit reliably from the catalog now: decoded Sony signals re-encode canonical timings on Test and device TX, the same first-class treatment NEC has had since v0.4.0.

### Changed

- Decode-capable protocols no longer market themselves as "NEC today" in the docs. The registry reports itself in diagnostics, including whether each protocol is served by the bundled library or by HAIR's built-in decoder, and whether its transmit path re-encodes or replays raw.
- The infrared-protocols test dependency cap moved from <7.0 to <8.0; upstream's 7.x line keeps the same command contract (verified against source).

## [0.5.8] - 2026-07-14 -- Fine-Tooth Comb

### Fixed

- Triggers can now tell apart buttons on remotes whose signals look alike. Some remotes, Sony being the common one, encode their bits in pulse widths that all fall below the cutoff HAIR uses to sort pulses into short and long, so every button on the remote produces the same coarse pattern. The Sniffer already stored those buttons as separate signals, and their nicknames worked, but a trigger created for one button fired for all of them, which made the whole remote unusable as a control surface for automations. Triggers, the assigned-command matcher, and repeat suppression now use the byte-level identity that sits underneath the coarse pattern, so each button gets its own trigger. Reported by @loic.gouraud on the forum and by @somethingp (GH #43), with the same root cause behind @blalor's Sony remote report.
- Those same triggers now also survive the coarse pattern *changing between presses*. Sony's long pulse sits exactly on HAIR's short/long cutoff, so the identical button can read as one pattern when you store it and as another when the receiver hears it again; on the bench this made only 2 of 4 Sony triggers fire, seemingly at random. Every place HAIR asks "is this the same signal?" -- trigger matching, the assigned-command matcher, Sniffer row grouping, repeat suppression, and the green Assign dot -- now uses one tiered identity: the decoded protocol identity when both sides have one, else the byte-level identity, else the coarse pattern. The byte-level identity survives the flip exactly, so all four buttons fire reliably. Nothing that matched before stops matching: the coarse pattern is only ever consulted when nothing better exists on both sides. This is also @blalor's "hardly ever shows the same signal twice" report.
- Assigning one button on such a remote no longer swallows its siblings. Previously, assigning one signal to a device command made the other buttons on the remote match that command, so they disappeared from the Sniffer and re-pressing them looked like a press of the assigned button. The green Assign dot follows the same rule now, so it appears only on the row you actually assigned -- and both the suppression and the dot survive the pattern flip, so an assigned button no longer reappears in the Sniffer as a brand-new signal.
- A single press on remotes that transmit several frames per press now counts once, even when individual frames of that press land on opposite sides of the short/long cutoff. Sony sends four or five full frames each time you press a button; the dedup window slides and is keyed per trigger, so one press is one fire and one hit. Note for min-hits users on such remotes: one press now counts as exactly one hit, where it could previously count as two or three, so a trigger with a min-hits threshold may need the threshold revisited (it now genuinely means distinct presses).
- Editing a signal's Pronto code now re-points its trigger even when the change does not shift the coarse pattern, which is exactly the case on these remotes. Rewiring carries the full identity, decoded layer included.
- Sniffer catalogs that already contain flip-duplicates of the same button (one row per side of the cutoff) heal at startup: the rows merge into the oldest one, keeping its nickname and summing its hit counts.
- IR receivers are now discovered continuously instead of once at startup. Previously HAIR looked for receivers exactly once, when the integration loaded, so a proxy added later was never heard from until you manually reloaded the integration. Worse, if HAIR happened to load before your receiver's integration on a cold boot, it saw zero receivers and permanently switched to a legacy listening path that the recommended ESPHome configs do not even emit -- the "I installed it and nothing shows in the Sniffer" experience. Receivers are now picked up the moment they appear, released cleanly when they are removed, re-subscribed when an ESPHome device is reloaded or re-adopted (previously the subscription could be left pointing at a dead entity), and a final re-scan runs when Home Assistant finishes starting. The legacy path is now used only where it belongs: on HA 2026.4-2026.5, which lack the native receiver API. Reported twice by @blalor (forum posts #85 and #102) -- the second report is what cracked the first.

### Changed

- Existing triggers are upgraded gently: at startup each stored trigger whose code decodes as a known protocol (NEC today) gains the decoded identity, which is validated by the protocol's own checksum and therefore cannot mis-scope a trigger. The byte-level identity is deliberately NOT retrofitted onto old triggers -- a stored code that was snapped or re-encoded can hash differently from live captures, and a wrong hash would silence the trigger. Old triggers keep their broad matching; triggers created from now on carry the full identity from birth.
- When an upstream decoder for a boundary protocol lands (a Sony SIRC decoder for `infrared-protocols` is planned), the decoded tier takes over for it automatically with no further HAIR changes.

### Added

- Light devices gain Color Temp Warmer and Color Temp Cooler command templates, a `color_temp` command category, and name auto-mapping, so color temperature buttons captured from an IR ceiling light organize themselves like any other command. They are usable today through each command's button entity. Entity-level color temperature control (a temperature slider on the light) is deliberately not exposed yet; doing it honestly needs per-device calibration, and that is being designed separately. Thanks @nogic1008 (GH #40).

## [0.5.7] - 2026-07-05

### Added

- Location-aware triggers. A trigger's event now reports where the signal was received: the event data carries `receiver_entity_id` plus the receiver's `receiver_area_id` and `receiver_area_name`, resolved live from Home Assistant's area registry at fire time. You can now route an automation by room, for example mute only the speakers in the room whose receiver heard the button. Triggers also gain an optional Receiver scope in the trigger dialog: leave it on "Any receiver" (the default, unchanged behavior) or pick one or more receivers so the trigger fires only when one of them observes the signal. A single physical press heard by several receivers fires each matching trigger once. Requested by @blalor, with a workaround and independent endorsement from @Didgeridrew (GH #34).
- Multiple triggers on the same signal are now supported, so you can create one per room with different receiver scopes.
- Spanish (`es`) translation for the config flow and options dialogs. Contributed by @Waterbrain (GH #37, closes #36).

### Changed

- Signal-row indicators are now unified on a single corner-dot pattern. The Assign button shows a green dot when a signal is assigned to at least one device command, with a small count when it maps to more than one; hover for the list. The Trigger button shows a yellow dot, counted the same way, and the old solid-fill "trigger on" styling is gone. The Trigger button opens a small picker when a signal already has one or more triggers, so you can edit an existing one or add another.
- Assign and Trigger indicators now refresh live across browser tabs when a signal's assignments change.

### Fixed

- HAIR panel layout under Home Assistant 2026.7+. The `ha-top-app-bar-fixed` component now expects panel content slotted inside it; HAIR was rendering content as siblings, which caused the empty scroll container to expand to viewport height and push the page content down by roughly 1200 pixels (a sizeable forehead). Panel content is now slotted correctly. No change for users on HA 2026.6 or earlier. Reported by @Didgeridrew (GH #31).

### Added

- HAIR version number is now shown as a quiet centered footer at the bottom of the panel, so the installed version is identifiable at a glance without opening Settings.

## [0.5.5] - 2026-06-24

### Added

- Send times and Ditto count are now editable on every catalog signal (Sniffer, Clipper, Plucker) and every device command. Send times retransmits the full command. Ditto count appends repeat frames after the main frame; some strict receivers, notably commercial audio gear, require at least one to register the command. Both fields are also available in the assign dialog when assigning a sniffed signal to a HAIR device.
- HAIR observes NEC dittos at capture time and shows the count in the signal editor as a hint ("Observed at capture: N dittos"), so you can match Ditto count to what the remote emits.

### Fixed

- The Test button on catalog signals now honors Send times and Ditto count, matching the device-side Test behavior.
- The Ditto count chip on a command row, and the matching editor and assign-dialog inputs, all hide when the command or signal will transmit as raw Pronto (no decoded protocol, or the per-command NEC/PRONTO pill toggled to PRONTO). Previously they showed even though dittos do not fire on the raw replay path.

## [0.5.1] - 2026-06-23

### Fixed

- Tested and newly-assigned NEC commands now transmit clean decoded timings, so receivers that are strict on timing tolerance accept them on the first try. Reported by @frafall (GH #14 follow-up).

## [0.5.0] - 2026-06-22

### Added

- HAIR Plucker. A third capture tab, alongside the Sniffer and Clipper, that pulls IR codes already learned in a vendor blaster into HAIR as native signals, without re-learning each one at a receiver. HAIR registers a no-transmit observer emitter (the HAIR Tweezer) on HA's native `infrared` platform, asks the vendor integration to replay a stored code by name through that emitter, and captures the code before it becomes physical IR. Nothing is broadcast over the air during a pluck, and the blaster keeps working normally. Register a blaster with "+ Add Blaster" (vendor entity plus the appliance name you learned the codes under), then "+ Pluck Signal" with a stored command name. A plucked signal behaves like a sniffed or clipped one: test, alias, trigger, assign, or promote.
- Pluckable vendor registry. The Plucker works with any integration that can replay a stored code by name through a caller-chosen emitter. [Tuya Local](https://github.com/make-all/tuya-local) is the first to support it. Adding another vendor is a single YAML file in `custom_components/hair/pluckable/` with no HAIR code changes. The new guide [Making your integration pluckable](docs/making-your-integration-pluckable.md) explains the service contract for integration authors, and `custom_components/hair/pluckable/README.md` documents the registry file format.
- Blasters (Pluckable) section on the Devices tab. Lists the vendor blasters HAIR can pluck from, with an "Open in Plucker" action on each. Both the Plucker tab and this section appear only when a compatible blaster is configured. The Plucker requires HA 2026.6+ on the receiving side (where the `infrared` platform exports `InfraredEmitterEntity`).

### Changed

- The transmit-mode pill (NEC / PRONTO) and the send-count indicator on a device command now sit on the command name line, just to the right of the name, instead of in the row's action group.
- Refreshed the panel iconography: the Sniffer signal icon, the Devices remote icon, the Plucker tab and Blasters card (tweezers), and the Clipper tab (hair clippers).
- A Sniffer remote now pulses its row background when it receives a signal, which replaces the previous card-border flash. A collapsed card flashes as a whole; an expanded card flashes just its top row, leaving the signal list below readable.
- The "Open in Plucker" and trigger hit-count badges now render in uppercase to match the rest of the panel.

## [0.4.20] - 2026-06-19

### Added

- A single Pronto editor for signals and device commands. The old read-only "copy code" popover and the separate paste-a-signal dialog are replaced by one editor you open from the copy/edit glyph on any Sniffer signal, Clipper signal, or device command. It validates the code live (carrier frequency, burst pair count, S/L diamond preview), recognizes a known protocol as you type ("Recognized as NEC"), grows to fit the code so a long Pronto opens fully visible, and lets you copy the code by selecting it (with a keyboard hint, since the panel runs in a context where the browser blocks programmatic clipboard writes on plain http).
- Edit a stored Pronto in place. Change the code on a Sniffer signal, a Clipper signal, or a device command, and HAIR re-evaluates it as if freshly captured (new fingerprint, carrier, and decoded identity). If the edited signal or command has a trigger bound to it and the change shifts the S/L fingerprint, the trigger re-points to the new code automatically, and the editor names the trigger it moved.
- Snap an off-standard carrier to the nearest IR standard. On the Sniffer, when a captured signal's carrier reads off the common consumer standards, the editor shows an amber notice with a one-click "Snap to N kHz" button that re-encodes the Pronto at the nearest standard (30, 33, 36, 38, 40, or 56 kHz). Useful for a receiver whose frequency detection drifts a little. You review the result before saving.
- Rename a device command. Rename a command inline on its row or in the editor, and any action mappings that pointed at the old name follow it to the new name automatically. The editor names any trigger affected by the change.
- Send a command more than once per press. Each device command has a "Send times" count (1 to 10): set it when you assign the signal, or change it later in the command editor. HAIR transmits the whole command that many times with a short gap between sends, for devices that need a repeat to register. A small orange indicator on the command row shows the count when it is greater than 1. Requested by @AJErazzor (GH #29).

### Changed

- The transmit-mode toggle on a decoded command now reads as the protocol name (for example "NEC") for the clean re-encoded path and "PRONTO" for the captured-replay override, instead of "AUTO" and "RAW". Both states are colored to match the signal's S/L diamonds: blue for the decoded protocol, orange for the captured Pronto.

### Fixed

- Assigning a signal as a standard-action command now wires up the action mapping. Picking a name like "Fan: Auto", "Mode: Cool", or "Power" while assigning previously created the command but left it unmapped, so the ACTIONS button stayed blank and an AC's fan or mode never appeared on the climate entity. The assign path now applies the same auto-mapping the learn path does, including registering an AC's fan and HVAC modes.
- Reordering remotes on the Sniffer no longer snaps back. When the store held a low-hit remote that the Sniffer hides behind its noise filter (or a dismissed remote), the drag list left those out, the reorder was rejected, and the list silently reverted. A reorder now arranges the remotes you can see and leaves the hidden ones exactly where they are.

## [0.4.0] - 2026-06-09

### Added

- Pick a known device when creating a remote. The Create Remote dialog on the Clipper tab gains a Type dropdown: leave it on Blank remote for the usual remote you fill by pasting, or choose a manufacturer and model under "From code library" to materialize a remote pre-filled with one signal per button, each named for its function. The list is whatever device codes your installed Home Assistant infrared library carries (TVs from LG, Samsung, Vizio and Sharp, Sony PlayStation, a few audio and lighting devices). It is a shortcut for the supported devices, not a universal lookup -- anything not listed is still a paste-Pronto away.
- Protocol-decoded matching for NEC-family remotes. When HAIR can read a captured signal as NEC, it records the decoded identity alongside the raw timings. Pressing an already-assigned button is now recognized reliably even when the receiver path jitters the timings, so it no longer leaks back into the Sniffer as an unknown signal.
- Encode-from-decoded transmit. For commands HAIR decoded as NEC, Test and automations send clean, library-encoded timings instead of replaying the captured ones. A per-command toggle (AUTO / RAW) on the device detail lets you fall back to the captured timings for the rare device that wants them.

### Changed

- Transmit uses canonical NEC timings by default for decodable commands, with the per-command opt-out described above. Commands HAIR cannot decode transmit exactly as before.
- The Sniffer empty state now tells "no IR receiver is set up" apart from "no signals yet", so a missing receiver does not look like an idle one.
- The Assign and Trigger dialogs show a signal's name when you have given it one, instead of the raw diamond pattern.
- Diagnostics now report the installed infrared library version and a count of decoded commands by protocol.
- The Clipper now has a persistent "Delete remote" button on every remote, so a remote can be removed in one step instead of deleting each signal first. The confirmation names the remote and how many signals it holds.

### Fixed

- Replaying a captured NEC signal failed against some destinations that expect clean timings (for example a NAD C320BEE bridged setup), because the captured Pronto carried receiver-side timing distortion. Transmitting the re-encoded canonical timings fixes it. Reported by @frafall (GH #14).
- The code-library picker and diagnostics no longer do file-system work on the event loop. Building the manufacturer list and reading the installed library version now run in a worker thread, clearing the blocking-call warnings Home Assistant logged when opening the Create Remote dialog or downloading diagnostics.
- Panel components now register defensively, so a re-evaluated frontend bundle no longer throws a "name has already been used" error in the browser console. The panel rendered correctly either way, but the stray exception is gone.

### Removed

- The Broadlink capture provider. Its learn-mode output was never a sendable IR code, so capturing through it could not work. Broadlink transmit is unaffected. Broadlink receive belongs upstream in the Broadlink integration.

## [0.3.4] - 2026-06-08

### Fixed

- Distinct IR codes that share an S/L fingerprint are now kept as separate signals. Some protocols (the Panasonic and Kaseikyo family, the TCL family, and a handful of similar consumer remotes) have a "long" pulse that sits just below HAIR's S/L threshold, so genuinely different buttons produced the same S/L pattern. The Clipper's duplicate guard then refused the second paste as "already on this remote", and on the Sniffer the two signals collapsed into one. HAIR now adds a byte-level tiebreaker so signals that share a pattern but carry different timing are stored, named, tested, reordered, and assigned independently. Only an identical code is still treated as a duplicate. Reported by @SNMetamorph (GH #13 follow-up) and @akikun21 (GH #16).
- Empty Actions popover on Other-type device cards. The Actions button now hides on devices whose platform (remote) does not expose mappable feature actions, so it no longer opens an empty popover.

## [0.3.3] - 2026-06-07

### Fixed

- Updating a device while its entity was still being registered with Home Assistant could raise "Attribute hass is None for &lt;entity unknown.unknown=unknown&gt;" and roll back the change. The race fired most often when promoting a remote with several commands (each command-add fires a device update before the entity registration coroutine has finished). Affects every HAIR entity platform (media_player, climate, fan, light, switch, cover, remote, button). Each entity's update path now defers state writes until registration completes; the initial state captured at construction time is correct and is written when HA finishes adding the entity. Reported from a Seeed XIAO IR Mate user 2026-06-07.

## [0.3.2] - 2026-06-06

### Added

- Drag-to-reorder across the panel. Drag device cards on the Devices tab, remotes on the Sniffer and Clipper, and the signals within a remote on both tabs. On the Sniffer and Clipper a six-dot grip handle replaces each remote's leading icon (blue on the Sniffer, copper on the Clipper) and a lighter gray grip sits on each signal row; device cards drag by the whole card. The order you set persists across reloads.

### Changed

- The Sniffer and Clipper no longer order remotes by hit count. They use the manual order you set by dragging, and a newly seen remote or newly added signal appears at the top until you move it. Existing lists are seeded once from the previous hit-count order on upgrade so nothing jumps around.
- Renamed the Clipper's add buttons to match the Devices tab. The top-right "Create" is now "Add Remote" (mirroring "Add Device"), and the in-card "Create" is now "Add Signal". The in-card button is a lighter borderless text action instead of a pill.

### Fixed

- The Clipper no longer accepts a Pronto code that is already on the remote. Previously a repeated paste created a second signal with the same fingerprint that could not be used independently and broke reordering. Pasting a duplicate now returns a clear message, and any duplicate created by an earlier version is removed automatically on the next restart.

## [0.3.1] - 2026-06-06

### Added

- A copy control on every signal row (Sniffer and Clipper) opens a small popover showing the signal's raw Pronto code in a selectable box, with a Copy button. Copy works on plain http via a clipboard fallback, and the code is always selectable so you can copy it by hand if needed.

### Changed

- The Clipper's "Create" button moved to the top-right of the tab bar, matching the Devices tab's "Add Device" button (kept in the Clipper's copper accent). The Show Dismissed toggle stays in the Clipper header.

## [0.3.0] - 2026-06-06

### Added

- HAIR Clipper tab. A third panel tab for building virtual remotes by pasting Pronto hex codes, for when you have a code from a converter, a datasheet, or an ESPHome log but no live capture. Create a named remote, then add a signal per button by pasting its Pronto code. The Create Signal dialog validates the code live (a green/red check, the detected carrier frequency, the burst pair count, an S/L diamond preview, and specific error messages that tell you what to fix) and Enter creates the signal once it validates. Pasted signals are first-class peers of sniffed ones: Test, Trigger, Assign, and Promote all work identically.
- Signal aliases. Give any signal a nickname by clicking its S/L diamonds and typing. The alias ("alias" in copper, the name in the diamond blue) replaces the diamonds until you clear it, and an alias never claims to be a command, so the same signal can still become differently-named commands across devices. Available in both the Sniffer and Clipper.
- Two add-command paths on every HAIR device card. The device detail footer now offers "+ Sniffed Signal" and "+ Clipped Signal", jumping to the Sniffer or Clipper so you can add a command by capturing or by pasting.
- The Sniffer signal rows now show each signal's captured carrier frequency (e.g. 38 kHz), matching the Clipper signal rows.
- A clipped remote with no signals can be deleted directly from the Clipper tab (a remote that has signals is removed when its last signal is deleted).

### Changed

- Assigning a signal now keeps it. Previously, assigning a signal to a device consumed it and removed it from the Sniffer or Clipper. Now the signal is copied into the device and stays put, so one signal can be assigned to several devices or as several commands. Only Delete, Dismiss, and Clear All remove a signal, and there is no duplicate guard: assigning the same signal more than once is allowed.
- Clipped (manual) remotes are never auto-evicted. The buffer eviction that ages out old, low-activity sniffed signals now skips manual remotes entirely, so anything you build in Clipper is permanent until you delete it.
- The HAIR Device badge now matches the Promote badge in size and uses uppercase, and the Promote badge moved to a more vivid teal so it reads distinctly from the green.
- Each tab's remote names and cards carry their own accent. Sniffer remote names lead with the blue radio icon and their cards have a subtle blue stroke; Clipper remotes lead with the copper paperclip and a muted copper stroke. The two tabs read as a consistent family while keeping their own identity.
- Remote card titles collapse to a single line (name, counts, and the Promote or HAIR Device badge inline), and the remote name is now edited inline on hover, the same way aliases are, with no pencil icon.
- Header and per-card counts read singular at one ("1 remote", "1 signal", "1 hit").

### Fixed

- The row hover highlight no longer escapes the rounded corners of a card on either tab.

## [0.2.1] - 2026-06-04

### Fixed

- Sniffer would go silent for previously-seen remotes after a specific sequence of dismiss and assign actions, with no UI indication that anything was being dropped. Root cause was an orphaned entry in the persistent dismiss set that survived HA restarts and HACS reinstalls (the device record was removed when the last signal was assigned or deleted, but its fingerprint stayed in the dismiss list). Signals from affected remotes now reach the Sniffer again automatically on the next HA restart after upgrade thanks to a self-heal pass at load time. Reported by @KimmoJ (GH #9) and follow-up by @roblamoreaux.
- Buffer eviction's second pass could independently produce the same orphan when a dismissed device with a low hit count was evicted to make room for new signals. The eviction now skips dismissed devices in both passes.

### Changed

- "Clear All" in the Sniffer now also clears the dismiss list, matching the user mental model of "clear all means clear all." Previously the dismiss list survived Clear All, which contributed to silent orphan accumulation. Users who hit the orphan bug above can use Clear All as an alternative recovery route if they prefer not to wait for the self-heal on restart.
- The Sniffer's Clear All button has moved from the top toolbar to a position below the device list. The Show Dismissed toggle stays in the top toolbar. The relocation pairs visually with the new "clear everything including the dismiss list" semantic and adds a small scroll-past-it speed bump before the destructive action.
- In the Show Dismissed view, the Assign / Test / Trigger buttons on individual signals are now disabled until the remote is restored. Delete stays enabled so users can still clean up unwanted entries. Disabled buttons show a "Restore this remote first" tooltip on hover.

## [0.2.0] - 2026-06-03

### Added

- Native `InfraredReceiverEntity` support (HA 2026.6+). HAIR now subscribes to native receiver entities via `infrared.async_subscribe_receiver()` when available, enabling hardware-agnostic signal capture from any integration that implements the receiver entity. Falls back to the legacy ESPHome event bus bridge on HA 2026.4-2026.5 automatically.
- `NativeCaptureProvider` for capture sessions using native receiver entities. Discovered alongside ESPHome and Broadlink providers in the capture provider list.
- `raw_to_pronto()` encoder function in `ir_command.py` for converting raw signed microsecond timings to Pronto hex strings.
- Native receiver discovery in config flow hardware summary.
- `hair/receivers` WebSocket endpoint for frontend receiver entity listing.
- Receiver section in the Devices tab showing discovered native receiver entities.
- `excludeEntityIds` property on `ir-emitter-picker` to prevent receiver entities from appearing in emitter dropdowns.
- Drag-to-reorder for commands inside a device, backed by `hair/device/reorder-commands` and persisted across reloads.
- NATIVE / BRIDGE badges on receiver and proxy cards so the receive-path migration state is visible at a glance.
- Runtime bridge detection: HAIR listens for legacy `esphome.remote_received` events even in native mode and tags the corresponding hardware so users see which devices still rely on the YAML bridge.
- Device duplicate via `hair/device/duplicate`. Clones a device with all its commands, action mappings, and emitter assignments preserved in one click. Triggers stay attached to the original.
- Sniffer Test emitter picker. Replaces the silent "first emitter on first HAIR device" fallback with an explicit Send from dialog that broadcasts to every picked emitter at once and remembers the choice for the session.
- Card-level duplicate and delete corner actions on every device card so users can clone or remove a device without opening the detail view.
- Quiet blue glow on the Sniffer "Show Dismissed" button when previously hidden remotes are still firing, plus a persistent dot indicator until you click through. Surfaces dismissed-remote activity without re-exposing the signals in the live feed.
- "Show Dismissed" button tooltip reworded to "Restore previously hidden remotes" for clarity.
- Navigation button at the top of the HAIR panel on mobile viewports. Lets phone and tablet users return to the HA sidebar without relying on the edge-swipe gesture. Hidden on desktop.
- `EVENT_DISMISS_ACTIVITY` bus event fired (rate-limited) when a signal arrives from a remote in the dismiss set. Drives the Show Dismissed glow and dot.

### Changed

- Signal monitor refactored with dual-path architecture: native receiver API (primary) with legacy event bus fallback. Shared processing pipeline ensures consistent fingerprinting regardless of receive path.
- Event parser extended with `timings_to_raw()`, `parse_received_signal()`, and `is_native_repeat()` static methods for native `InfraredReceivedSignal` handling.
- Native Timing signals are converted to Pronto hex at the entry point, maintaining fingerprint consistency with the legacy path.
- Capture provider timeout handling improved for Python 3.10 compatibility.
- Panel JS bundle is now read off the event loop during integration startup, silencing HA's blocking-call warning.
- Trigger card trash icon visual style aligned with the device card trash icon for consistency.
- Sniffer signal row mobile layout: on viewports under 768 px, action buttons now sit on a dedicated row below the diamonds and meta instead of floating in the vertical middle of the row. Desktop layout unchanged.

### Fixed

- Missing Device name field in the Assign-to-New-Device dialog on HA 2026.5+. The dialog still used `ha-textfield`, which the same regression silenced for Add Device in v0.1.2 but was missed here. Replaced with a native input element so the field renders on all supported HA versions.
- HAIR Device badge in the Sniffer rendered taller than the Promote badge because the mixed-case text content produced a taller line-box than the uppercase Promote. Added explicit `display: inline-flex; line-height: 1.4` to bound the badge height so both badges read as the same visual weight.

## [0.1.2] - 2026-05-17

### Fixed

- Add "Add Device" button to the tab bar, visible in all states including the zero-device onboarding flow. Previously there was no way to add a device when hardware was detected but no HAIR devices existed yet.
- Fix missing Name field in the Add Device dialog on HA 2026.5+ (`ha-textfield` component no longer renders). Replaced with a native input element.
- Always show the HAIR Devices section header even when no devices exist, with an empty-state hint message.
- Remove redundant floating action button from bottom-right corner.

## [0.1.1] - 2026-05-16

### Fixed

- Fix TX failure on HA 2026.5+ ("Timing object cannot be interpreted as an integer"). The upstream `infrared-protocols` library removed the `Timing` dataclass in v2.0.0, changing `get_raw_timings()` from `list[Timing]` to `list[int]` with signed microseconds. HAIR's `ProntoCommand` and `RawTimingsCommand` adapters now return flat signed integers, compatible with both HA 2026.4 and 2026.5+.
- Add error logging to the send command WebSocket handler. Previously, TX errors were returned to the frontend but not logged in HA logs, making diagnosis difficult.

## [0.1.0] - 2026-05-15

### Added

- Config flow with hardware auto-detection (IR emitters and capture providers)
- Options flow for capture timeout and default repeat count
- Device CRUD via WebSocket API (12 commands under `hair/` prefix)
- Signal Sniffer with real-time IR signal monitoring and device grouping
- Pronto hex fingerprinting with S/L pulse-duration pattern analysis
- Per-signal hit counts, last-seen timestamps, and active indicators
- Inline device rename and promote-to-HAIR-device workflow in Sniffer
- Device-level dismiss/restore for noise filtering
- IR command capture orchestrator with asyncio-based resource locking
- Capture provider abstraction with ESPHome, Broadlink, and Mock implementations
- Multi-emitter TX support (broadcast to multiple IR emitters per device)
- Command template system with device-type-aware dropdown picker
- Action mapping system with popover UI for binding commands to entity features
- Entity platforms: `remote`, `media_player`, `climate`, `fan`, `light`, `switch`, `cover`, `button`
- Device manager with storage-backed persistence
- Admin panel (LitElement/TypeScript frontend) at `/hair` sidebar URL
- Branded header banner on admin panel
- Add Device dialog with name, type, and emitter picker
- Device detail view with inline expand, editable metadata, hardware cards, and command list
- Assign Signal dialog with template command picker and existing/new device modes
- Promote dialog for converting sniffer devices to managed HAIR devices
- HACS compatibility and CI workflow with HACS validation
- Unit test suite (383 tests) covering all backend modules
