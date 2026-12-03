#!/usr/bin/env python3
"""Probe a Renpho RF-BMF01 smart tape over BLE from a computer (not used by Home Assistant).

  probe.py scan [--all] [--seconds N]   list nearby devices + adverts (ES-Tape candidates first)
  probe.py dump [ADDRESS] [--seconds N] connect (default: first ES-Tape seen), dump GATT,
                                        subscribe to everything, log hex

Run with bleak available, e.g.  pipx run --spec bleak python tools/probe.py scan
or  python3 -m venv /tmp/bleak && /tmp/bleak/bin/pip install bleak && /tmp/bleak/bin/python tools/probe.py scan
Close the Renpho app first: the tape takes one connection at a time.
"""
import argparse
import asyncio
import time

from bleak import BleakClient, BleakScanner

HINTS = ("es_tape", "es-tape", "tape", "renpho", "bmf")


def hx(b: bytes) -> str:
    return b.hex(" ")


def decode_tape(d: bytes) -> str | None:
    """'*LLLLL;00000;0000KU\\n': L tenths of mm, K P=live S=sent, U M=metric (see PROTOCOL.md)."""
    if len(d) != 20 or d[:1] != b"*" or d[-1:] != b"\n":
        return None
    text = d[:-1].decode("ascii", "replace")
    try:
        mm = int(d[1:6]) / 10
    except ValueError:
        return f"TAPE? {text!r}"
    kind = {"P": "live", "S": "SENT"}.get(chr(d[17]), f"kind {chr(d[17])!r}")
    return f"TAPE {kind} {mm / 10:g} cm  unit={chr(d[18])!r} fields={text[7:12]}/{text[13:17]}  {text!r}"


async def scan(seconds: float, show_all: bool):
    seen = set()

    def cb(dev, adv):
        name = adv.local_name or dev.name or ""
        key = (dev.address, name, tuple(sorted(adv.manufacturer_data.items())))
        if key in seen or (not show_all and not any(h in name.lower() for h in HINTS)):
            return
        seen.add(key)
        print(f"{time.strftime('%H:%M:%S')} {dev.address} rssi={adv.rssi} name={name!r}")
        if adv.service_uuids:
            print(f"    services: {', '.join(adv.service_uuids)}")
        for k, v in adv.service_data.items():
            print(f"    svcdata {k}: {hx(v)}")
        for cid, v in adv.manufacturer_data.items():
            print(f"    mfr 0x{cid:04x}: {hx(v)}")

    print(f"Scanning {seconds:g}s{' (all devices)' if show_all else ' (tape candidates only)'}; "
          "press the tape's button so it advertises...")
    async with BleakScanner(cb):
        await asyncio.sleep(seconds)


async def dump(address: str | None, seconds: float):
    if address is None:
        print("Looking for ES-Tape (press the tape's button)...")
        def is_tape(d, adv):
            if not (adv.local_name or d.name or "").lower().startswith(("es_tape", "es-tape")):
                return False
            print(f"advert: name={adv.local_name!r} rssi={adv.rssi} services={adv.service_uuids} "
                  f"svcdata={ {k: hx(v) for k, v in adv.service_data.items()} } "
                  f"mfr={ {f'0x{k:04x}': hx(v) for k, v in adv.manufacturer_data.items()} }")
            return True

        found = None
        for waited in range(0, 120, 10):
            found = await BleakScanner.find_device_by_filter(is_tape, timeout=10)
            if found is not None:
                break
            print(f"  ...not seen yet ({waited + 10} s), press the tape's button")
        if found is None:
            raise SystemExit("No ES-Tape found in 120 s")
        address = found
    print(f"Connecting to {getattr(address, 'address', address)}")
    async with BleakClient(address, timeout=20) as c:
        for s in c.services:
            print(f"service {s.uuid} ({s.description})")
            for ch in s.characteristics:
                line = f"  char {ch.uuid} [{','.join(ch.properties)}]"
                if "read" in ch.properties:
                    try:
                        v = await c.read_gatt_char(ch)
                        line += f" = {hx(v)}  {v!r}"
                    except Exception as e:  # noqa: BLE001 - probing, log and carry on
                        line += f" (read failed: {e})"
                print(line)

        def on(ch, data: bytearray):
            d = bytes(data)
            dec = decode_tape(d)
            print(f"{time.strftime('%H:%M:%S')} {ch.uuid[-4:]} {hx(d)}" + (f"\n    -> {dec}" if dec else ""))

        for s in c.services:
            for ch in s.characteristics:
                if {"notify", "indicate"} & set(ch.properties):
                    await c.start_notify(ch, on)
                    print(f"subscribed {ch.uuid}")

        print(f"Logging {seconds:g}s: slide the tape, press OK a few times, try inch mode, "
              "then leave it until it switches itself off...")
        await asyncio.sleep(seconds)
    print("disconnected")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--all", action="store_true")
    s.add_argument("--seconds", type=float, default=20)
    d = sub.add_parser("dump")
    d.add_argument("address", nargs="?", help="default: the first ES-Tape seen")
    d.add_argument("--seconds", type=float, default=180)
    a = p.parse_args()
    asyncio.run(scan(a.seconds, a.all) if a.cmd == "scan" else dump(a.address, a.seconds))


if __name__ == "__main__":
    main()
