"""Connection manager: keeps a GATT connection to the tape whenever it is awake."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .assignment import Assigner
from .protocol import NOTIFY_UUID, TapeEvent, TapeState, parse

_LOGGER = logging.getLogger(__name__)


class TapeConnection:
    """Connects when the tape advertises (it only does so while switched on).

    Readings live in ``state``; listeners are told when anything changes and
    event listeners get the TapeEvents decoded from each frame.
    """

    RETRY_INITIAL = 2.0
    RETRY_MAX = 60.0
    CONNECT_TIMEOUT = 30.0
    IO_TIMEOUT = 8.0
    SESSION_POLL = 15.0

    def __init__(self, hass: HomeAssistant, address: str, name: str) -> None:
        self.hass = hass
        self.address = address
        self.name = name
        self.state = TapeState()
        self.connected = False
        self.hold = True  # False releases the tape for the phone / Renpho app
        self._client: BleakClientWithServiceCache | None = None
        self._closing_client: BleakClientWithServiceCache | None = None
        self._worker: asyncio.Task | None = None
        self._advertised = asyncio.Event()
        self._control_lock = asyncio.Lock()
        self._listeners: list[CALLBACK_TYPE] = []
        self._event_listeners: list[Callable[[TapeEvent], None]] = []
        self._unsub_adv: CALLBACK_TYPE | None = None
        self._services_logged = False
        # Default body part (None: off). on_history_change persists the assigner's history.
        self.assigner: Assigner | None = None
        self.on_history_change: Callable[[], None] | None = None
        self.last_assigned = False  # whether the last saved length went to the default body part
        self.person: str | None = None  # person entity the default body part belongs to
        self.person_away: Callable[[], bool] = lambda: False

    # ---- listeners -------------------------------------------------------

    @callback
    def add_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def add_event_listener(self, cb: Callable[[TapeEvent], None]) -> CALLBACK_TYPE:
        self._event_listeners.append(cb)
        return lambda: self._event_listeners.remove(cb)

    @callback
    def _changed(self) -> None:
        for cb in list(self._listeners):
            cb()

    # ---- lifecycle -------------------------------------------------------

    @callback
    def start(self) -> None:
        self._unsub_adv = bluetooth.async_register_callback(
            self.hass,
            self._on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        if self.hold:
            self._start_worker()

    async def stop(self) -> None:
        async with self._control_lock:
            if self._unsub_adv is not None:
                self._unsub_adv()
                self._unsub_adv = None
            await self._stop_worker()

    @callback
    def _on_advertisement(
        self, _info: bluetooth.BluetoothServiceInfoBleak, _change: bluetooth.BluetoothChange
    ) -> None:
        self._advertised.set()

    def _start_worker(self) -> None:
        if self._unsub_adv is not None and self._worker is None:
            self._worker = self.hass.async_create_background_task(
                self._run(), f"renpho_smart_tape connect {self.address}"
            )

    async def _stop_worker(self) -> None:
        task = self._worker
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
            finally:
                self._worker = None
        if not await self._close_pending():
            raise HomeAssistantError("Could not release the tape's Bluetooth connection. Try again.")

    def _ble_device(self) -> BLEDevice | None:
        return bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)

    async def _run(self) -> None:
        delay = self.RETRY_INITIAL
        while True:
            self._advertised.clear()
            try:
                if await self._close_pending():
                    device = self._ble_device()
                    if device is not None and await self._session(device):
                        delay = self.RETRY_INITIAL
            except Exception as err:
                _LOGGER.debug("%s: connection attempt ended: %s", self.address, err)
            # HA can coalesce identical adverts after wake. A timer retries even
            # when the next advert never reaches our callback. A fresh advert
            # shortens the backoff; the minimum delay also bounds radio churn.
            await asyncio.sleep(self.RETRY_INITIAL)
            if delay > self.RETRY_INITIAL:
                try:
                    async with asyncio.timeout(delay - self.RETRY_INITIAL):
                        await self._advertised.wait()
                except TimeoutError:
                    pass
            delay = min(delay * 2, self.RETRY_MAX)

    async def _session(self, device: BLEDevice) -> bool:
        ended = asyncio.Event()
        client = None
        received = 0
        rejected = 0

        def mark_lost(dropped):
            if dropped is client and not dropped.is_connected:
                ended.set()

        def on_disconnect(dropped):
            # Each callback closes only its own session, even if queued by a
            # retry that has already replaced the old client.
            self.hass.loop.call_soon_threadsafe(mark_lost, dropped)

        def on_notify(_char, data):
            nonlocal received, rejected
            if self._client is not client or ended.is_set() or not any(data):
                return  # all-zero filler frames come while the tape reads 0
            reading = parse(bytes(data))
            if reading is None:
                rejected += 1
                if rejected <= 3:
                    _LOGGER.debug("%s: unrecognised tape notification: %s", self.address, bytes(data).hex(" "))
                return
            received += 1
            events = [self._assign(event) for event in self.state.feed(reading)]
            self._changed()
            for event in events:
                for listener in list(self._event_listeners):
                    listener(event)

        try:
            async with asyncio.timeout(self.CONNECT_TIMEOUT):
                client = await establish_connection(
                    BleakClientWithServiceCache, device, self.name,
                    disconnected_callback=on_disconnect,
                    ble_device_callback=self._ble_device, max_attempts=3,
                )
                if ended.is_set() or not client.is_connected:
                    return False
                # Some adapters deliver the first frame before start_notify returns.
                self._client = client
                await client.start_notify(NOTIFY_UUID, on_notify)
            if ended.is_set() or not client.is_connected:
                return False
            self.connected = True
            self._changed()
            _LOGGER.debug("%s: connected; tape notifications subscribed", self.address)
            self._log_services(client)
            while client.is_connected and not ended.is_set():
                # Re-check the link now and then in case a disconnect callback never arrives.
                try:
                    async with asyncio.timeout(self.SESSION_POLL):
                        await ended.wait()
                except TimeoutError:
                    pass
            return True
        finally:
            ended.set()
            if client is not None:
                self._client = None
                self.connected = False
                self.state.disconnected()
                self._changed()
                if client.is_connected:
                    await self._release_client(client)
                _LOGGER.debug(
                    "%s: session ended: frames=%d rejected=%d", self.address, received, rejected
                )

    def _log_services(self, client) -> None:
        """Once per run: what the tape offers, to grow PROTOCOL.md (battery?) from debug logs."""
        if self._services_logged or not _LOGGER.isEnabledFor(logging.DEBUG):
            return
        self._services_logged = True
        try:
            for service in client.services:
                chars = ", ".join(
                    f"{c.uuid}[{','.join(c.properties)}]" for c in service.characteristics
                )
                _LOGGER.debug("%s: service %s: %s", self.address, service.uuid, chars)
        except Exception as err:  # noqa: BLE001 - diagnostics only
            _LOGGER.debug("%s: could not list services: %s", self.address, err)

    def _assign(self, event: TapeEvent) -> TapeEvent:
        """Add body_part to a measured event: the default one if the length fits it, else None."""
        if event.type != "measured" or self.assigner is None:
            return event
        self.last_assigned = not self.person_away() and self.assigner.fits(
            event.data["cm"], event.data["mode"]
        )
        if self.last_assigned:
            self._record(event.data["cm"])
        return TapeEvent(event.type, {
            **event.data,
            "body_part": self.assigner.body_part if self.last_assigned else None,
            "person": self.person if self.last_assigned else None,
        })

    def _record(self, cm: float) -> None:
        self.assigner.record(cm)
        if self.on_history_change is not None:
            self.on_history_change()

    @callback
    def assign_last(self) -> None:
        """File the last saved length under the default body part although it did not fit."""
        if self.assigner is None or self.state.measured_mm is None or self.last_assigned:
            raise HomeAssistantError("There is no unassigned measurement to save")
        self.last_assigned = True
        self._record(round(self.state.measured_mm / 10, 2))
        self._changed()

    async def _close_pending(self) -> bool:
        client = self._closing_client
        if client is None:
            return True
        for _ in range(2):
            if not client.is_connected:
                break
            try:
                async with asyncio.timeout(self.IO_TIMEOUT):
                    await client.disconnect()
            except Exception as err:
                _LOGGER.debug("%s: disconnect error: %s", self.address, err)
        if client.is_connected:
            return False
        self._closing_client = None
        return True

    async def _release_client(self, client) -> None:
        self._closing_client = client
        cleanup = asyncio.create_task(self._close_pending())
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            raise

    async def set_hold(self, hold: bool) -> None:
        async with self._control_lock:
            self.hold = hold
            if hold:
                self._start_worker()
            else:
                await self._stop_worker()
            self._changed()
