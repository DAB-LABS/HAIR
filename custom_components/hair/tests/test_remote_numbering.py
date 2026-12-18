"""A new Sniffer card is named "Remote N", N one more than any in use.

The number is not the count of cards plus one, which after a card is
removed could hand out a number another card still shows (two "Remote
40"s). It comes from the names in use; names people typed are left out
of it.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.hair.models import UnknownDevice
from custom_components.hair.signal_monitor import SignalMonitor, next_remote_label
from custom_components.hair.tests.test_signal_monitor import (
    _make_event,
    _make_hair_store,
    _make_hass,
    _make_signal_store,
    _nec_event,
)


def _cards(*labels):
    return [SimpleNamespace(label=label) for label in labels]


class TestTheNumber:
    def test_one_more_than_the_highest_in_use(self):
        assert next_remote_label(_cards("Remote 1", "Remote 3")) == "Remote 4"

    def test_a_removed_card_frees_no_number_still_shown(self):
        # Remote 2 removed: two cards left, so the old count gave "Remote 3".
        assert next_remote_label(_cards("Remote 1", "Remote 3")) != "Remote 3"

    def test_names_people_typed_are_left_out(self):
        cards = _cards("Doorbell", "Remote 7", "Remote 7b", "My Remote 12")
        assert next_remote_label(cards) == "Remote 8"

    def test_the_first(self):
        assert next_remote_label([]) == "Remote 1"
        assert next_remote_label(_cards("Doorbell", None)) == "Remote 1"


@pytest.mark.asyncio
async def test_a_new_card_after_one_was_removed():
    hass = _make_hass()
    store = _make_signal_store(hass)
    for number in (1, 2, 3):
        store.add_device(UnknownDevice(
            fingerprint=f"made-up-{number}", label=f"Remote {number}", source="sniffed",
        ))
    store.remove_device(store.get_device_by_fingerprint("made-up-2").id)
    monitor = SignalMonitor(hass, store, _make_hair_store())
    await monitor.async_start()
    await monitor._on_ir_event(_make_event(_nec_event("0x1234")))
    labels = sorted(d.label for d in store.get_all_devices())
    assert labels == ["Remote 1", "Remote 3", "Remote 4"]
