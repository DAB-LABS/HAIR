"""Update Closet Wig writes renamed buttons back into the wig (GH #375).

A Device made from a wig, with a button renamed, used to come back from
Update Closet Wig refused as "nothing changed": the save plan saw the
rename, but the dialog never sent it. The dialog now sends each ticked
rename as ``attest: {claims: [], renames: [...]}``, the shape the
Perfect Fit dialog already uses, and the server writes the names.

What must hold, because names sit outside every digest: the wig keeps
its ``wig_id``, every row digest, and every signed bundle still
verifies. A signed bundle keeps the name the row had when it was
claimed (``alias_at_claim``); that is the field's purpose.

The codes are made-up NEC frames, not from any real remote.
"""
from __future__ import annotations

import base64
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hair.const import DOMAIN
from custom_components.hair.fitting_signing import verify_fitting
from custom_components.hair.websocket_api import ws_wig_make_device, ws_wigs_save
from custom_components.hair.wig_claims import append_claims, signal_row_digest
from custom_components.hair.wig_format import (
    ClaimsBundle,
    RowClaim,
    Wig,
    WigSignal,
    parse_wig,
    serialize_wig,
)
from custom_components.hair.wig_save import build_save_plan
from custom_components.hair.wig_store import load_wig

FILE = "made-up-lamp.wig.json"


def _nec_pronto(address: int, command: int) -> str:
    """A plain NEC frame in Pronto hex, 38 kHz."""
    unit = 26.3

    def ticks(us: float) -> int:
        return round(us / unit)

    words = [ticks(9000), ticks(4500)]
    for byte in (address, address ^ 0xFF, command, command ^ 0xFF):
        for bit in range(8):
            words += [ticks(560), ticks(1690) if (byte >> bit) & 1 else ticks(560)]
    words += [ticks(560), 0]
    body = " ".join(f"{w:04x}" for w in words)
    return f"0000 006d {len(words) // 2:04x} 0000 {body}"


def _signing_key() -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    raw = Ed25519PrivateKey.generate().private_bytes(
        Encoding.Raw, PrivateFormat.Raw, NoEncryption()
    )
    return base64.b64encode(raw).decode("ascii")


def _write_wig(wigs_dir, *, signed: bool, first_alias: str = "Signal 1") -> Wig:
    signals = [
        WigSignal(
            alias=first_alias if i == 1 else f"Signal {i}",
            pronto=_nec_pronto(0x5A, 0x20 + i),
        )
        for i in (1, 2, 3)
    ]
    parsed = parse_wig(serialize_wig(Wig(name="Made-up Lamp", signals=signals, kind="light")))
    assert parsed.wig is not None, parsed.errors
    wig = parsed.wig
    if signed:
        append_claims(
            wig,
            ClaimsBundle(
                wig_id=wig.wig_id,
                handle="tester",
                rows=[
                    RowClaim(
                        alias_at_claim=s.alias,
                        digest=signal_row_digest(s),
                        verdict="works",
                    )
                    for s in wig.signals
                ],
            ),
            _signing_key(),
        )
    (wigs_dir / FILE).write_text(serialize_wig(wig), encoding="utf-8")
    return wig


@pytest.fixture
def bench(fake_hass, tmp_path):
    wigs_dir = tmp_path / "hair" / "wigs"
    wigs_dir.mkdir(parents=True)
    devices: dict = {}

    async def _create(device):
        devices[device.id] = device
        return device

    manager = MagicMock()
    manager.async_create_device = AsyncMock(side_effect=_create)
    manager.async_update_device = AsyncMock()
    manager._auto_map_command = MagicMock()
    manager.async_get_matrix = AsyncMock(return_value=None)
    manager.get_device = lambda did: devices.get(did)
    store = MagicMock()
    store.get_device = lambda did: devices.get(did)
    fake_hass.config.config_dir = str(tmp_path)
    fake_hass.data[DOMAIN] = {
        "entry-1": {
            "device_manager": manager,
            "fitting_manager": None,
            "store": store,
            "config_entry": MagicMock(entry_id="entry-1"),
        }
    }
    return fake_hass, tmp_path, wigs_dir, devices


async def _device_from_wig(hass, devices):
    connection = MagicMock()
    await ws_wig_make_device(hass, connection, {
        "id": 1,
        "type": "hair/wigs/make-device",
        "filename": FILE,
        "name": "Made-up Lamp",
        "device_type": "light",
        "emitter_entity_ids": ["infrared.made_up_blaster"],
    })
    connection.send_error.assert_not_called()
    return next(iter(devices.values()))


def _dialog_payload(device, wig, renames=None) -> dict:
    """What ir-save-update-dialog.ts sends on matching content: the
    device, every metadata field prefilled from the wig, and the ticked
    renames when there are any."""
    msg = {"id": 2, "type": "hair/wigs/save", "device_id": device.id, "name": wig.name}
    if renames:
        msg["attest"] = {"claims": [], "renames": renames}
    return msg


def _proposals(plan, keep=None) -> list[dict]:
    """The dialog's renameProposals over the plan's renamed flat rows."""
    return [
        {"digest": r.digest, "alias_at_claim": r.wig_alias, "alias": r.alias}
        for r in plan.rows
        if r.renamed and r.section is None and (keep is None or r.alias in keep)
    ]


async def _save(hass, msg):
    connection = MagicMock()
    await ws_wigs_save(hass, connection, msg)
    return connection


@pytest.mark.asyncio
async def test_a_renamed_button_reaches_the_wig(bench):
    hass, tmp_path, wigs_dir, devices = bench
    wig = _write_wig(wigs_dir, signed=False)
    device = await _device_from_wig(hass, devices)
    device.commands[0].name = "On"
    device.commands[1].name = "Off"

    plan = build_save_plan(device, source_wig=load_wig(str(tmp_path), FILE), source_filename=FILE)
    assert plan.variant == "update"
    renames = _proposals(plan)
    assert [(r["alias_at_claim"], r["alias"]) for r in renames] == [
        ("Signal 1", "On"),
        ("Signal 2", "Off"),
    ]

    connection = await _save(hass, _dialog_payload(device, wig, renames))
    connection.send_error.assert_not_called()
    result = connection.send_result.call_args.args[1]
    assert result["stale_renames"] == []
    after = load_wig(str(tmp_path), FILE)
    assert [s.alias for s in after.signals] == ["On", "Off", "Signal 3"]


@pytest.mark.asyncio
async def test_a_rename_keeps_the_wig_id_the_digests_and_the_signature(bench):
    hass, tmp_path, wigs_dir, devices = bench
    _write_wig(wigs_dir, signed=True)
    before = load_wig(str(tmp_path), FILE)
    digests = [signal_row_digest(s) for s in before.signals]
    raw_before = json.loads((wigs_dir / FILE).read_text(encoding="utf-8"))
    assert [verify_fitting(f) for f in raw_before["fittings"]] == ["valid"]

    device = await _device_from_wig(hass, devices)
    device.commands[0].name = "On"
    plan = build_save_plan(device, source_wig=before, source_filename=FILE)
    connection = await _save(hass, _dialog_payload(device, before, _proposals(plan)))
    connection.send_error.assert_not_called()

    after = load_wig(str(tmp_path), FILE)
    raw_after = json.loads((wigs_dir / FILE).read_text(encoding="utf-8"))
    assert after.signals[0].alias == "On"
    assert after.wig_id == before.wig_id
    assert [signal_row_digest(s) for s in after.signals] == digests
    # The bundle is the same bytes, so it still verifies, and it still
    # says what the row was called when it was claimed.
    assert raw_after["fittings"] == raw_before["fittings"]
    assert [verify_fitting(f) for f in raw_after["fittings"]] == ["valid"]
    assert raw_after["fittings"][0]["rows"][0]["alias_at_claim"] == "Signal 1"


@pytest.mark.asyncio
async def test_an_unticked_rename_stays_on_the_device_only(bench):
    hass, tmp_path, wigs_dir, devices = bench
    wig = _write_wig(wigs_dir, signed=False)
    device = await _device_from_wig(hass, devices)
    device.commands[0].name = "On"
    device.commands[1].name = "Off"
    plan = build_save_plan(device, source_wig=load_wig(str(tmp_path), FILE), source_filename=FILE)

    connection = await _save(hass, _dialog_payload(device, wig, _proposals(plan, keep={"Off"})))
    connection.send_error.assert_not_called()
    after = load_wig(str(tmp_path), FILE)
    assert [s.alias for s in after.signals] == ["Signal 1", "Off", "Signal 3"]


@pytest.mark.asyncio
async def test_nothing_ticked_and_nothing_else_changed_is_still_refused(bench):
    """The refusal stays honest. The dialog words it with the renamed
    buttons' names when it has some."""
    hass, _tmp_path, wigs_dir, devices = bench
    wig = _write_wig(wigs_dir, signed=False)
    text_before = (wigs_dir / FILE).read_text(encoding="utf-8")
    device = await _device_from_wig(hass, devices)
    device.commands[0].name = "On"

    connection = await _save(hass, _dialog_payload(device, wig))
    assert connection.send_error.call_args.args[1] == "nothing_to_update"
    assert (wigs_dir / FILE).read_text(encoding="utf-8") == text_before


@pytest.mark.asyncio
async def test_a_command_with_no_name_is_not_a_rename(bench):
    """A blank name is exported as a "Command N" stand-in. That is not a
    name anybody chose, so it is never offered over the wig's own."""
    hass, tmp_path, wigs_dir, devices = bench
    _write_wig(wigs_dir, signed=False)
    device = await _device_from_wig(hass, devices)
    device.commands[0].name = "   "
    device.commands[1].name = "Off"

    plan = build_save_plan(device, source_wig=load_wig(str(tmp_path), FILE), source_filename=FILE)
    by_wig = {r.wig_alias: r for r in plan.rows}
    assert by_wig["Signal 1"].alias == "Command 1"
    assert by_wig["Signal 1"].renamed is False
    assert plan.as_dict()["rows"][0]["renamed"] is False
    assert [r.alias for r in plan.rows if r.renamed] == ["Off"]


@pytest.mark.asyncio
async def test_shortening_a_name_longer_than_a_wig_allows_reaches_the_wig(bench):
    """Save as New writes a Device's names at any length. Shortening one
    on the Device and updating must not be refused for the old name."""
    from custom_components.hair.websocket_api import _ATTEST_SCHEMA

    hass, tmp_path, wigs_dir, devices = bench
    long_name = "Lamp " + "x" * 235
    wig = _write_wig(wigs_dir, signed=False, first_alias=long_name)
    device = await _device_from_wig(hass, devices)
    assert device.commands[0].name == long_name
    device.commands[0].name = "Lamp On"

    plan = build_save_plan(device, source_wig=load_wig(str(tmp_path), FILE), source_filename=FILE)
    renames = _proposals(plan)
    assert [(len(r["alias_at_claim"]), r["alias"]) for r in renames] == [(240, "Lamp On")]
    msg = _dialog_payload(device, wig, renames)
    _ATTEST_SCHEMA(msg["attest"])

    connection = await _save(hass, msg)
    connection.send_error.assert_not_called()
    after = load_wig(str(tmp_path), FILE)
    assert [s.alias for s in after.signals] == ["Lamp On", "Signal 2", "Signal 3"]
