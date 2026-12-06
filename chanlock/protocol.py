"""Cable protocol of the WLN C30 ProMax (reverse-engineered, see docs/PROTOCOL.md).

Session:
    -> "PROGRAMx" (8 bytes)          <- 06
    -> 02                            <- 10-byte ident
    -> 06                            (no answer)
    read:  -> 'R' AH AL 08           <- 'W' AH AL 08 + 8 data bytes, then -> 06
    write: -> 'W' AH AL 08 + 8 bytes <- 06
    end:   -> 'b'

The radio only commits a write when the WHOLE range 0x000–0x3EF is written in
one session; partial writes are acknowledged and silently dropped.
"""
from __future__ import annotations

import time
from typing import Callable, Protocol

from .image import BLOCK, MEM_SIZE, WRITE_END, RadioImage

BAUD = 9600
MAGIC = b"PROGRAMB"
ACK = b"\x06"

Progress = Callable[[int, int], None]   # (done, total)


class RadioError(RuntimeError):
    pass


class Port(Protocol):
    """The subset of serial.Serial that we use (lets tests plug in an emulator)."""
    def write(self, data: bytes) -> int | None: ...
    def read(self, n: int) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


PortFactory = Callable[[], Port]


def serial_port_factory(port_name: str, timeout: float = 1.0) -> PortFactory:
    def make() -> Port:
        import serial  # imported lazily so the core works without pyserial
        try:
            return serial.Serial(port_name, BAUD, timeout=timeout)
        except serial.SerialException as e:
            raise RadioError(f"cannot open {port_name}: {e}") from None
    return make


def list_serial_ports() -> list[tuple[str, str]]:
    """[(device, description)], CH340/USB-serial adapters first."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    ports = [(p.device, p.description or "") for p in list_ports.comports()]
    ports.sort(key=lambda p: (not any(k in p[1].upper() for k in ("CH340", "USB")), p[0]))
    return ports


class Session:
    def __init__(self, factory: PortFactory, settle: float = 1.5):
        self.factory = factory
        self.settle = settle
        self.port: Port | None = None
        self.ident = b""

    def __enter__(self) -> "Session":
        self.port = self.factory()
        p = self.port
        try:
            p.reset_input_buffer()
            time.sleep(0.1)
            p.write(MAGIC)
            if p.read(1) != ACK:
                raise RadioError("no answer — check that the radio is ON, the plug is fully "
                                 "inserted and no other program uses the port")
            p.write(b"\x02")
            self.ident = p.read(16)
            if not self.ident:
                raise RadioError("radio did not send its identification")
            p.write(ACK)
            p.read(1)
        except Exception:
            p.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        assert self.port is not None
        try:
            self.port.write(b"b")
            time.sleep(0.3)
        finally:
            self.port.close()
        time.sleep(self.settle)   # the radio needs a moment before the next session

    def read_block(self, addr: int) -> bytes:
        assert self.port is not None
        cmd = b"R" + addr.to_bytes(2, "big") + bytes([BLOCK])
        self.port.write(cmd)
        resp = self.port.read(4 + BLOCK)
        if len(resp) != 4 + BLOCK or resp[:1] != b"W" or resp[1:4] != cmd[1:4]:
            raise RadioError(f"read failed at 0x{addr:04x} "
                             f"(got {len(resp)} bytes) — the plug may be loose")
        self.port.write(ACK)
        self.port.read(1)
        return resp[4:]

    def write_block(self, addr: int, data: bytes) -> None:
        assert self.port is not None and len(data) == BLOCK
        self.port.write(b"W" + addr.to_bytes(2, "big") + bytes([BLOCK]) + data)
        ack = self.port.read(1)
        if ack != ACK:
            raise RadioError(f"radio did not confirm write at 0x{addr:04x}")


def read_image(factory: PortFactory, progress: Progress | None = None,
               attempts: int = 3, settle: float = 1.5) -> tuple[RadioImage, bytes]:
    """Reads the full memory. Returns (image, ident). Retries the whole read on errors."""
    last: Exception | None = None
    total = MEM_SIZE // BLOCK
    for _ in range(attempts):
        try:
            with Session(factory, settle) as s:
                chunks = []
                for n, addr in enumerate(range(0, MEM_SIZE, BLOCK), 1):
                    chunks.append(s.read_block(addr))
                    if progress:
                        progress(n, total)
                return RadioImage(b"".join(chunks)), s.ident
        except RadioError as e:
            last = e
    raise RadioError(str(last))


def write_image(factory: PortFactory, image: RadioImage,
                progress: Progress | None = None, settle: float = 1.5) -> None:
    """Writes 0x000–0x3EF in one session (the only way the radio accepts it)."""
    problems = image.validate()
    if problems:
        raise RadioError("image is not valid: " + "; ".join(problems[:3]))
    total = WRITE_END // BLOCK
    with Session(factory, settle) as s:
        for n, addr in enumerate(range(0, WRITE_END, BLOCK), 1):
            s.write_block(addr, bytes(image.data[addr:addr + BLOCK]))
            if progress:
                progress(n, total)


def verify(expected: RadioImage, actual: RadioImage) -> list[int]:
    """Addresses of 8-byte blocks in 0x000–0x3EF that differ."""
    return [a for a in range(0, WRITE_END, BLOCK)
            if expected.data[a:a + BLOCK] != actual.data[a:a + BLOCK]]
