"""Command-line interface: python -m chanlock cli <command> ..."""
from __future__ import annotations

import argparse
import sys

from .backups import BackupStore
from .codec import CodecError, format_freq, normalize_tone, parse_freq
from .emulator import EmulatedRadio
from .image import RadioImage, diff_channels
from .protocol import (RadioError, list_serial_ports, read_image, serial_port_factory,
                       verify, write_image)


def _progress(done: int, total: int) -> None:
    print(f"\r  {done}/{total}", end="" if done < total else "\n", flush=True)


def _table(img: RadioImage, title: str) -> None:
    print(f"\n{title}")
    print("  #   RX, MHz     TX, MHz     RX tone  TX tone")
    for i, c in enumerate(img.channels(), 1):
        print(f" {i:>2}  {format_freq(c.rx):>10}  {format_freq(c.tx):>10}  "
              f"{c.rx_tone:>7}  {c.tx_tone:>7}")


def _factory(args):
    if args.demo:
        radio = EmulatedRadio()
        return radio.open
    if not args.port:
        sys.exit("specify a port, e.g. --port COM1 (see: python -m chanlock cli ports)")
    return serial_port_factory(args.port)


def _write_with_backup(factory, store: BackupStore, target: RadioImage,
                       current: RadioImage | None = None, ident: bytes = b"") -> None:
    if current is None:
        print("Reading the radio first (backup)...")
        current, ident = read_image(factory, _progress)
    b = store.save(current, "before-write", ident)
    print(f"Backup: {b.path}")
    new = current.with_channels_from(target)
    changes = diff_channels(current, new)
    if not changes:
        print("Nothing to change.")
        return
    for i, old, nw in changes:
        print(f"  #{i + 1:>2}: {old.describe()}  ->  {nw.describe()}")
    if input("\nWrite to the radio? Type yes: ").strip().lower() != "yes":
        print("Cancelled, nothing written.")
        return
    write_image(factory, new, _progress)
    back, ident = read_image(factory, _progress)
    bad = verify(new, back)
    store.save(back, "after-write", ident)
    if bad:
        print(f"WARNING: {len(bad)} blocks differ after writing (first 0x{bad[0]:04x}). "
              f"Power-cycle the radio and run 'show'.")
    else:
        _table(back, "Written and verified:")
        print("\nDone. Turn the radio off and on.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="chanlock cli", description="ChanLock command line")
    ap.add_argument("--port", help="serial port, e.g. COM1")
    ap.add_argument("--demo", action="store_true", help="use the built-in radio emulator")
    ap.add_argument("--backups", help="backup folder (default: app data folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ports", help="list serial ports")
    sub.add_parser("show", help="read and show channels")
    p = sub.add_parser("set", help="put one frequency + tone on all 16 channels")
    p.add_argument("freq")
    p.add_argument("tone", nargs="?", default="OFF")
    p = sub.add_parser("restore", help="write the channel table from a backup/.bin file")
    p.add_argument("file")
    sub.add_parser("backups", help="list backups")
    args = ap.parse_args(argv)

    store = BackupStore(args.backups)
    try:
        if args.cmd == "ports":
            for dev, desc in list_serial_ports():
                print(f"{dev}  {desc}")
            return 0
        if args.cmd == "backups":
            print(f"Folder: {store.folder}")
            for b in store.list():
                print(f"{b.created:%Y-%m-%d %H:%M:%S}  {b.reason:<14} {b.summary}  {b.path.name}")
            return 0

        factory = _factory(args)
        if args.cmd == "show":
            img, ident = read_image(factory, _progress)
            b = store.save(img, "read", ident)
            _table(img, f"Radio ({img.model_string()}), backup: {b.path.name}")
            return 0
        if args.cmd == "set":
            freq = parse_freq(args.freq)
            tone = normalize_tone(args.tone)
            current, ident = read_image(factory, _progress)
            target = current.copy()
            for i in range(16):
                ch = target.channel(i)
                ch.rx = ch.tx = freq
                ch.rx_tone = ch.tx_tone = tone
                target.set_channel(i, ch)
            _write_with_backup(factory, store, target, current, ident)
            return 0
        if args.cmd == "restore":
            _write_with_backup(factory, store, RadioImage.load(args.file))
            return 0
    except (RadioError, CodecError, OSError, ValueError) as e:
        print(f"\nError: {e}")
        return 1
    return 0
