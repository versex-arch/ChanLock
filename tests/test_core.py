from pathlib import Path

import pytest

from chanlock import codec
from chanlock.backups import BackupStore
from chanlock.codec import Channel, CodecError
from chanlock.emulator import EmulatedRadio
from chanlock.image import CH_START, RadioImage, diff_channels
from chanlock.protocol import RadioError, Session, read_image, verify, write_image

FIXTURE = Path(__file__).parent / "fixtures" / "c30promax_factory.bin"

FACTORY = [
    (452.875, "82.5"), (454.325, "D023N"), (454.625, "141.3"), (455.125, "D245N"),
    (455.425, "118.8"), (455.575, "D156N"), (455.625, "162.2"), (400.25, "67.0"),
    (469.985, "67.0"), (450.125, "D445I"), (450.875, "131.8"), (451.325, "D346I"),
    (452.45, "241.8"), (453.475, "D612N"), (454.575, "189.9"), (451.875, "D523I"),
]


# ---------- codec ----------

def test_factory_channels_decode():
    img = RadioImage.load(FIXTURE)
    for ch, (freq, tone) in zip(img.channels(), FACTORY):
        assert ch.rx == ch.tx == freq
        assert ch.rx_tone == ch.tx_tone == tone


def test_roundtrip_every_factory_channel():
    img = RadioImage.load(FIXTURE)
    for i in range(16):
        o = CH_START + i * 16
        assert img.channel(i).to_bytes() == bytes(img.data[o:o + 16])


@pytest.mark.parametrize("text,raw", [
    ("D731N", "31 87"), ("D445I", "45 c4"), ("82.5", "25 08"), ("OFF", "ff ff"),
    ("67", "70 06"), ("d023", "23 80"), ("731n", "31 87"),
])
def test_tone_encoding(text, raw):
    assert codec.encode_tone(text).hex(" ") == raw


def test_every_tone_roundtrips():
    for name in codec.all_tone_names():
        assert codec.decode_tone(codec.encode_tone(name)) == name


def test_freq_encoding():
    assert codec.encode_freq("446,10625").hex(" ") == "25 06 61 44"
    assert codec.decode_freq(bytes.fromhex("25066144")) == 446.10625


@pytest.mark.parametrize("bad", ["399.99", "470.5", "abc", "446.1001"])
def test_bad_freq(bad):
    with pytest.raises(CodecError):
        codec.parse_freq(bad)


@pytest.mark.parametrize("bad", ["D999N", "68.1", "D7X1"])
def test_bad_tone(bad):
    with pytest.raises(CodecError):
        codec.normalize_tone(bad)


def test_pmr446_list():
    assert codec.PMR446[0] == 446.00625 and codec.PMR446[-1] == 446.19375
    for f in codec.PMR446:
        codec.parse_freq(f)


# ---------- image ----------

def test_set_channel_preserves_flags_and_other_channels():
    img = RadioImage.load(FIXTURE)
    before = img.copy()
    ch = img.channel(3)
    ch.rx = ch.tx = 446.10625
    ch.rx_tone = ch.tx_tone = "D731N"
    img.set_channel(3, ch)
    d = diff_channels(before, img)
    assert [i for i, _, _ in d] == [3]
    assert img.channel(3).tail == before.channel(3).tail
    assert img.data[:CH_START] == before.data[:CH_START]


def test_with_channels_from_keeps_rest_of_target():
    radio = RadioImage.load(FIXTURE)
    radio.data[0x200] = 0x42                     # something outside the channel table
    editor = RadioImage.load(FIXTURE)
    editor.set_channel(0, Channel(446.00625, 446.00625, "OFF", "OFF"))
    out = radio.with_channels_from(editor)
    assert out.data[0x200] == 0x42
    assert out.channel(0).rx == 446.00625


def test_old_8k_dump_is_trimmed():
    data = FIXTURE.read_bytes() + b"\x00" * (8192 - 1024)
    assert len(RadioImage(data).data) == 0x400


def test_no_password_on_factory_radio():
    assert not RadioImage.load(FIXTURE).has_password


# ---------- protocol on the emulator ----------

def make_radio():
    radio = EmulatedRadio(FIXTURE.read_bytes())
    return radio, radio.open


def test_read_image_matches_memory():
    radio, factory = make_radio()
    img, ident = read_image(factory, settle=0)
    assert ident.hex() == "5302b1a5c4e6a8badbaa"
    assert bytes(img.data) == bytes(radio.memory)


def test_full_write_is_committed_and_verifies():
    radio, factory = make_radio()
    img, _ = read_image(factory, settle=0)
    for i in range(16):
        img.set_channel(i, Channel(446.10625, 446.10625, "D731N", "D731N", img.channel(i).tail))
    write_image(factory, img, settle=0)
    back, _ = read_image(factory, settle=0)
    assert verify(img, back) == []
    assert all(c.rx == 446.10625 and c.rx_tone == "D731N" for c in back.channels())


def test_partial_write_is_ignored_like_the_real_radio():
    radio, factory = make_radio()
    before = bytes(radio.memory)
    with Session(factory, settle=0) as s:
        s.write_block(0x100, b"\x00" * 8)
    assert bytes(radio.memory) == before


def test_invalid_image_is_never_written():
    radio, factory = make_radio()
    img = RadioImage.load(FIXTURE)
    img.data[CH_START:CH_START + 4] = b"\x99\x99\x99\x99"   # 9999.9999 MHz
    with pytest.raises(RadioError):
        write_image(factory, img, settle=0)
    assert radio.sessions == 0


def test_no_radio_gives_clear_error():
    class Dead:
        def write(self, d): return len(d)
        def read(self, n): return b""
        def reset_input_buffer(self): pass
        def close(self): pass
    with pytest.raises(RadioError, match="no answer"):
        read_image(lambda: Dead(), attempts=1, settle=0)


# ---------- backups ----------

def test_backup_store_roundtrip(tmp_path):
    store = BackupStore(tmp_path)
    img = RadioImage.load(FIXTURE)
    b1 = store.save(img, "read", b"\x53\x02")
    img2 = img.copy()
    img2.set_channel(0, Channel(446.10625, 446.10625, "D731N", "D731N"))
    b2 = store.save(img2, "before-write")
    items = store.list()
    assert [b.path for b in items] == [b2.path, b1.path]
    assert items[1].load() == img
    assert store.oldest().path == b1.path
    assert items[1].summary.endswith("+ 15 more")


# ---------- CLI ----------

def test_cli_demo_set(tmp_path, monkeypatch):
    import builtins
    import time
    from chanlock import cli
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(builtins, "input", lambda *a: "yes")
    assert cli.main(["--demo", "--backups", str(tmp_path), "set", "446.10625", "D731N"]) == 0
    reasons = sorted(b.reason for b in BackupStore(tmp_path).list())
    assert reasons == ["after-write", "before-write"]
