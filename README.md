<p align="center">
  <a href="https://github.com/versex-arch/ChanLock">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
      <img src="docs/logo-light.svg" alt="ChanLock" width="440">
    </picture>
  </a>
</p>

<p align="center">
  Put a group of WLN C30 ProMax radios on a private channel over a USB cable — edit all 16 channels and roll back any change.
</p>

<p align="center">
  <a href="#installation">Installation</a> •
  <a href="#usage">Usage</a> •
  <a href="docs/PROTOCOL.md">Protocol</a> •
  <a href="README.ru.md">Русский</a>
</p>

<p align="center">
  <a href="https://github.com/versex-arch/ChanLock/actions/workflows/build.yml"><img src="https://github.com/versex-arch/ChanLock/actions/workflows/build.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
</p>

<p align="center">
  <img src="docs/screenshot.png" alt="ChanLock window" width="900">
</p>

> [!NOTE]
> The vendor software for the KD-C30 does not work with the **C30 ProMax**, and CHIRP does not support it.
> ChanLock talks to the radio directly using a protocol recovered from its serial traffic — see [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Installation

| Method | Notes |
|---|---|
| `ChanLock.exe` from [Releases](../../releases) | Windows, nothing else to install |
| `pip install pyserial` then `python -m chanlock` | Windows / Linux / macOS, Python 3.10+ |

You need a USB programming cable with a **K-type (Kenwood/Baofeng) plug**. Cables with a CH340 or FTDI chip work; Windows shows them as `USB-SERIAL CH340 (COMx)`.

## Usage

**Open the app**

```
python -m chanlock
```

1. Plug the cable into the radio (all the way in — the socket is tight), switch the radio on.
2. Pick the port and press **Read from radio**. A backup is saved automatically.
3. Select channels, set frequency and tone, press **Apply to selected** — or **These settings → all 16 channels**.
4. Press **Write to radio**. The app shows every change and asks for confirmation.
5. Turn the radio off and on.

**Several radios with the same settings** — tick **Batch mode**: after each radio the app asks you to plug in the next one.

**Undo** — the **Backups** tab lists every read and write. Select one and press **Roll the radio back to this backup**. The oldest entry is usually the factory state.

<p align="center">
  <img src="docs/backups.png" alt="Backups tab" width="480">
</p>

**Try it without a radio**

```
python -m chanlock --demo
```

**Command line**

```
python -m chanlock cli ports
python -m chanlock cli --port COM1 show
python -m chanlock cli --port COM1 set 446.10625 D731N
python -m chanlock cli --port COM1 restore backup.bin
python -m chanlock cli backups
```

Tones: `OFF`, CTCSS `67.0`…`254.1`, DCS `D023N`…`D754N` (normal) and `D023I`…`D754I` (inverted).

## How it works

| | |
|---|---|
| 🔒 **Safe writes** | Before every write the radio is read again and saved as a backup. Nothing is written if a channel is invalid. |
| 🧩 **Full-image write** | The radio silently drops partial writes, so ChanLock always writes the whole memory (`0x000–0x3EF`) with only the channel table changed. |
| ✅ **Verification** | After writing, the memory is read back and compared block by block. |
| ↩️ **Rollback** | Backups are `.bin` files with a `.json` note in `%APPDATA%\ChanLock\backups` (Linux: `~/.local/share/ChanLock/backups`). The app never deletes them. |
| 🧪 **Emulator** | A software model of the radio runs the tests and the demo mode. |

Run the tests:

```
pip install pytest pyserial
pytest
```

## Disclaimer

```
Use only frequencies and power levels that are legal where you are.
PMR446 (446.00625–446.19375 MHz) is licence-free in many countries at 0.5 W;
the C30 ProMax transmits at about 2 W. Check your local rules.
The software is provided as is. You program your radios at your own risk —
keep the first backup (the factory state) somewhere safe.
```

## License

MIT
