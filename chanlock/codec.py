"""Encoding of frequencies and CTCSS/DCS tones in the radio's memory.

Every channel takes 16 bytes:
    0-3   RX frequency, BCD, little-endian, in 10 Hz units
    4-7   TX frequency, same format
    8-9   RX tone (decode)
    10-11 TX tone (encode)
    12    flags (power / bandwidth / etc. — preserved as is)
    13-15 unused (0xFF)

Tone format (2 bytes, little-endian):
    FF FF            no tone
    CTCSS            BCD of tone * 10, e.g. 82.5 Hz -> 25 08
    DCS              high byte = 0x80 | (0x40 if inverted) | first digit,
                     low byte  = BCD of the last two digits, e.g. D731N -> 31 87
"""
from __future__ import annotations

from dataclasses import dataclass

FREQ_MIN = 400.0
FREQ_MAX = 470.0
NO_TONE = "OFF"

DCS_CODES = [
    23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74, 114, 115,
    116, 122, 125, 131, 132, 134, 143, 145, 152, 155, 156, 162, 165, 172, 174,
    205, 212, 223, 225, 226, 243, 244, 245, 246, 251, 252, 255, 261, 263, 265,
    266, 271, 274, 306, 311, 315, 325, 331, 332, 343, 346, 351, 356, 364, 365,
    371, 411, 412, 413, 423, 431, 432, 445, 446, 452, 454, 455, 462, 464, 465,
    466, 503, 506, 516, 523, 526, 532, 546, 565, 606, 612, 624, 627, 631, 632,
    654, 662, 664, 703, 712, 723, 731, 732, 734, 743, 754,
]
CTCSS_TONES = [
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4,
    100.0, 103.5, 107.2, 110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5,
    141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9, 171.3, 173.8,
    177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5,
    210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
]

# PMR446 channels (12.5 kHz raster) — licence-free in many countries at 0.5 W.
PMR446 = [round(446.00625 + 0.0125 * i, 5) for i in range(16)]


class CodecError(ValueError):
    """Invalid frequency or tone."""


def all_tone_names() -> list[str]:
    """Every selectable tone, in the order shown in the UI."""
    names = [NO_TONE]
    names += [f"{t:.1f}" for t in CTCSS_TONES]
    names += [f"D{c:03d}N" for c in DCS_CODES]
    names += [f"D{c:03d}I" for c in DCS_CODES]
    return names


# ---------- BCD helpers ----------

def _bcd_le_to_int(b: bytes) -> int:
    digits = "".join(f"{x:02x}" for x in reversed(b))
    if not digits.isdigit():
        raise CodecError(f"not BCD: {b.hex(' ')}")
    return int(digits)


def _int_to_bcd_le(value: int, nbytes: int) -> bytes:
    s = f"{value:0{nbytes * 2}d}"
    if len(s) > nbytes * 2:
        raise CodecError(f"{value} does not fit in {nbytes} BCD bytes")
    return bytes(int(s[i:i + 2], 16) for i in range(0, len(s), 2))[::-1]


# ---------- frequency ----------

def parse_freq(text: str | float) -> float:
    """'446,10625' / '446.10625' / 446.10625 -> 446.10625 (validated)."""
    try:
        mhz = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise CodecError(f"not a number: {text!r}") from None
    if not FREQ_MIN <= mhz <= FREQ_MAX:
        raise CodecError(f"{mhz} MHz is outside {FREQ_MIN:.0f}–{FREQ_MAX:.0f} MHz")
    units = round(mhz * 100000)            # 10 Hz units
    if units % 25:                         # must be a multiple of 250 Hz
        raise CodecError(f"{mhz} MHz is not on a valid step")
    return units / 100000


def encode_freq(mhz: float | str) -> bytes:
    return _int_to_bcd_le(round(parse_freq(mhz) * 100000), 4)


def decode_freq(b: bytes) -> float | None:
    """Returns MHz, or None for an empty (FF FF FF FF) slot."""
    if b == b"\xff" * 4:
        return None
    return _bcd_le_to_int(b) / 100000


def format_freq(mhz: float | None) -> str:
    return "—" if mhz is None else f"{mhz:.5f}"


# ---------- tone ----------

def normalize_tone(text: str) -> str:
    """Accepts 'off', '', '67', '67.0', 'D731', 'd731n', '731N', 'D445I' -> canonical name."""
    t = str(text).strip().upper().replace(",", ".")
    if t in ("", "OFF", "NONE", "-", "—", "НЕТ"):
        return NO_TONE
    dcs = t[1:] if t.startswith("D") else t
    if dcs[-1:] in ("N", "I") or (t.startswith("D") and dcs.isdigit()):
        inv = dcs.endswith("I")
        num = dcs.rstrip("NI")
        if not num.isdigit():
            raise CodecError(f"bad DCS code: {text!r}")
        code = int(num, 10)
        if code not in DCS_CODES:
            raise CodecError(f"DCS {code:03d} is not a standard code")
        return f"D{code:03d}{'I' if inv else 'N'}"
    try:
        tone = round(float(t), 1)
    except ValueError:
        raise CodecError(f"bad tone: {text!r}") from None
    if tone not in CTCSS_TONES:
        raise CodecError(f"CTCSS {tone} Hz is not a standard tone")
    return f"{tone:.1f}"


def encode_tone(text: str) -> bytes:
    name = normalize_tone(text)
    if name == NO_TONE:
        return b"\xff\xff"
    if name.startswith("D"):
        digits = name[1:4]
        inv = name.endswith("I")
        hi = 0x80 | (0x40 if inv else 0) | int(digits[0])
        lo = int(digits[1:], 16)
        return bytes([lo, hi])
    return _int_to_bcd_le(round(float(name) * 10), 2)


def decode_tone(b: bytes) -> str:
    if b == b"\xff\xff":
        return NO_TONE
    lo, hi = b[0], b[1]
    if hi & 0x80:
        return f"D{hi & 0x0F:x}{lo:02x}{'I' if hi & 0x40 else 'N'}"
    return f"{_bcd_le_to_int(b) / 10:.1f}"


# ---------- channel ----------

CHANNEL_SIZE = 16


@dataclass
class Channel:
    rx: float | None
    tx: float | None
    rx_tone: str
    tx_tone: str
    tail: bytes = b"\xeb\xff\xff\xff"   # flags + padding, preserved as read

    @property
    def empty(self) -> bool:
        return self.rx is None

    @classmethod
    def from_bytes(cls, raw: bytes) -> "Channel":
        if len(raw) != CHANNEL_SIZE:
            raise CodecError("channel must be 16 bytes")
        return cls(
            rx=decode_freq(raw[0:4]),
            tx=decode_freq(raw[4:8]),
            rx_tone=decode_tone(raw[8:10]),
            tx_tone=decode_tone(raw[10:12]),
            tail=bytes(raw[12:16]),
        )

    def to_bytes(self) -> bytes:
        if self.rx is None:
            raise CodecError("empty channels cannot be written")
        tx = self.rx if self.tx is None else self.tx
        return (encode_freq(self.rx) + encode_freq(tx)
                + encode_tone(self.rx_tone) + encode_tone(self.tx_tone) + self.tail)

    def validate(self) -> None:
        self.to_bytes()

    def same_settings(self, other: "Channel") -> bool:
        return (self.rx, self.tx, self.rx_tone, self.tx_tone) == \
               (other.rx, other.tx, other.rx_tone, other.tx_tone)

    def describe(self) -> str:
        if self.empty:
            return "—"
        tx = "" if self.tx == self.rx else f" / TX {format_freq(self.tx)}"
        tone = self.rx_tone if self.rx_tone == self.tx_tone else f"{self.rx_tone}/{self.tx_tone}"
        return f"{format_freq(self.rx)}{tx} {tone}"
