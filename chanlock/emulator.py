"""A software model of the radio, used by the tests and by the app's demo mode.

It behaves like the real WLN C30 ProMax as observed over the cable:
accepts any 8-byte "PROGRAM?" greeting, answers 02 with a 10-byte ident,
acknowledges every write, but only commits them if the whole range
0x000–0x3EF was written in the same session.
"""
from __future__ import annotations

from pathlib import Path

from .image import BLOCK, MEM_SIZE, WRITE_END

IDENT = bytes.fromhex("5302b1a5c4e6a8badbaa")


def factory_memory() -> bytes:
    # Plain path works both from source and inside a PyInstaller bundle.
    return (Path(__file__).resolve().parent / "factory.bin").read_bytes()


class EmulatedRadio:
    """Holds the radio's memory between sessions (like the real EEPROM)."""

    def __init__(self, memory: bytes | None = None):
        self.memory = bytearray((memory or factory_memory())[:MEM_SIZE])
        self.sessions = 0

    def open(self) -> "EmulatedPort":
        self.sessions += 1
        return EmulatedPort(self)


class EmulatedPort:
    def __init__(self, radio: EmulatedRadio):
        self.radio = radio
        self.out = bytearray()
        self.inbuf = bytearray()
        self.state = "idle"
        self.pending: dict[int, bytes] = {}
        self.closed = False

    # serial.Serial-like API
    def reset_input_buffer(self) -> None:
        self.out.clear()

    def write(self, data: bytes) -> int:
        self.inbuf += data
        self._process()
        return len(data)

    def read(self, n: int) -> bytes:
        chunk = bytes(self.out[:n])
        del self.out[:n]
        return chunk

    def close(self) -> None:
        self._commit()
        self.closed = True

    # ---- radio logic ----
    def _process(self) -> None:
        buf = self.inbuf
        while buf:
            if self.state == "idle":
                if len(buf) < 8:
                    return
                if buf[:7] == b"PROGRAM":
                    self.out += b"\x06"
                    self.state = "greeted"
                del buf[:8]
            elif self.state == "greeted":
                if buf[0] == 0x02:
                    self.out += IDENT
                    self.state = "ready"
                del buf[:1]
            else:  # ready
                cmd = buf[0]
                if cmd == 0x06:
                    del buf[:1]
                elif cmd == ord("R"):
                    if len(buf) < 4:
                        return
                    addr = int.from_bytes(buf[1:3], "big")
                    n = buf[3]
                    self.out += b"W" + bytes(buf[1:4]) + bytes(self.radio.memory[addr:addr + n])
                    del buf[:4]
                elif cmd == ord("W"):
                    if len(buf) < 4 or len(buf) < 4 + buf[3]:
                        return
                    addr = int.from_bytes(buf[1:3], "big")
                    n = buf[3]
                    self.pending[addr] = bytes(buf[4:4 + n])
                    self.out += b"\x06"
                    del buf[:4 + n]
                elif cmd == ord("b"):
                    del buf[:1]
                    self._commit()
                    self.state = "idle"
                else:
                    del buf[:1]   # unknown commands are ignored

    def _commit(self) -> None:
        full = all(a in self.pending for a in range(0, WRITE_END, BLOCK))
        if full:
            for a, d in self.pending.items():
                self.radio.memory[a:a + len(d)] = d
        self.pending.clear()
