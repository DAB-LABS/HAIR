"""A receiver scope that outlives its receiver.

A named Remote hears only through the receivers in its scope, and a
drawer trigger through its own ``receiver_entity_ids``. When a
receiver's entity id goes away, the scope kept the dead id and the
Remote went quiet with nothing to say why. Now:

- **A rename is followed:** the entity registry's update event with an
  ``old_entity_id`` rewrites that id in every Remote's scope and every
  trigger's, and the store is saved once.
- **What can't be followed is named:** the Remote list and the trigger
  list say which ids Home Assistant no longer has, and the panel draws
  them as gone chips, with a line under the row, a warning when every
  receiver is gone, and an x that asks first when it would leave the
  scope empty (which hears through every receiver).
- **Nothing guesses a replacement.** Infrared and radio alike.

No real remote codes: the triggers here carry made-up fingerprints.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hair import websocket_api
from custom_components.hair.models import IRTrigger, TriggerRemote
from custom_components.hair.receiver_scope import (
    follow_receiver_rename,
    receivers_gone,
    register_receiver_rename_follow,
)
from custom_components.hair.storage import HAIRStore
from custom_components.hair.tests.test_storage import _FakeStore
from custom_components.hair.tests.test_websocket_api import (
    _make_connection,
    _wire_triggers,
)

COMPONENT = Path(__file__).parent.parent
FRONTEND = COMPONENT / "frontend"
SRC = FRONTEND / "src"
LOCALES = SRC / "locales"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"

IR_OLD = "infrared.office_receiver"
IR_NEW = "infrared.office_ir_receiver"
RF_OLD = "radio_frequency.bench_433_mhz_receiver"
RF_NEW = "radio_frequency.esp32_cc1101_rf_receiver"
RF_OTHER = "radio_frequency.athom_rf"
EVENT = "entity_registry_updated"


def _trigger(tid: str, *, remote_id: str | None = None, ids=()) -> IRTrigger:
    return IRTrigger(
        id=tid,
        name=tid,
        trigger_remote_id=remote_id,
        signal_fingerprint=f"fp-{tid}",
        receiver_entity_ids=list(ids),
        created_at="2026-11-30T00:00:00",
    )


async def _store(fake_hass, remotes=(), triggers=()):
    store = HAIRStore(fake_hass)
    await store.async_load()
    for remote in remotes:
        store.add_trigger_remote(remote)
    for trigger in triggers:
        store.add_trigger(trigger)
    return store


class _Registry:
    """An entity registry holding just these ids."""

    def __init__(self, *entity_ids: str):
        self.ids = set(entity_ids)

    def async_get(self, entity_id):
        return SimpleNamespace(entity_id=entity_id) if entity_id in self.ids else None


def _registry(*entity_ids: str):
    from homeassistant.helpers import entity_registry as er

    return patch.object(er, "async_get", return_value=_Registry(*entity_ids))


# ---------------------------------------------------------------------------
# Following a rename
# ---------------------------------------------------------------------------


class TestFollowingARename:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("old", "new"), [(IR_OLD, IR_NEW), (RF_OLD, RF_NEW)], ids=["ir", "rf"]
    )
    async def test_a_remotes_scope_follows(self, fake_hass, old, new):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="Bench Plugs", receiver_scope=[old, RF_OTHER])
            store = await _store(fake_hass, [remote])
            assert follow_receiver_rename(store, old, new) is True
            assert store.get_trigger_remote("r1").receiver_scope == [new, RF_OTHER]

    @pytest.mark.asyncio
    async def test_a_drawer_triggers_receivers_follow(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            store = await _store(fake_hass, triggers=[_trigger("t1", ids=[IR_OLD])])
            assert follow_receiver_rename(store, IR_OLD, IR_NEW) is True
            assert store.get_trigger("t1").receiver_entity_ids == [IR_NEW]

    @pytest.mark.asyncio
    async def test_a_scope_that_already_has_the_new_id_keeps_one(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD, RF_OTHER, RF_NEW])
            store = await _store(fake_hass, [remote])
            follow_receiver_rename(store, RF_OLD, RF_NEW)
            assert store.get_trigger_remote("r1").receiver_scope == [RF_NEW, RF_OTHER]

    @pytest.mark.asyncio
    async def test_an_unrelated_rename_changes_nothing(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OTHER])
            store = await _store(fake_hass, [remote], [_trigger("t1", ids=[IR_NEW])])
            assert follow_receiver_rename(store, IR_OLD, "infrared.elsewhere") is False
            assert store.get_trigger_remote("r1").receiver_scope == [RF_OTHER]
            assert store.get_trigger("t1").receiver_entity_ids == [IR_NEW]

    @pytest.mark.asyncio
    async def test_an_unscoped_remote_stays_unscoped(self, fake_hass):
        """Following never adds a receiver: an empty scope hears through
        every receiver, and stays that way."""
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[])
            store = await _store(fake_hass, [remote])
            assert follow_receiver_rename(store, RF_OLD, RF_NEW) is False
            assert store.get_trigger_remote("r1").receiver_scope == []

    def test_no_rename_without_two_ids(self):
        store = MagicMock()
        for old, new in (("", RF_NEW), (RF_OLD, ""), (RF_OLD, RF_OLD)):
            assert follow_receiver_rename(store, old, new) is False
        store.get_all_trigger_remotes.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_followed_scope_fires(self, fake_hass):
        """After the rename the Remote hears through the new id again."""
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD])
            store = await _store(fake_hass, [remote])
            assert remote.matches_receiver(RF_NEW) is False
            follow_receiver_rename(store, RF_OLD, RF_NEW)
            assert store.get_trigger_remote("r1").matches_receiver(RF_NEW) is True


class TestTheRegistryEvent:
    def _listen(self, store):
        hass = MagicMock()
        hass.bus.async_listen = MagicMock(return_value=MagicMock())
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        from homeassistant.helpers import entity_registry as er

        with patch.object(er, "EVENT_ENTITY_REGISTRY_UPDATED", EVENT, create=True):
            unsub = register_receiver_rename_follow(hass, store)
        event_name, handler = hass.bus.async_listen.call_args[0]
        assert event_name == EVENT
        return hass, handler, unsub

    @pytest.mark.asyncio
    async def test_a_rename_is_followed_and_saved_once(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD])
            store = await _store(fake_hass, [remote], [_trigger("t1", ids=[RF_OLD])])
            store.async_save = AsyncMock()
            hass, handler, _unsub = self._listen(store)
            handler(SimpleNamespace(data={
                "action": "update", "entity_id": RF_NEW, "old_entity_id": RF_OLD,
                "changes": {"entity_id": RF_OLD},
            }))
            assert store.get_trigger_remote("r1").receiver_scope == [RF_NEW]
            assert store.get_trigger("t1").receiver_entity_ids == [RF_NEW]
            hass.async_create_task.assert_called_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "data",
        [
            {"action": "update", "entity_id": RF_OLD, "changes": {"name": "x"}},
            {"action": "remove", "entity_id": RF_OLD},
            {"action": "create", "entity_id": RF_NEW},
        ],
        ids=["update-no-rename", "remove", "create"],
    )
    async def test_anything_else_changes_nothing(self, fake_hass, data):
        """A removal isn't followed (there's nothing to follow to): the id
        stays, and shows as gone."""
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD])
            store = await _store(fake_hass, [remote])
            hass, handler, _unsub = self._listen(store)
            handler(SimpleNamespace(data=data))
            assert store.get_trigger_remote("r1").receiver_scope == [RF_OLD]
            hass.async_create_task.assert_not_called()

    def test_setup_registers_it_for_unload(self):
        text = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        assert "entry.async_on_unload(register_receiver_rename_follow(hass, store))" in text


# ---------------------------------------------------------------------------
# Naming what can't be followed
# ---------------------------------------------------------------------------


class TestGone:
    def test_gone_is_what_the_registry_no_longer_has(self):
        with _registry(RF_OTHER, IR_NEW):
            assert receivers_gone(MagicMock(), [RF_OLD, RF_OTHER, IR_OLD]) == [RF_OLD, IR_OLD]

    def test_an_offline_receiver_is_not_gone(self):
        """Offline is a state; the registry still has the entity."""
        with _registry(RF_OTHER):
            assert receivers_gone(MagicMock(), [RF_OTHER]) == []

    def test_an_unreadable_registry_calls_nothing_gone(self):
        from homeassistant.helpers import entity_registry as er

        with patch.object(er, "async_get", side_effect=RuntimeError("no registry")):
            assert receivers_gone(MagicMock(), [RF_OLD]) == []

    def test_an_empty_scope_has_nothing_gone(self):
        assert receivers_gone(MagicMock(), []) == []

    @pytest.mark.asyncio
    async def test_the_remote_list_says_which_are_gone(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remotes = [
                TriggerRemote(id="r1", name="Some gone", receiver_scope=[RF_OLD, RF_OTHER]),
                TriggerRemote(id="r2", name="All gone", receiver_scope=[RF_OLD, IR_OLD]),
                TriggerRemote(id="r3", name="Every receiver", receiver_scope=[]),
            ]
            store = await _store(fake_hass, remotes)
            _wire_triggers(fake_hass, store)
            conn = _make_connection()
            with _registry(RF_OTHER), patch.object(
                websocket_api, "_trigger_remote_ha_device_id", return_value=None
            ):
                await websocket_api.ws_list_trigger_remotes(
                    fake_hass, conn, {"id": 1, "type": "hair/trigger-remotes/list"}
                )
            rows = {r["id"]: r for r in conn.send_result.call_args[0][1]}
            assert rows["r1"]["receiver_scope_gone"] == [RF_OLD]
            assert rows["r2"]["receiver_scope_gone"] == [RF_OLD, IR_OLD]
            assert rows["r3"]["receiver_scope_gone"] == []

    @pytest.mark.asyncio
    async def test_the_trigger_list_says_which_are_gone_for_a_drawer_trigger(self, fake_hass):
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD])
            store = await _store(fake_hass, [remote], [
                _trigger("drawer", ids=[IR_OLD, IR_NEW]),
                _trigger("owned", remote_id="r1", ids=[IR_OLD]),
            ])
            _wire_triggers(fake_hass, store)
            conn = _make_connection()
            with _registry(IR_NEW):
                await websocket_api.ws_get_triggers(
                    fake_hass, conn, {"id": 1, "type": "hair/triggers"}
                )
            rows = {r["id"]: r for r in conn.send_result.call_args[0][1]}
            assert rows["drawer"]["receiver_ids_gone"] == [IR_OLD]
            # A Remote's trigger hears through the Remote's scope, which the
            # Remote list reports.
            assert rows["owned"]["receiver_ids_gone"] == []

    @pytest.mark.asyncio
    async def test_nothing_is_written_by_reading(self, fake_hass):
        """Listing never drops or replaces a gone id: removing one is the
        user's choice."""
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            remote = TriggerRemote(id="r1", name="R", receiver_scope=[RF_OLD])
            store = await _store(fake_hass, [remote])
            store.async_save = AsyncMock()
            _wire_triggers(fake_hass, store)
            with _registry(), patch.object(
                websocket_api, "_trigger_remote_ha_device_id", return_value=None
            ):
                await websocket_api.ws_list_trigger_remotes(
                    fake_hass, _make_connection(), {"id": 1, "type": "hair/trigger-remotes/list"}
                )
            assert store.get_trigger_remote("r1").receiver_scope == [RF_OLD]
            store.async_save.assert_not_awaited()


# ---------------------------------------------------------------------------
# The panel's rules (node)
# ---------------------------------------------------------------------------

DRIVER = r"""
import { goneInScope, goneName, scopeState, withoutReceiver } from "./receiver-scope.js";
const A = "radio_frequency.a", B = "radio_frequency.b", C = "infrared.c";
console.log(JSON.stringify({
    state: {
        every: scopeState([], [A]),
        fine: scopeState([A, B], []),
        fine_undefined: scopeState([A], undefined),
        some: scopeState([A, B, C], [B]),
        all: scopeState([A, C], [C, A]),
        stale_extra: scopeState([A], [B]),
    },
    gone: goneInScope([C, A, B], [B, C]),
    names: [goneName("radio_frequency.bench_433_mhz_receiver"), goneName("odd")],
    remove: {
        one_of_two: withoutReceiver([A, B], A),
        last: withoutReceiver([A], A),
        absent: withoutReceiver([A], B),
        empty: withoutReceiver([], A),
    },
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if not TSC.exists() or shutil.which("node") is None:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("receiverscopejs")
    subprocess.run(
        [
            str(TSC), "src/receiver-scope.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestTheRules:
    def test_where_a_scope_stands(self, run):
        assert run["state"] == {
            "every": "every",
            "fine": "fine",
            "fine_undefined": "fine",
            "some": "some_gone",
            "all": "all_gone",
            "stale_extra": "fine",
        }

    def test_the_gone_ids_keep_the_scopes_order(self, run):
        assert run["gone"] == ["infrared.c", "radio_frequency.b"]

    def test_a_gone_chip_shows_the_id_without_its_domain(self, run):
        assert run["names"] == ["bench_433_mhz_receiver", "odd"]

    def test_removing_the_last_one_widens(self, run):
        assert run["remove"] == {
            "one_of_two": {"next": ["radio_frequency.b"], "widens": False},
            "last": {"next": [], "widens": True},
            "absent": {"next": ["radio_frequency.a"], "widens": False},
            "empty": {"next": [], "widens": False},
        }


# ---------------------------------------------------------------------------
# The panel (source pins)
# ---------------------------------------------------------------------------


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _flat(name: str) -> str:
    return " ".join(_read(name).split())


def _method(text: str, name: str) -> str:
    body = text[text.index(name):]
    return body[: body.index("\n    }\n")]


class TestThePanel:
    def test_every_scope_id_is_drawn(self):
        rows = _method(_read("ir-device-list.ts"), "private _receiverRows(")
        assert "for (const id of remote.receiver_scope) {" in rows
        assert "? { id, name: goneName(id), title: id, on: true, gone: true }" in rows

    def test_a_gone_chip_is_its_own_kind(self):
        group = _flat("ir-header-chip-group.ts")
        assert "row.gone ? this._renderGoneChip(row) : this._renderChip(row)" in group
        gone = _method(_read("ir-header-chip-group.ts"), "private _renderGoneChip(")
        assert 'class="chip gone"' in gone
        assert '<span class="gone-mark" aria-hidden="true"></span>' in gone
        assert 't("hdrchips.gone")' in gone
        assert 'class="gone-x"' in gone
        # It never toggles: only its x does anything.
        assert "_toggleChip" not in gone
        remove = _method(_read("ir-header-chip-group.ts"), "private _removeChip(")
        assert 'new CustomEvent("chip-remove", {' in remove

    def test_the_gone_look_uses_no_new_colour(self):
        styles = _read("ir-header-chip-styles.ts")
        block = styles[styles.index("export const goneChipStyles"):]
        assert "border: 1px dashed ${DULL_VAR} !important;" in block
        assert "#" not in block.replace("#4dabf7", "")

    def test_the_last_x_asks_first(self):
        text = _read("ir-device-list.ts")
        remove = _method(text, "private _onRemoveGoneReceiver(")
        assert "const { next, widens } = withoutReceiver(remote.receiver_scope, id);" in remove
        assert "this._confirmWidenScope = { remote, id };" in remove
        confirm = _method(text, "private _renderWidenScopeConfirm(")
        assert 't("devlist.scope_widen_message")' in confirm
        assert "${this._renderWidenScopeConfirm()}" in text

    def test_the_card_says_every_receiver_when_unscoped(self):
        flat = _flat("ir-device-list.ts")
        assert 'emptyText=${t("hdrchips.every_receiver")}' in flat
        group = _flat("ir-header-chip-group.ts")
        assert "on.length === 0 && !this._expanded && this.emptyText" in group

    def test_the_line_and_the_warning(self):
        text = _read("ir-device-list.ts")
        note = _method(text, "private _renderScopeNote(")
        assert 'if (state !== "some_gone") return nothing;' in note
        assert '"devlist.scope_gone_many" : "devlist.scope_gone_one"' in note
        alert = _method(text, "private _renderScopeAlert(")
        assert '!== "all_gone"' in alert
        assert 'alert-type="warning"' in alert
        assert "${this._renderScopeAlert(remote)}" in text

    def test_drawer_triggers_show_and_remove_gone(self):
        row = _flat("ir-trigger-row.ts")
        assert "const gone = new Set(this.trigger.receiver_ids_gone ?? []);" in row
        assert 'class="scope-chip gone"' in row
        picker = _read("ir-receiver-picker.ts")
        assert "public gone: string[] = [];" in picker
        assert 'class="pchip rx gone"' in picker
        assert ".gone=${this.trigger?.receiver_ids_gone ?? []}" in _flat("ir-trigger-dialog.ts")


class TestTheStrings:
    KEYS = (
        "hdrchips.gone", "hdrchips.gone_title", "hdrchips.remove_from_remote",
        "hdrchips.every_receiver", "devlist.scope_gone_one", "devlist.scope_gone_many",
        "devlist.scope_all_gone", "devlist.scope_widen_title", "devlist.scope_widen_message",
        "devlist.scope_widen_confirm", "picker.remove_receiver",
    )

    @pytest.mark.parametrize("path", sorted(LOCALES.glob("*.json")), ids=lambda p: p.stem)
    def test_every_locale_has_them(self, path):
        strings = json.loads(path.read_text(encoding="utf-8"))
        for key in self.KEYS:
            assert strings.get(key, "").strip(), (path.stem, key)
        assert "{name}" in strings["hdrchips.gone_title"]

    def test_twelve_locales_and_zh_hant_keeps_the_placeholders(self):
        """zh-Hant may be translated: it only has to carry English's placeholders."""
        assert len(list(LOCALES.glob("*.json"))) == 12
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        hant = json.loads((LOCALES / "zh-Hant.json").read_text(encoding="utf-8"))
        for key in self.KEYS:
            assert set(re.findall(r"\{(\w+)\}", hant[key])) == set(
                re.findall(r"\{(\w+)\}", en[key])
            ), key

    def test_the_english(self):
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert en["hdrchips.gone"] == "gone"
        assert en["devlist.scope_widen_message"] == (
            "This Remote will then listen through every receiver."
        )
