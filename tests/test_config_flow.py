"""Which adverts the config flow treats as a tape (adverts from the 2026-12-03 scan)."""
import asyncio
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

    class Options:
        def async_show_form(self, **kwargs):
            return kwargs

        def async_create_entry(self, **kwargs):
            return kwargs

    class Key(str):
        def __new__(cls, key, default=None, description=None):
            k = super().__new__(cls, key)
            k.default, k.description = default, description
            return k

    package = "_renpho_tape_flow_test"
    module(package, __path__=[str(Path(__file__).resolve().parents[1] / "custom_components/renpho_smart_tape")])
    # CI installs only pytest: these doubles record the form's fields and defaults.
    module("voluptuous", Schema=dict, Required=Key, Optional=Key, In=lambda opts: opts)
    module("homeassistant.core", callback=lambda f: f)
    module("homeassistant.helpers")
    module("homeassistant.helpers.selector", **{n: (lambda *a, **k: (a, k)) for n in (
        "EntitySelector", "EntitySelectorConfig", "NumberSelector", "NumberSelectorConfig")},
        NumberSelectorMode=SimpleNamespace(BOX="box"))
    module("homeassistant.components.bluetooth", BluetoothServiceInfoBleak=object, async_discovered_service_info=None)
    module("homeassistant.config_entries", ConfigFlow=Flow, ConfigFlowResult=dict, OptionsFlowWithReload=Options)
    module("homeassistant.const", CONF_ADDRESS="address")
    monkeypatch.delitem(sys.modules, package + ".config_flow", raising=False)
    monkeypatch.delitem(sys.modules, package + ".const", raising=False)
    monkeypatch.delitem(sys.modules, package + ".assignment", raising=False)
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


def options_form(flow, options):
    entry = SimpleNamespace(options=options)
    options_flow = flow.RenphoSmartTapeConfigFlow.async_get_options_flow(entry)
    options_flow.config_entry = entry
    return options_flow, asyncio.run(options_flow.async_step_init())


def test_options_default_to_waist_for_nobody_and_keep_earlier_choices(monkeypatch):
    flow = load(monkeypatch)
    _, form = options_form(flow, {})
    fields = {str(k): k for k in form["data_schema"]}
    assert set(fields) == {"body_part", "person", "tolerance_cm", "circumference_only"}
    assert fields["body_part"].default == "waist" and fields["tolerance_cm"].default == 5.0
    assert fields["circumference_only"].default is False and fields["person"].description is None
    assert {"off", "waist", "hips"} <= set(form["data_schema"][fields["body_part"]])

    options_flow, form = options_form(flow, {"body_part": "hips", "person": "person.alex", "tolerance_cm": 3})
    fields = {str(k): k for k in form["data_schema"]}
    assert fields["body_part"].default == "hips" and fields["tolerance_cm"].default == 3
    assert fields["person"].description == {"suggested_value": "person.alex"}
    saved = asyncio.run(options_flow.async_step_init({"body_part": "off", "tolerance_cm": 5, "circumference_only": False}))
    assert saved["data"]["body_part"] == "off" and "person" not in saved["data"]
