<p align="center">
  <a href="https://github.com/versex-arch/ChanLock">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
      <img src="docs/logo-light.svg" alt="ChanLock" width="440">
    </picture>
  </a>
</p>

<p align="center">
  Перевести группу раций WLN C30 ProMax на свой закрытый канал через USB-кабель — редактировать все 16 каналов и откатить любое изменение.
</p>

<p align="center">
  <a href="#установка">Установка</a> •
  <a href="#использование">Использование</a> •
  <a href="docs/PROTOCOL.md">Протокол</a> •
  <a href="README.md">English</a>
</p>

<p align="center">
  <a href="https://github.com/versex-arch/ChanLock/actions/workflows/build.yml"><img src="https://github.com/versex-arch/ChanLock/actions/workflows/build.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
</p>

<p align="center">
  <img src="docs/screenshot.png" alt="Окно ChanLock" width="900">
</p>

> [!NOTE]
> Заводская программа для KD-C30 с **C30 ProMax** не работает, CHIRP эту модель не поддерживает.
> ChanLock общается с рацией напрямую по протоколу, восстановленному из обмена по кабелю, — см. [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Установка

| Способ | Примечание |
|---|---|
| `ChanLock.exe` из [Releases](../../releases) | Windows, больше ничего ставить не нужно |
| `pip install pyserial`, затем `python -m chanlock` | Windows / Linux / macOS, Python 3.10+ |

Нужен USB-кабель для программирования с **разъёмом K-типа (Kenwood/Baofeng)**. Подходят кабели на чипе CH340 или FTDI; в Windows они видны как `USB-SERIAL CH340 (COMx)`.

## Использование

**Запуск**

```
python -m chanlock
```

1. Вставьте кабель в рацию до упора (разъём тугой) и включите рацию.
2. Выберите порт и нажмите **Прочитать из рации**. Резервная копия сохранится автоматически.
3. Выделите каналы, задайте частоту и код, нажмите **Применить к выбранным** — или **Эти настройки → на все 16 каналов**.
4. Нажмите **Записать в рацию**. Программа покажет все изменения и спросит подтверждение.
5. Выключите и включите рацию.

**Несколько раций с одинаковыми настройками** — включите **Серийную прошивку**: после каждой рации программа предложит подключить следующую.

**Откат** — во вкладке **Резервные копии** есть каждое чтение и каждая запись. Выберите копию и нажмите **Откатить рацию к этой копии**. Самая первая копия — обычно заводское состояние.

<p align="center">
  <img src="docs/backups.png" alt="Вкладка резервных копий" width="480">
</p>

**Попробовать без рации**

```
python -m chanlock --demo
```

**Командная строка**

```
python -m chanlock cli ports
python -m chanlock cli --port COM1 show
python -m chanlock cli --port COM1 set 446.10625 D731N
python -m chanlock cli --port COM1 restore backup.bin
python -m chanlock cli backups
```

Коды: `OFF`, CTCSS `67.0`…`254.1`, DCS `D023N`…`D754N` (прямой) и `D023I`…`D754I` (инверсный).

## Как это работает

| | |
|---|---|
| 🔒 **Безопасная запись** | Перед каждой записью рация читается заново и сохраняется в резервную копию. Если хоть один канал неверный — ничего не пишется. |
| 🧩 **Запись целиком** | Рация молча отбрасывает частичную запись, поэтому ChanLock всегда пишет всю память (`0x000–0x3EF`), меняя только таблицу каналов. |
| ✅ **Проверка** | После записи память читается обратно и сверяется по блокам. |
| ↩️ **Откат** | Копии — файлы `.bin` с описанием `.json` в `%APPDATA%\ChanLock\backups` (Linux: `~/.local/share/ChanLock/backups`). Программа их никогда не удаляет. |
| 🧪 **Эмулятор** | Программная модель рации — на ней работают тесты и демо-режим. |

Тесты:

```
pip install pytest pyserial
pytest
```

## Отказ от ответственности

```
Используйте только частоты и мощность, разрешённые в вашей стране.
PMR446 (446.00625–446.19375 МГц) во многих странах свободен при 0,5 Вт;
C30 ProMax передаёт примерно на 2 Вт. Уточните местные правила.
Программа предоставляется как есть. Вы прошиваете рации на свой риск —
сохраните самую первую резервную копию (заводское состояние).
```

## Лицензия

MIT
