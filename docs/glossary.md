# HAIR glossary

HAIR uses a barbershop vocabulary for its own features and the ordinary
Home Assistant vocabulary for everything else. This page defines both, so you
can read the rest of the docs, the panel, and the release notes without
guessing.

Terms are grouped rather than alphabetized, because most of them only make
sense next to their neighbors. Words in capitals (USE, PIN, LAST HEARD) are
written the way the panel shows them.

---

## The kinds of IR and RF hardware

**Blaster.** *Half duplex.* A device that transmits infrared, radio frequency, or both. Most blasters
can also learn a code when you ask them to, one at a time, and then they go
back to transmitting. Learning is a mode they enter, not something they are
always doing. Examples: Broadlink RM series, Tuya and Zigbee IR pucks, an
infrared LED on an ESPHome board.

**Transceiver.** *Full duplex.* A device that transmits and listens at the
same time, continuously, without being asked. This is what an automation
needs, because nobody is around to put a device into learning mode at the
moment somebody presses a remote. Examples: an ESPHome board carrying both a
receiver module and an emitter LED, SMLIGHT Ultima.

**Receiver.** A device that only listens. Less common on its own, and the word
Home Assistant's infrared platform uses for the listening half of any setup.
The Devices tab lists yours under Receivers.

**Capture device.** A receiver that hears only while a capture window is
open, for a few seconds at a time, such as a Broadlink with BroadSniff
installed. Any integration can make its receiver one (see
[Receivers](receivers.md)). The Devices tab marks it
RX-CAPTURE: click the chip to listen, or its arrow to choose which switch
opens the window.

**Half duplex and full duplex.** Borrowed from radio, and the precise way to
say the above. Half duplex means the device can send or receive, but only one
at a time, and on an IR blaster it only receives when told to. Full duplex
means both at once, always.

This matters because the difference between a blaster and a transceiver is not
what parts are inside the box. Strictly, a blaster contains a transmitter and
a receiver too, so it is a transceiver by the dictionary. What separates them
is whether those parts work at the same time. A transceiver in the sense used
here has two independent pieces of hardware, a receiver module on one pin and
an emitter LED on another, so neither has to wait for the other. A device where
listening is a mode it enters cannot do that, and no software can change it.

The practical consequence: **capture is a setup-time tool, listening is a
runtime one.** A blaster can feed the Sniffer perfectly well when you arm it
and press a button. It can never reliably fire a trigger.

**Blasters (Pluckable).** A narrower use of the word, and a section on the
Devices tab. It lists only vendor blasters that HAIR can pull already-learned
codes out of, which today means integrations with Plucker support. Every
pluckable blaster is a blaster; most blasters are not pluckable.

## Home Assistant terms HAIR sits on

**The `infrared` platform.** Home Assistant's own entity platform for infrared,
shipped in 2026.4 for sending and extended in 2026.6 for receiving. HAIR does
not talk to hardware. It uses this platform for everything, which is why any
hardware Home Assistant supports, HAIR supports.

**Emitter.** An entity on the `infrared` platform that can send. HAIR
discovers these automatically and lists them on the Devices tab. A blaster and
a transceiver both give you one.

**Receiver entity.** An entity on the `infrared` platform that can hear. HAIR
subscribes to every one it finds, including ones that appear after startup.
Only a transceiver or a dedicated receiver gives you one that is useful for
triggers.

**Proxy.** A device that forwards infrared between Home Assistant and hardware
that is not directly reachable.

**Entity.** The thing HAIR creates for you: a button, a media player, a
climate control, a switch, a light, a fan, a cover, a remote, or an event. It
lives in Home Assistant like any other entity, on dashboards and in
automations.

## The panel

**Sniffer.** Where signals land when a receiver hears them. Point a remote at
your receiver, press a button, and it appears here. Signals are grouped by
which remote they seem to have come from.

**Clipper.** Build a remote by pasting codes one at a time, IR or RF,
through one Add Signal window, for when you have codes but no way to capture
them live. Also where a remote built from your installed code library lands.

**Plucker.** Pull codes that already live inside a vendor blaster into HAIR,
without re-learning each one at a receiver. Nothing is broadcast over the air
during a pluck.

**Plucker ghost.** A faded tile on the Plucker tab, the Add tile's look, for
something that could still be plucked. A store ghost is one appliance in a
learned-code store: click it and it becomes a remote at the top of the list. A
blaster that pulls codes by name has its own ghost: click it, type the
appliance and a command, and its first code makes the remote. A ghost with no
plus can't be plucked and says why. Delete a plucked remote and its ghost comes
back.

**Closet.** Your shelf of portable code sets. Holds both the code library that
ships with Home Assistant's infrared library and your own files, organized by
brand.

**Listen row.** In the Sniffer, one chip per capture device. Gold means it is
ready and green means it is listening; a click starts or stops it. The chip
drains over the window and glows each time a code is heard.

**Mirror.** A log of every IR and RF command Home Assistant sends,
whether anything heard it or not, and of every button on a Remote or in HAIR
Triggers that your house has heard. Useful for working out whether a send
actually went out and through which emitter or transmitter. It is also a way
to get codes into HAIR: press a button in a vendor app, and if a receiver
hears it, the code lands here.

**Candy Drawer.** The button at the top right of the Mirror. It opens a black
window of its own (a dialog over the panel where a separate window cannot
open) that prints every IR and RF frame your receivers hear and every
send HAIR makes, as it happens. Five presses are five blocks. Each block shows
the decode or band, the code and the raw timings, and says whether HAIR
already knows the code (`known`, with what holds it) or not (`new`). HAIR's
own sends coming back are marked as echoes. Chips filter by direction, by IR
or RF, and by Known or Unknown. The Static chip shows radio hiss and frames
that never repeated; it starts off, and it's there for when a remote isn't
being picked up. Nothing is saved, and closing the drawer clears it. Copy all
copies what's shown, ready to paste into an issue.

**Devices tab.** Two sections. DEVICES holds the things HAIR sends codes to,
plus your Emitters, Receivers, Proxies, and pluckable Blasters. REMOTES holds
the handsets HAIR recognizes, with HAIR Triggers as the first card.

## Objects

**Signal.** One captured or pasted IR or RF code, before it belongs to
anything. Signals live in the catalog tabs.

**Command.** A signal that belongs to a Device and has a name. Commands are
what your entities actually fire.

**Device.** A HAIR Device: a named thing with a type, a set of commands, and
one or more emitters to send through. Making one creates the Home Assistant
entities. When this page says Device with a capital D, it means one of these.

**Remote.** A handset HAIR recognizes. A Remote holds triggers rather than
commands: press a button on the handset and its trigger fires. Each Remote is
its own device in Home Assistant, so its buttons show up by name in the
automation editor.

**Last pressed.** The event entity every named Remote has, whose event types
are its buttons by name. It fires whenever one of the Remote's triggers fires,
so one automation can react to "Last pressed: Power" or to any button. A
renamed button's event type follows the new name. HAIR Triggers has none.

**Remote state.** The entity a Remote gets once you give it a type (media
player, fan, light, switch or screen). It is named as the remote and follows
the Remote's own handset presses through its mapped buttons; its controls
change only its own state and never send IR. It is separate from the Device's
state, which follows what HAIR sends, and the two are never synced.

**HAIR Triggers.** The built-in, catch-all Remote that has always been there.
Any trigger you do not give to a named Remote lives here, and it is the only
Remote whose triggers can be scoped to particular receivers.

**Gone.** A grey dashed chip on a Remote, or on a HAIR Triggers row, for a
receiver it listens through that Home Assistant no longer has (a swapped
board, a proxy re-created on an upgrade). The x removes it. A receiver that was
only renamed is followed and never shows as gone. Removing the last one asks
first, because a Remote with no receivers listens through every receiver.

**Add tile.** The dashed tile at the end of each grid on the Devices tab. Click
it to start a Device or Remote from scratch, or drop a code file on it (a wig,
a SmartIR file, a Flipper `.ir`, a LIRC conf, a Girr export) so the add dialog
opens already filled in.

**USE.** The button on any set of codes, in the Sniffer, Clipper, Plucker, or
Closet, that turns them into a Device or a Remote. It asks which one you want.
A count dot on the button says how many you have already made from that set.

**Make a Device / Make a Remote.** The two choices behind USE, and also the two
actions in a Device's or Remote's settings that build the matching other half:
a Device can build the Remote for its own handset, and a Remote the Device its
handset controls. HAIR then offers to pin the two together.

**Grouped signal.** A command on a Device that sends other commands, from any
device, in order, with a delay before each one. Added with **+ Grouped
Signals** on the Device's page; it gets a button and an action like any other
command.

**Duplicate.** Copy a Device, commands and emitter assignments included, so you
only have to rename the clone.

**Alias.** The name you give a signal. Click the diamonds on a signal row to
set it. Names matter, because recognizable ones get mapped to actions for you.

**File-sourced.** A code that came from a file rather than through a receiver:
a wig, a Clipper paste, a Plucker pull. HAIR compares the shape of the signal
for these, so a Remote or trigger made from a file still hears the real
handset over the air.

## Codes and identity

**Pronto.** The text format HAIR stores every code in. It describes the raw on
and off timings of the signal plus its carrier frequency. A Tuya or Broadlink
base64 code pasted into the Clipper or the editor is converted to Pronto as it
is pasted. A code with a known kind of damage, such as a Broadlink code with
its length written wrong, is not converted on its own: the paste box offers to
correct it, and nothing changes until you accept.

**Carrier frequency.** The rate the infrared LED pulses, usually around 38 kHz.
Most remotes use one of a handful of standard values, and HAIR can snap a
slightly-off capture onto the nearest standard one. A code can also state
that it has no carrier at all, which some equipment expects; HAIR keeps such
a code as it is and sends it only through an emitter that can transmit
without one.

**Fingerprint.** How HAIR tells one button from another without knowing the
protocol. It classifies each pulse as short or long and uses the resulting
pattern as an identity, which survives the small timing differences between
one press and the next.

**Byte hash.** A second, finer identity used alongside the fingerprint. Some
remotes, Sony among them, encode every button with pulses that all classify
the same way, so the fingerprint alone would collapse the whole remote into
one signal. The byte hash separates them.

**Decode.** When HAIR recognizes a signal as a known protocol, it stores that
identity alongside the raw timings and can re-encode a clean version when
sending. The raw capture always stays authoritative.

**Protocol.** The encoding scheme a remote uses. HAIR knows several, including
NEC, Sony, Samsung, Sharp, RC-5, Kaseikyo and others. You do not need HAIR to
know your protocol for it to work, because raw replay works either way.

**NEC / PRONTO pill.** The small toggle on a command row for signals HAIR
decoded. It chooses whether to send a clean protocol-encoded version or replay
the raw capture exactly as heard. Try the other one if a device is fussy.

**LISTEN.** The button in the signal editor that captures a code fresh off the
handset in place of the one you are looking at.

## Sending

**Action mapping.** Explicitly telling HAIR which command drives which entity
feature. A media player only gets volume controls once you have mapped
commands to volume actions. Nothing is assumed, because an assumed control
that does not work is worse than no control.

**Emitter routing.** Which emitters a Device sends through. Give a Device one
emitter for a single room, or several to broadcast everywhere at once. (This is
separate from pinning, which is about Remotes; see Triggers below.)

**Ditto count.** How many repeat frames follow the main one, for protocols
that use them. Some receivers ignore a single frame and want a few. This
applies only to decoded signals that support it.

**Send times.** How many times the whole signal is transmitted, with a gap
between each. Useful for devices that need waking up before they listen, or
that expect two presses. This is separate from ditto count and applies to any
signal.

**Spacing.** The gap between those repeated sends, in milliseconds, measured
from the start of one to the start of the next. It appears in the editor as
soon as send times is above 1, opening on what the code is spaced at today.
Exact on ESPHome and Broadlink emitters; approximate elsewhere, and the
editor says which. Rows saved before it existed keep transmitting as they
always did until they are opened and saved.

**Speed cycle.** A fan button that steps through the speeds, 1, 2, 3 and back
to 1 (some fans pass through off on the way round). Map it to Speed Cycle and
set the number of speeds in the fan's settings, and HAIR presses it as many
times as it takes to reach the speed you pick. HAIR keeps its own count of
presses, so a press the fan misses puts it a step out; turning the fan off and
on lines the count up again.

**Fan direction.** Forward and reverse, for a ceiling fan. A remote with one
reverse button maps it to Direction Toggle; one with a code each way (a
Summer/Winter switch, say) maps Direction Forward and Direction Reverse; one
whose speed buttons carry their direction maps each reverse speed to Speed 1
(Reverse) and so on. The fan card then has a direction control. HAIR sends a
speed in the direction the fan runs, and while it runs a direction change sends
the current speed the other way when that code is mapped.

**Hidden.** A remote in the Sniffer you have put out of the way with the eye
at the bottom-right corner of its row. It keeps a "hidden" badge, comes back
with Show hidden, and the open eye restores it. Hiding is not deleting: a
deleted remote returns the next time a receiver hears it, a hidden one stays
hidden.

**Preset star.** The star on every command row of an air-conditioner Device.
Starred commands become presets on the thermostat card in Home Assistant,
named after the command. It works for learned commands and for states saved
out of the STATE MATRIX card. Presets are local to the device and do not
travel with a wig.

## Radio

**Medium.** Whether a code travels as infrared light or as radio. Every row, trigger and receiver has one, and the panel shows it as a glyph or an `IR` or `RF` badge.

**Band.** The radio carrier a code is shown and identified by, such as 433.92 MHz. A carrier near a common band is moved to it, so one remote heard by two receivers is one band. [Radio remotes](rf.md#bands) has the rule.

**Frame.** One repeat of a radio code. A press sends several, and HAIR files a code once two frames agree.

**Family.** The chip a radio remote is built on, such as EV1527 or PT2262. When HAIR recognizes it, a radio row's protocol pill names it and its tooltip shows the code's fields. A radio code HAIR does not recognize shows no pill.

**Rolling code.** A remote that sends a different code on every press, as most car keys and modern garage doors do. A KeeLoq, Somfy RTS, Security+ 1.0, MC64 or Wistar code is marked as a rolling code, and HAIR never sends a rolling code it heard. HAIR recognizes a KeeLoq, Somfy RTS, Security+ 1.0, MC64 or Wistar button by the part of the code that doesn't change, so its presses can be a trigger; other rolling-code remotes get a new row for each press.

**Sync.** Making HAIR keep a rolling-code remote's counter (Security+ 1.0, Somfy RTS, MC64, Wistar), from the clock with a plus on its Sniffer card, so a recording of an earlier press fires nothing. Syncing isn't a lock. [Radio remotes](rf.md#sync-a-rolling-code-remote) has the steps.

**Capture window.** The time a receiver takes new codes. A capture device hears only inside one. An always-on radio receiver hears known codes all the time and takes new codes only inside one. Opened from the receiver's pill on the Sniffer, or by a Listen in the editor.

**Listening at.** Where a retunable radio receiver, such as a CC1101, listens. It shows on the receiver's pill in the Sniffer, which can change it, and codes the receiver hears are filed at that frequency. A receiver fixed to one frequency shows it and can't be retuned.

**Transmitter.** An entity on the `radio_frequency` platform that can send: the radio word for what infrared calls an emitter. A transmitter declares the frequencies it can send, and HAIR sends a radio code only through one that can send its band.

## Air conditioners

**State matrix.** An AC remote does not send buttons, it sends whole states:
every press carries the mode, fan, swing, and temperature the unit should
switch to. HAIR stores an AC as a lattice of those states, one code per cell,
and the climate entity looks up and sends the matching cell when you change
anything on the thermostat card.

**STATE MATRIX card.** The card on an AC Device's page where you browse the
lattice one branch at a time, see which state was last sent, send any state
directly, or press **+ Command** to save one you use often as a one-tap
command. An AC Remote shows the same card for listening.

**Cell.** One state in the matrix, and the code that sets it. The Power row at
the top of the card holds the off code and, when the file has one, a separate
on code.

**Thinning.** Removing the states your unit does not have, from the pencil on
the STATE MATRIX card. The card calls it trimming, and its summary line says
what the trim cost ("trimmed from 143 to 77"). You can remove a value on an
axis, a whole mode, a whole preset lattice, or the separate on code. Saving
makes a new wig beside the original, which stays in the closet as the undo.
Thinning is for things that do not exist; exclusion on the fitting checklist
is for things you could not make work.

**STATE chip.** The small marker on a command or trigger that was saved out
of the STATE MATRIX card, so you can tell it apart from a learned button.

**Saved state.** A command saved out of the STATE MATRIX card with
**+ Command**. It carries its state, so sending it, including as a preset,
moves the thermostat card.

**LAST HEARD.** On an AC Remote, the row naming the last state the handset
sent, when it arrived, and which receiver heard it. Press the handset and the
mode, fan, swing, and temperature it sent light up on the card and stay marked.

**State heard trigger.** The trigger every AC Remote offers in Home Assistant's
automation editor. It fires on any state the handset sends and hands mode,
fan, swing, and temperature to your automation as data. Browse to one state
and press **+ Trigger** if you want a trigger for exactly that state instead.

## Triggers

**Trigger.** Turning an IR or RF signal into something Home Assistant can
automate on. When a receiver hears the signal, an event entity fires, and your
automation runs. This is how a physical remote button drives your smart home.
Every trigger belongs to a Remote, HAIR Triggers by default.

**Minimum hits.** How many presses within a short window before the trigger
fires, so an accidental single press does not set something off.

**Tap and hold.** A single tap on a handset counts once. Holding an infrared
button steps about three times a second through the trigger, and through a
Device the Remote is pinned to when the pin's **Ignore echoes** is unchecked;
checked, the pin sends about once every two seconds while the button is held.
Holding a radio button counts as one press. A quick double press counts twice
when the remote's own frames mark the second press as new, as NEC, JVC and
RC5/RC6 remotes do.

**Signal and Button.** Every trigger gives its button two entities on the
Remote. The **Signal** ("Power - Signal") is the code as it arrives: its event,
shown as **Heard**, fires the moment the code is heard, with the code, the
protocol and the count. The **Button** ("Power - Button") is the press: Home
Assistant's own button events, shown as **Pressed** for a press that was not
held, **Held** once a button has been down for about half a second, and
**Released** when a held button comes up, with the Remote, the button and the
room. Home Assistant's Button pressed, Button held, Button hold ended and
Button is being held use the Button. A code that is long on its own, like an
air conditioner's, needs four times its own length before it counts as held,
so a handset that sends its message two or three times never reads as a hold.

**Hold receiver.** A second infrared receiver on the same sensor as the main
one, that hands over each repeat of a held button as it arrives. HAIR uses it
only to time held buttons, so Held comes about half a second into a hold for
Samsung, Sony and JVC remotes too, and never counts what it hears as presses.
Most of HAIR's ESPHome configs have one; the stopwatch on its pill in the
Sniffer turns hold timing on and off.

**Held mark.** A small stopwatch and the seconds a button was held, at the end
of a heard row in the Mirror and on the button's code in the Sniffer, when its
latest press was held. The caret at the end of a heard row opens the button's
recent presses.

**Pin / PINNED.** Pin a Remote to a Device and pressing the handset sends the
matching command out that Device's emitters; HAIR works out which button
matches which command. Open the **PIN** row on a Remote's header or the
**PINNED** row on a Device's and tick the other side. One Remote can drive
several Devices and one Device can be driven by several Remotes. If a pairing
ever runs away, HAIR cuts that one pairing for a minute and writes a warning
naming the Remote, the Device, and the command; the handset's triggers keep
firing throughout.

**Track only.** A pin's third choice, in the Device's settings (or the
Remote's, under **Pinned devices**) beside **Send every press** and **Send
every press except Power**. HAIR sends nothing and only moves the Device's
state to match each press, for a device that hears the handset itself.

**Ignore echoes.** A box after a pin's choice in the Device's settings,
or in the Remote's under **Pinned devices**, checked by default. HAIR then ignores a button for about two seconds after
sending it, so the Remote cannot hear the send and repeat it. Unchecked, for a
receiver that cannot hear the Device's emitter, a repeated press is sent at
once. If the receiver hears the emitter after all, a press repeats by itself a
few times before HAIR stops it, and a warning says to check the box again.
Unchecked, a button held for more than a minute is stopped too, and the pin
rests for a minute.

**Echo.** Home Assistant hearing its own transmissions. If your house has both
a blaster and a transceiver, your receivers hear what your emitters send. HAIR
identifies these, routes them to the Mirror, and never lets them fire
triggers or pinned sends, which would otherwise create a feedback loop.

**Not heard.** In the Mirror, a send no receiver caught. Neutral, not an alarm,
since many setups are transmit-only; it is how you spot a dead LED or a
misaimed emitter. The **Not heard** pill and the **Emitters** and **Receivers**
filters narrow the Mirror to what you are chasing.

## Device settings

**Power sensor.** Any Device that plausibly draws current can be pointed at a
sensor that knows whether it is on: a power reading, such as a smart plug's
wattage, or an on/off entity (a binary sensor, switch, input boolean, device
tracker, media player, remote, light, fan or humidifier, such as a TV's network
tracker or the media player its own integration adds). For a power reading, set two
thresholds and the Device counts as off at or below the lower one and on at or
above the higher one; an on/off entity counts as on when it is on or home and
off when it is off or not_home, and a media player also counts as on when it is
idle, playing, paused or buffering and off in standby. Any other state,
unavailable and unknown included, keeps the current state, so a source that
drops off the network never turns the Device off or on. A reading that says on or off overrides what
HAIR assumed from the last command sent, so a device switched off with its
original remote stops claiming to be on. After each HAIR send the sensor waits out a settle time
(20 seconds by default, 180 for a new on/off entity, 0 for none) before it can
overrule the command, so a plug that has not reported the new draw yet cannot
flip the device back. An on/off entity that still disagrees when the settle
time ends wins. A typed Remote that is a media player, fan, light or switch can
have its own power sensor, set in the Remote's settings.

**Confirm off.** For a unit that asks you to confirm before it turns off,
such as a projector: HAIR sends a second command (Off, or any of the Device's
commands) a set time after Off, whenever Home Assistant turns the Device off.
In the Device's Power settings.

**Room sensors.** On a state-matrix climate Device, a temperature sensor, a
humidity sensor, or both, shown live under the thermostat card. Display only.

## The Closet

**Wig.** A portable code set: one JSON file holding one remote's codes, in a
small documented format. See [the wig format](wig-format.md). A wig may carry
no fitting at all, or one that covers some of its rows; it has no suffix and
no badge either way. A wig nobody has finished proving is the normal case for
a shared remote, not a degraded one, and the only earned name is **Perfect
Fit**. A wig carries each button's code and name, not what the button does: a
Device or Remote made from a wig maps its actions from the button names, and
you change them there.

**Codebook.** A code set installed with Home Assistant's core infrared code
library. Codebooks hang in the Closet next to your own wigs and can be used
the same way.

**CLIP.** Turn a Closet entry into a working remote on the Clipper tab, ready
to test before you make anything from it. Clipping the same entry again
updates the existing remote rather than making a second one.

**Save to Closet.** From a Device's detail view, file the Device as a wig.
Three routes: **Save as New** files a fresh wig and leaves the original alone;
**Update Closet Wig** brings the shared file up to date with your Device,
including buttons you renamed;
**Fit This Wig** starts a fitting.

**Origin.** Where a wig's codes came from: captured off real hardware, plucked
from a vendor integration, or converted from another format. It is shown
plainly, because a converted code set has never touched your hardware and may
not work first time.

**Kind.** What the device is, chosen from one short list when a wig is saved
or edited: TV, receiver, air conditioner, fan and so on, with Other for
anything that fits nothing. Brand and model say who made it; kind says what
it is, so two people filing the same sort of remote file it under the same
word. A wig whose file says something not on the list keeps its own word.

**Extra lattice.** A second complete state matrix carried inside a climate
wig beside the main one, in the file's own words, for a preset the remote
offers as a whole mode of its own. The main matrix drives the thermostat;
the extra lattices travel with the wig, covered by the same signature, so
their codes are there to be reached.

**Import funnel.** The drop bar on the Closet, which accepts wig files, SmartIR
JSON, Flipper Zero `.ir` files, LIRC `lircd.conf` files, Girr exports, Logitech
Harmony files, Global Cache code sets, Tasmota IR codes, and irdb CSV files and
turns them into wigs. Anything a conversion cannot handle is written into the
wig's notes with the reason.

**Supersede.** When a file you drop is a newer version of a wig you already
have, HAIR offers to replace the old one instead of filing a duplicate.

**Comb.** The check every arriving wig gets, without hardware: do its codes
agree with each other? It catches a cell that quietly sends its neighbor's
code, a frame too short to register, or a gap in a temperature run. The comb
glyph on a Closet row stays grey until something is checked, glows yellow when
a finding needs a look, and red for the neighbor's-code mix-up.

**Needs attention.** The block above a Device's commands that lists what the
comb found in its wig, one row per code with a plain reason. Every card has one
**Fix** button. Some fixes are ready to accept, some need a press from your
remote, and some ask you to choose between two buttons that share a name.

**Unusual.** The Needs attention card for codes that look odd rather than
wrong, such as a code whose frames are shaped differently from the rest of
the remote. Send the code, and if your device responds, **It Works, Keep It**
records that answer. The button stays off until you have sent that code.
Unusual codes do not hold up a Perfect Fit.

**Repaired.** The chip on a command whose code was fixed from Needs attention.
The fix is saved to your Closet as a repaired copy of the wig; the original
file is never changed.

**Use It Anyway.** When HAIR keeps hearing something other than what it asked
for, this keeps your press as the answer. HAIR remembers the answer, so the
row does not come back.

**Keep Both.** When two buttons share one name or two states share one code
and that is how the remote really works, this keeps both and remembers the
answer.

## Fittings

**Fitting.** The act of proving a wig's codes on real hardware, and the record
it leaves, which travels with the file from then on. You run one from **Save
to Closet**, **Fit This Wig**, and hit **TEST** on each row of the checklist.
A fitting of any size is saved: check the rows you proved and the save reads
**Save Fitting**, check none and it is a plain **Save**. A fitting waits until
the Device's Needs attention block is empty, apart from codes on the Unusual
card.

**Perfect Fit.** A fitting that covers every row: every row of a flat wig
checked, or every dimension of a state-matrix wig, across every lattice it
carries, checked or honestly excluded
("not on my device", "could not make it work"), all by one person in one
fitting. It earns the green tick, the `-perfect-fit` download name, and the
top of the shop's shelf. Two fittings never add up -- somebody else proving
half the wig leaves your checklist starting empty. Only perfect-fit wigs can
graduate into generated Home Assistant integrations.

**Signature.** The proof on a fitting. Your verdicts tie to a key generated on
your own install, not to the name you type, so nobody can edit your results or
fit in your name. Fitting the same wig again later replaces your old
signature.

**Changes with new fitting.** The section of the fitting screen that lists
commands your Device has gained or dropped since the wig was last saved, so
you can review them before you sign.

**Store pluck** -- importing the IR codes another integration has learned and persisted inside Home Assistant, by reading its storage file directly. The store decides the decoder; files are read-only. (v0.10.3)
