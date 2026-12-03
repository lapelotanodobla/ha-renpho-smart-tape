"""Which adverts the config flow treats as a tape (adverts from the 2026-12-03 scan)."""
import importlib
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace


def load(monkeypatch):
    def module(name, **attrs):
        m = ModuleType(name)
        m.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, m)

    class Flow:
        def __init_subclass__(cls, domain=None):
            pass

    package = "_renpho_tape_flow_test"
    module(package, __path__=[str(Path(__file__).resolve().parents[1] / "custom_components/renpho_smart_tape")])
    module("voluptuous", Schema=dict, Required=lambda key: key, In=lambda opts: opts)
    module("homeassistant.components.bluetooth", BluetoothServiceInfoBleak=object, async_discovered_service_info=None)
    module("homeassistant.config_entries", ConfigFlow=Flow, ConfigFlowResult=dict)
    module("homeassistant.const", CONF_ADDRESS="address")
    monkeypatch.delitem(sys.modules, package + ".config_flow", raising=False)
    monkeypatch.delitem(sys.modules, package + ".const", raising=False)
    return importlib.import_module(package + ".config_flow")


def advert(name=None, mfr=None):
    return SimpleNamespace(name=name, manufacturer_data=mfr or {})


def test_matches_our_tape_by_name_or_by_manufacturer_data(monkeypatch):
    flow = load(monkeypatch)
    ours = {0x1A10: bytes.fromhex("00 08 00 0a 78 66 a5 66 78 4c 01 03")}
    assert flow._is_tape(advert("ES-Tape", ours))
    assert flow._is_tape(advert(None, ours))  # passive proxies never see the name
    assert flow._is_tape(advert("ES_TAPE"))  # the forum's tape


def test_ignores_renpho_scales_and_strangers(monkeypatch):
    flow = load(monkeypatch)
    assert not flow._is_tape(advert("ES-SNG01", {0x1A10: bytes.fromhex("00 0d 00 2a 1f 07")}))  # food scale
    assert not flow._is_tape(advert(None, {0x1A10: bytes.fromhex("00 04 01 02")}))  # bathroom scale
    assert not flow._is_tape(advert("Charge 2", {0x07D0: b"\x00\x08"}))
