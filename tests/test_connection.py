"""Exercise reconnection with a controllable radio (ported from the food scale's tests)."""
import asyncio
import importlib
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

SENT_6_5_CM = bytes.fromhex("2A30303635303B30303030303B30303030534D0A")
LIVE_ZERO = bytes.fromhex("2A30303030303B30303030303B30303030504D0A")


@pytest.fixture
def radio(monkeypatch):
    # Keep these tests usable in HACS's lightweight protocol-test environment.
    def module(name, **attrs):
        m = ModuleType(name)
        m.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, m)
        return m

    package = "_renpho_tape_radio_test"
    module(package, __path__=[str(Path(__file__).resolve().parents[1] / "custom_components/renpho_smart_tape")])
    module("bleak.backends.device", BLEDevice=object)
    connect = AsyncMock()
    module("bleak_retry_connector", BleakClientWithServiceCache=object, establish_connection=connect)
    bt = Mock()
    bt.async_ble_device_from_address.return_value = object()
    module("homeassistant.components", bluetooth=bt)
    module("homeassistant.core", CALLBACK_TYPE=object, HomeAssistant=object, callback=lambda f: f)
    module("homeassistant.exceptions", HomeAssistantError=RuntimeError)
    manager = importlib.import_module(package + ".tape")
    yield manager, bt, connect
    sys.modules.pop(package + ".tape", None)
    sys.modules.pop(package + ".protocol", None)


class Client:
    def __init__(self):
        self.is_connected = True
        self.notifications = {}
        self.on_subscribe = None

    async def start_notify(self, uuid, callback):
        self.notifications[uuid] = callback
        if self.on_subscribe:
            await self.on_subscribe(uuid, callback)

    async def disconnect(self):
        self.is_connected = False
        self.dropped(self)


async def eventually(check):
    async with asyncio.timeout(1):
        while not check():
            await asyncio.sleep(0.002)


def run(radio, scenario):
    manager, bt, connect = radio

    async def simulation():
        loop = asyncio.get_running_loop()
        clients = []
        def factory(*_args, disconnected_callback, **_kwargs):
            client = Client()
            client.dropped = disconnected_callback
            clients.append(client)
            return client
        connect.side_effect = factory
        hass = SimpleNamespace(loop=loop, async_create_background_task=lambda coro, name: loop.create_task(coro, name=name))
        tape = manager.TapeConnection(hass, "tape-address", "tape")
        # Shorten only real production timers, leaving asyncio scheduling and cancellation intact.
        tape.RETRY_INITIAL = 0.015
        tape.RETRY_MAX = 0.03
        tape.CONNECT_TIMEOUT = 0.07
        tape.SESSION_POLL = 0.02
        try:
            await scenario(tape, clients, factory, manager)
        finally:
            await tape.stop()
    asyncio.run(simulation())


def test_measurement_event_and_garbage_ignored(radio):
    async def scenario(tape, clients, factory, m):
        events = []
        tape.add_event_listener(lambda event: events.append((event.type, event.data)))
        tape.start()
        await eventually(lambda: tape.connected)
        notify = clients[0].notifications[m.NOTIFY_UUID]
        notify(None, LIVE_ZERO)
        notify(None, b"\x01\x02garbage")
        notify(None, SENT_6_5_CM)
        assert tape.state.live_mm == 65.0 and tape.state.measured_mm == 65.0
        assert events == [("measured", {"cm": 6.5, "mode": "length"})]
    run(radio, scenario)


def test_retry_without_changed_advert_and_stale_callbacks(radio):
    async def scenario(tape, clients, factory, m):
        tape.start()
        await eventually(lambda: tape.connected)
        old = clients[0]
        await old.disconnect()
        await eventually(lambda: len(clients) == 2 and tape.connected)
        new = clients[-1]
        new.notifications[m.NOTIFY_UUID](None, SENT_6_5_CM)
        assert tape.state.live_mm == 65.0
        old.dropped(old)
        old.notifications[m.NOTIFY_UUID](None, LIVE_ZERO)
        await asyncio.sleep(0)
        assert tape.connected and tape.state.live_mm == 65.0
    run(radio, scenario)


def test_silent_link_loss_is_noticed_by_the_poll(radio):
    async def scenario(tape, clients, factory, m):
        tape.start()
        await eventually(lambda: tape.connected)
        clients[0].is_connected = False  # no disconnect callback at all
        await eventually(lambda: len(clients) == 2 and tape.connected)
    run(radio, scenario)


@pytest.mark.parametrize("action", ["release", "unload"])
def test_release_and_unload_during_subscribe(radio, action):
    async def scenario(tape, clients, factory, m):
        entered = asyncio.Event()
        resume = asyncio.Event()
        async def pause(uuid, _callback):
            if uuid == m.NOTIFY_UUID:
                entered.set()
                await resume.wait()
        def create(*args, **kwargs):
            client = factory(*args, **kwargs)
            client.on_subscribe = pause
            return client
        radio[2].side_effect = create
        tape.start()
        await entered.wait()
        if action == "release":
            await tape.set_hold(False)
        else:
            await tape.stop()
        resume.set()
        await asyncio.sleep(0.03)
        assert not tape.connected and not clients[0].is_connected
        assert len(clients) == 1
    run(radio, scenario)


def test_hung_connect_retries_and_first_frame_during_subscribe_is_kept(radio):
    async def scenario(tape, clients, factory, m):
        calls = 0
        async def establish(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.Event().wait()
            client = factory(*args, **kwargs)
            async def early(uuid, callback):
                if uuid == m.NOTIFY_UUID:
                    callback(None, SENT_6_5_CM)
            client.on_subscribe = early
            return client
        radio[2].side_effect = establish
        tape.start()
        await eventually(lambda: tape.connected)
        assert tape.state.measured_mm == 65.0
    run(radio, scenario)


def test_failed_attempt_callback_cannot_end_a_successful_internal_retry(radio):
    async def scenario(tape, clients, factory, m):
        def establish(*args, **kwargs):
            failed = factory(*args, **kwargs)
            failed.is_connected = False
            succeeded = factory(*args, **kwargs)
            asyncio.get_running_loop().call_soon(failed.dropped, failed)
            return succeeded
        radio[2].side_effect = establish
        tape.start()
        await eventually(lambda: tape.connected)
        await asyncio.sleep(0.04)
        assert len(clients) == 2 and clients[-1].is_connected
    run(radio, scenario)


def test_missing_device_and_subscription_failure_then_manual_release(radio):
    async def scenario(tape, clients, factory, m):
        bt = radio[1]
        bt.async_ble_device_from_address.side_effect = [None, object(), object()]
        def establish(*args, **kwargs):
            client = factory(*args, **kwargs)
            if len(clients) == 1:
                client.on_subscribe = AsyncMock(side_effect=OSError("radio lost"))
            return client
        radio[2].side_effect = establish
        tape.start()
        await eventually(lambda: tape.connected)
        assert not clients[0].is_connected and len(clients) == 2
        await tape.set_hold(False)
        tape._on_advertisement(None, None)
        await asyncio.sleep(0.04)
        assert not tape.connected and len(clients) == 2
    run(radio, scenario)


def test_retry_connector_can_reuse_the_same_client(radio):
    async def scenario(tape, clients, factory, m):
        def establish(*args, **kwargs):
            client = factory(*args, **kwargs)
            # bleak-retry-connector can reuse the object across attempts. The
            # earlier callback reaches HA after the next link has been made.
            asyncio.get_running_loop().call_soon(client.dropped, client)
            return client
        radio[2].side_effect = establish
        tape.start()
        await eventually(lambda: tape.connected)
        await asyncio.sleep(0.04)
        assert len(clients) == 1 and clients[0].is_connected
    run(radio, scenario)


def test_release_retries_a_still_connected_client_and_reports_persistent_failure(radio):
    async def scenario(tape, clients, factory, m):
        tape.start()
        await eventually(lambda: tape.connected)
        client = clients[0]
        disconnect = client.disconnect
        client.disconnect = AsyncMock(side_effect=OSError("proxy busy"))
        with pytest.raises(RuntimeError, match="release"):
            await tape.set_hold(False)
        assert client.is_connected and client.disconnect.await_count >= 2
        client.disconnect = disconnect
        await tape.set_hold(False)
        assert not client.is_connected and len(clients) == 1
    run(radio, scenario)


def test_default_body_part_files_what_fits_and_flags_the_rest(radio):
    async def scenario(tape, clients, factory, m):
        assignment = sys.modules[m.__package__ + ".assignment"]
        tape.assigner = assignment.Assigner("waist", history=[85.0, 86.0, 85.5])
        tape.person = "person.alex"
        saves, events = [], []
        tape.on_history_change = lambda: saves.append(list(tape.assigner.history))
        tape.add_event_listener(lambda event: events.append(event.data))
        tape.start()
        await eventually(lambda: tape.connected)
        notify = clients[0].notifications[m.NOTIFY_UUID]

        def press(text):
            notify(None, text.encode() + b"\n")  # one frame of the burst is enough
            notify(None, LIVE_ZERO)

        press("*08620;00000;0001SM")  # 86.2 cm: fits
        press("*06210;00000;0001SM")  # 62.1 cm: someone else / another body part
        assert [(e["cm"], e["body_part"], e["person"]) for e in events] == [
            (86.2, "waist", "person.alex"), (62.1, None, None)]
        assert tape.assigner.latest == 86.2 and not tape.last_assigned and len(saves) == 1
        tape.assign_last()  # the "save anyway" button
        assert tape.assigner.latest == 62.1 and tape.last_assigned and len(saves) == 2
        with pytest.raises(RuntimeError):
            tape.assign_last()  # nothing left to assign

        tape.person_away = lambda: True
        press("*08600;00000;0001SM")  # fits, but the person is away
        assert events[-1]["body_part"] is None and tape.assigner.latest == 62.1
    run(radio, scenario)
