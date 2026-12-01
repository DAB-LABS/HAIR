# What 1.x promises

HAIR follows [semantic versioning](https://semver.org/) from 1.0.0 on. This page says what that means in practice: what stays put across every 1.x release, and what may change without notice.

Patch releases (1.0.1) fix things. Minor releases (1.1.0) add things. Anything on the list below that has to change in a way that breaks a setup waits for 2.0, and the release before it says so in its notes.

## Kept for all of 1.x

**Entities.** The unique ids and entity ids of entities HAIR has already created do not change. An entity platform may gain features; none is taken away.

**Events and device triggers.** What your automations listen to keeps its names and its data fields: the `ir_command_received` event type of trigger event entities, the `hair_trigger_fired` and `hair_state_heard` events, and HAIR's device triggers. A Remote's "Last pressed" entity names its event types after the buttons, so renaming a button renames its type; that is how it is meant to work, and the `trigger_id` in the event data is what survives a rename. New fields may be added to event data; existing ones are not renamed or removed.

**A trigger's Button entity.** Every trigger has one, and these stay as they are:

| Item | Value |
|---|---|
| Entity | platform `event`, on the trigger's device (its Remote, or HAIR Triggers) |
| Name | "{button} - Button", from the translation key `button` |
| Unique id | `hair_trigger_<trigger id>_button` |
| Device class | `button` |
| Event types | `single_press` (shown as Pressed), `long_press_start` (Held), `long_press_end` (Released) |

The icons (a pressing hand for the Button, signal bars for the Signal) come from HAIR's `icons.json` and are not part of this promise; you can set your own on either entity.

Its event data, which is also the entity's state attributes after each event:

| Field | Meaning | On |
|---|---|---|
| `trigger_id` | the button's trigger id; survives a rename | all three |
| `button` | the button's name | all three |
| `remote_id` | the Remote's id, or null in HAIR Triggers | all three |
| `remote_name` | the Remote's name, or the HAIR Triggers drawer's | all three |
| `receiver_entity_id` | the receiver that heard the press first | all three |
| `receiver_area_id` | that receiver's area id, or null | all three |
| `receiver_area_name` | that receiver's area name, or null | all three |
| `duration_s` | seconds the code was on the air, one decimal | Pressed, Released |
| `heard_live` | true if the hold was heard while it lasted, false if only at the release | Released |

A trigger's Signal entity, the one every trigger had before the Button entity, keeps its unique id, entity id, its `ir_command_received` event type and every field. Only its display name changed, to "{button} - Signal", with its event shown as Heard; a name you set yourself is kept.

**Wig files.** Every 1.x release reads every wig format HAIR has written, `hair-wig/1` through `hair-wig/5`, and a wig HAIR exports is readable by every later 1.x release. A later 1.x may add a format version for a new kind of content, as `hair-wig/4` did for extra lattices and `hair-wig/5` did for radio codes. It still reads every earlier one, and HAIR keeps writing the lowest version a file's content needs, so a plain wig stays readable by older installs. The format itself is documented in [The wig format](wig-format.md).

**Stored data.** HAIR's storage migrates forward on update, from any earlier version. Moving back to an older version after an update is not supported.

**Home Assistant version.** `hacs.json` names the oldest Home Assistant release HAIR supports. It moves forward as Home Assistant retires the APIs HAIR uses, and the release notes say so one release ahead.

**Contracts with other integrations.** The `capture_switch` declaration for windowed receivers ([Receivers](receivers.md)) and the pluckable registry format ([Making your integration pluckable](making-your-integration-pluckable.md)) stay as documented.

## Not promised

These are internal and may change in any release:

- The panel's websocket commands (`hair/*`). They exist for the panel and nothing else.
- The Candy Drawer's text layout and its feed. It is a live console for reading and pasting into an issue, not an interface to build on.
- Diagnostics output, log messages and their wording.
- Module layout, internal names, test fixtures, and anything under `custom_components/hair/` that is not described above.
- Panel layout, wording and translations.

## If something on the list breaks

That is a bug. Please [open an issue](https://github.com/DAB-LABS/HAIR/issues) with the version you updated from and to.
