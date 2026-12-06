"""The radio's memory image (0x400 bytes) and its 16 channels."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .codec import CHANNEL_SIZE, Channel, CodecError

MEM_SIZE = 0x400        # what the radio exposes over the cable
WRITE_END = 0x3F0       # the vendor software writes 0x000–0x3EF; so do we
BLOCK = 8
CH_START = 0x10         # channel 1
CH_COUNT = 16
PASSWORD_ADDR = 0x3B0   # 6 bytes, FF FF FF FF FF FF = no password


class ImageError(ValueError):
    pass


class RadioImage:
    def __init__(self, data: bytes):
        if len(data) < MEM_SIZE:
            raise ImageError(f"image is {len(data)} bytes, need at least {MEM_SIZE}")
        # Older dumps read 8 KB; only the first 0x400 bytes are real memory.
        self.data = bytearray(data[:MEM_SIZE])

    # ---------- files ----------

    @classmethod
    def load(cls, path: str | Path) -> "RadioImage":
        return cls(Path(path).read_bytes())

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(bytes(self.data))

    def copy(self) -> "RadioImage":
        return RadioImage(bytes(self.data))

    def digest(self) -> str:
        return hashlib.sha256(bytes(self.data)).hexdigest()[:12]

    def __eq__(self, other: object) -> bool:
        return isinstance(other, RadioImage) and self.data == other.data

    # ---------- channels ----------

    @staticmethod
    def _offset(index: int) -> int:
        if not 0 <= index < CH_COUNT:
            raise IndexError(f"channel index {index} out of range")
        return CH_START + index * CHANNEL_SIZE

    def channel(self, index: int) -> Channel:
        o = self._offset(index)
        return Channel.from_bytes(bytes(self.data[o:o + CHANNEL_SIZE]))

    def channels(self) -> list[Channel]:
        return [self.channel(i) for i in range(CH_COUNT)]

    def set_channel(self, index: int, ch: Channel) -> None:
        o = self._offset(index)
        self.data[o:o + CHANNEL_SIZE] = ch.to_bytes()

    def channel_region(self) -> bytes:
        return bytes(self.data[CH_START:CH_START + CH_COUNT * CHANNEL_SIZE])

    def with_channels_from(self, other: "RadioImage") -> "RadioImage":
        """This image (e.g. fresh from the radio) with the channel table of `other`."""
        out = self.copy()
        a, b = CH_START, CH_START + CH_COUNT * CHANNEL_SIZE
        out.data[a:b] = other.data[a:b]
        return out

    def validate(self) -> list[str]:
        """Human-readable problems; empty list if the image can be written."""
        problems = []
        for i in range(CH_COUNT):
            try:
                ch = self.channel(i)
                if ch.empty:
                    problems.append(f"#{i + 1}: empty")
                else:
                    ch.validate()
            except CodecError as e:
                problems.append(f"#{i + 1}: {e}")
        return problems

    @property
    def has_password(self) -> bool:
        return bytes(self.data[PASSWORD_ADDR:PASSWORD_ADDR + 6]) != b"\xff" * 6

    def model_string(self) -> str:
        raw = bytes(self.data[0x130:0x138]).replace(b"\xff", b" ")
        return raw.decode("ascii", "replace").strip()


def diff_channels(old: RadioImage, new: RadioImage) -> list[tuple[int, Channel, Channel]]:
    """[(index, old_channel, new_channel)] for channels whose bytes differ."""
    out = []
    for i in range(CH_COUNT):
        o = RadioImage._offset(i)
        if old.data[o:o + CHANNEL_SIZE] != new.data[o:o + CHANNEL_SIZE]:
            out.append((i, old.channel(i), new.channel(i)))
    return out
