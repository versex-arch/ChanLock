# WLN C30 ProMax — programming protocol

Recovered from the radio's serial traffic and from the vendor software
`KDC30.exe` ("KT558 Radio Program data v1.10"). Tested on WLN C30 ProMax
(400–470 MHz, 16 channels) with a CH340 USB–Kenwood (K-type) cable.

## Serial settings

9600 baud, 8N1, no flow control.

## Session

| Step | Host → radio | Radio → host |
|---|---|---|
| Greeting | `PROGRAM` + any 1 byte (8 bytes total) | `06` |
| Identify | `02` | 10 bytes, e.g. `53 02 b1 a5 c4 e6 a8 ba db aa` |
| Acknowledge | `06` | — |
| Read block | `R` `AH` `AL` `08` | `W` `AH` `AL` `08` + 8 data bytes |
| (after each read) | `06` | — |
| Write block | `W` `AH` `AL` `08` + 8 data bytes | `06` |
| End | `b` | — |

Notes:

* Only the first 7 bytes of the greeting are checked: `PROGRAMA`, `PROGRAMBF`,
  `PROGRAMCOLORPROU` all work. `PROGRAM` (7 bytes) and `\x02PROGRAM` do not.
* The vendor software for the original KD-C30 greets with `\x02` + `30OGRAM`
  and expects an 8-byte ident, so it cannot talk to the ProMax firmware.
* The vendor software sends `05` before writing (the radio answers with a
  6-byte password). The ProMax firmware does not answer `05` and does not need it.

## The write quirk

**The radio commits writes only if the whole range `0x000–0x3EF` is written in
one session** (126 blocks of 8 bytes). A partial write is acknowledged block by
block with `06`, and then silently discarded — the memory reads back unchanged,
even after a power cycle. This is why ChanLock always reads the full memory,
changes the channel table in that copy and writes all 126 blocks back.

## Memory map (0x000–0x3FF)

| Address | Size | Content |
|---|---|---|
| `0x000` | 16 | unused channel slot |
| `0x010` | 16 × 16 | channels 1–16 |
| `0x110` | 16 | unused (`FF`) |
| `0x120` | 16 | settings (not decoded yet) |
| `0x130` | 8 | model string `SM P558` |
| `0x3B0` | 6 | password, `FF FF FF FF FF FF` = none |

### Channel (16 bytes)

| Offset | Size | Content |
|---|---|---|
| 0 | 4 | RX frequency, BCD little-endian, 10 Hz units (`00 75 28 45` = 452.87500 MHz) |
| 4 | 4 | TX frequency, same format |
| 8 | 2 | RX tone |
| 10 | 2 | TX tone |
| 12 | 1 | flags (`EB` on all factory channels; power/bandwidth, not decoded) |
| 13 | 3 | `FF` |

### Tones (2 bytes, little-endian)

| Value | Meaning |
|---|---|
| `FF FF` | no tone |
| `25 08` | CTCSS 82.5 Hz (BCD of 825) |
| `31 87` | DCS 731 normal: `0x80` + first digit in the high byte, BCD of the last two digits in the low byte |
| `45 C4` | DCS 445 inverted: `0x40` added to the high byte |

### Factory channel table

| # | MHz | Tone | # | MHz | Tone |
|---|---|---|---|---|---|
| 1 | 452.875 | 82.5 | 9 | 469.985 | 67.0 |
| 2 | 454.325 | D023N | 10 | 450.125 | D445I |
| 3 | 454.625 | 141.3 | 11 | 450.875 | 131.8 |
| 4 | 455.125 | D245N | 12 | 451.325 | D346I |
| 5 | 455.425 | 118.8 | 13 | 452.450 | 241.8 |
| 6 | 455.575 | D156N | 14 | 453.475 | D612N |
| 7 | 455.625 | 162.2 | 15 | 454.575 | 189.9 |
| 8 | 400.250 | 67.0 | 16 | 451.875 | D523I |
