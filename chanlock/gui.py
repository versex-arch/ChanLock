"""Tkinter window for ChanLock."""
from __future__ import annotations

import json
import os
import queue
import random
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, __version__
from .backups import Backup, BackupStore, default_backup_dir
from .codec import (PMR446, Channel, CodecError, all_tone_names, format_freq,
                    normalize_tone, parse_freq)
from .emulator import EmulatedRadio, factory_memory
from .i18n import STRINGS
from .image import CH_COUNT, RadioImage, diff_channels
from .protocol import (RadioError, list_serial_ports, read_image, serial_port_factory,
                       verify, write_image)

SETTINGS = default_backup_dir().parent / "settings.json"


def _load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(data: dict) -> None:
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class App(tk.Tk):
    def __init__(self, demo: bool = False):
        super().__init__()
        self.settings = _load_settings()
        self.lang = self.settings.get("lang", "ru")
        self.store = BackupStore()
        self.emulator = EmulatedRadio()
        self.image: RadioImage | None = None     # what the editor shows
        self.base: RadioImage | None = None      # last state read from / written to the radio
        self.ident = b""
        self.busy = False
        self.batch_count = 0
        self.q: queue.Queue = queue.Queue()

        self.v_port = tk.StringVar(value=self.settings.get("port", ""))
        self.v_demo = tk.BooleanVar(value=demo)
        self.v_batch = tk.BooleanVar(value=False)
        self.v_status = tk.StringVar()
        self.v_ident = tk.StringVar()
        self.v_rx = tk.StringVar()
        self.v_tx = tk.StringVar()
        self.v_rxt = tk.StringVar()
        self.v_txt = tk.StringVar()
        self.v_txsame = tk.BooleanVar(value=True)
        self.v_tsame = tk.BooleanVar(value=True)
        self.v_sel = tk.StringVar()

        # Scale window/rows for high-DPI screens (Tk reports pixels per point).
        try:
            self.k = max(1.0, float(self.tk.call("tk", "scaling")) / (96 / 72))
        except tk.TclError:
            self.k = 1.0
        self.geometry(f"{int(1180 * self.k)}x{int(740 * self.k)}")
        self.minsize(int(980 * self.k), int(600 * self.k))
        self._style()
        self._build()
        self.refresh_ports()
        self.refresh_backups()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if demo:
            self._log(self.t("demo_on"))

    # ---------- helpers ----------

    def t(self, key: str, **kw) -> str:
        s = STRINGS[self.lang][key]
        return s.format(**kw) if kw else s

    def _style(self) -> None:
        st = ttk.Style(self)
        if "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        st.configure("Treeview", rowheight=int(26 * self.k), font=("Segoe UI", 10))
        st.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        st.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 6))
        st.configure("Head.TLabel", font=("Segoe UI", 10, "bold"))
        st.configure("Hint.TLabel", foreground="#666666")

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _error(self, text: str) -> None:
        self._log(f"✖ {text}")
        messagebox.showerror(self.t("error"), text, parent=self)

    # ---------- UI ----------

    def _build(self) -> None:
        for w in self.winfo_children():
            w.destroy()
        self.title(self.t("title"))
        self._build_menu()

        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text=self.t("port")).pack(side="left")
        self.cb_port = ttk.Combobox(top, textvariable=self.v_port, width=28, state="readonly")
        self.cb_port.pack(side="left", padx=(4, 2))
        ttk.Button(top, text=self.t("refresh"), command=self.refresh_ports).pack(side="left")
        ttk.Checkbutton(top, text=self.t("demo"), variable=self.v_demo,
                        command=self._on_demo).pack(side="left", padx=12)
        self.btn_write = ttk.Button(top, text=self.t("write"), style="Big.TButton",
                                    command=self.on_write)
        self.btn_write.pack(side="right")
        ttk.Checkbutton(top, text=self.t("batch"), variable=self.v_batch).pack(side="right", padx=8)
        self.btn_read = ttk.Button(top, text=self.t("read"), style="Big.TButton",
                                   command=self.on_read)
        self.btn_read.pack(side="right", padx=4)

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10)

        # channel table
        left = ttk.Frame(body)
        body.add(left, weight=3)
        cols = ("n", "rx", "tx", "rxt", "txt", "state")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="extended",
                                 height=16)
        widths = {"n": 44, "rx": 120, "tx": 120, "rxt": 110, "txt": 110, "state": 90}
        heads = {"n": "col_n", "rx": "col_rx", "tx": "col_tx", "rxt": "col_rxt",
                 "txt": "col_txt", "state": "col_state"}
        for c in cols:
            self.tree.heading(c, text=self.t(heads[c]))
            self.tree.column(c, width=int(widths[c] * self.k), anchor="center", stretch=c != "n")
        self.tree.tag_configure("changed", background="#fff3c4")
        self.tree.tag_configure("odd", background="#f6f8fa")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        ttk.Label(left, textvariable=self.v_ident, style="Hint.TLabel").pack(anchor="w", pady=(4, 0))

        # right side
        nb = ttk.Notebook(body)
        body.add(nb, weight=2)
        nb.add(self._build_editor(nb), text=self.t("tab_edit"))
        nb.add(self._build_backups(nb), text=self.t("tab_backups"))

        # bottom
        bottom = ttk.Frame(self, padding=(10, 6))
        bottom.pack(fill="x")
        self.pb = ttk.Progressbar(bottom, mode="determinate", length=260)
        self.pb.pack(side="left")
        ttk.Label(bottom, textvariable=self.v_status).pack(side="left", padx=10)
        logf = ttk.Frame(self, padding=(10, 0, 10, 10))
        logf.pack(fill="x")
        self.log = tk.Text(logf, height=6, state="disabled", font=("Consolas", 9),
                           background="#fbfbfb", relief="solid", borderwidth=1)
        self.log.pack(fill="x")

        self.v_status.set(self.t("ready"))
        self._fill_table()
        self._set_busy(self.busy)

    def _build_menu(self) -> None:
        m = tk.Menu(self)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label=self.t("menu_open"), command=self.on_open)
        f.add_command(label=self.t("menu_save"), command=self.on_save)
        f.add_separator()
        f.add_command(label=self.t("menu_folder"), command=lambda: _open_folder(self.store.folder))
        f.add_separator()
        f.add_command(label=self.t("menu_exit"), command=self._on_close)
        m.add_cascade(label=self.t("menu_file"), menu=f)
        lg = tk.Menu(m, tearoff=False)
        lg.add_command(label="Русский", command=lambda: self._set_lang("ru"))
        lg.add_command(label="English", command=lambda: self._set_lang("en"))
        m.add_cascade(label=self.t("menu_lang"), menu=lg)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label=self.t("menu_about"),
                      command=lambda: messagebox.showinfo(APP_NAME, self.t("about", ver=__version__),
                                                          parent=self))
        m.add_cascade(label=self.t("menu_help"), menu=h)
        self.config(menu=m)

    def _build_editor(self, parent) -> ttk.Frame:
        fr = ttk.Frame(parent, padding=12)
        tones = all_tone_names()
        freqs = [f"{f:.5f}" for f in PMR446]
        ttk.Label(fr, textvariable=self.v_sel, style="Head.TLabel").grid(row=0, column=0,
                                                                        columnspan=2, sticky="w")
        r = 1
        ttk.Label(fr, text=self.t("rx_freq")).grid(row=r, column=0, sticky="w", pady=(10, 2))
        ttk.Combobox(fr, textvariable=self.v_rx, values=freqs, width=16).grid(
            row=r + 1, column=0, sticky="w")
        ttk.Checkbutton(fr, text=self.t("tx_same"), variable=self.v_txsame,
                        command=self._sync_same).grid(row=r + 2, column=0, sticky="w", pady=(6, 0))
        ttk.Label(fr, text=self.t("tx_freq")).grid(row=r + 3, column=0, sticky="w", pady=(6, 2))
        self.e_tx = ttk.Combobox(fr, textvariable=self.v_tx, values=freqs, width=16)
        self.e_tx.grid(row=r + 4, column=0, sticky="w")

        ttk.Label(fr, text=self.t("rx_tone")).grid(row=r, column=1, sticky="w", pady=(10, 2), padx=(20, 0))
        ttk.Combobox(fr, textvariable=self.v_rxt, values=tones, width=12).grid(
            row=r + 1, column=1, sticky="w", padx=(20, 0))
        ttk.Checkbutton(fr, text=self.t("tone_same"), variable=self.v_tsame,
                        command=self._sync_same).grid(row=r + 2, column=1, sticky="w",
                                                      pady=(6, 0), padx=(20, 0))
        ttk.Label(fr, text=self.t("tx_tone")).grid(row=r + 3, column=1, sticky="w", pady=(6, 2), padx=(20, 0))
        self.e_txt = ttk.Combobox(fr, textvariable=self.v_txt, values=tones, width=12)
        self.e_txt.grid(row=r + 4, column=1, sticky="w", padx=(20, 0))
        ttk.Label(fr, text=self.t("hint_tones"), style="Hint.TLabel", wraplength=360).grid(
            row=r + 5, column=0, columnspan=2, sticky="w", pady=(8, 0))

        ttk.Button(fr, text=self.t("apply"), command=self.on_apply).grid(
            row=r + 6, column=0, columnspan=2, sticky="we", pady=(12, 0))

        ttk.Separator(fr).grid(row=r + 7, column=0, columnspan=2, sticky="we", pady=14)
        ttk.Label(fr, text=self.t("quick"), style="Head.TLabel").grid(row=r + 8, column=0, sticky="w")
        ttk.Button(fr, text=self.t("all_private"), command=self.on_apply_all).grid(
            row=r + 9, column=0, columnspan=2, sticky="we", pady=(6, 0))
        ttk.Button(fr, text=self.t("random_private"), command=self.on_pick_free).grid(
            row=r + 10, column=0, columnspan=2, sticky="we", pady=(6, 0))
        ttk.Button(fr, text=self.t("revert"), command=self.on_revert).grid(
            row=r + 11, column=0, columnspan=2, sticky="we", pady=(6, 0))
        fr.columnconfigure(1, weight=1)
        self._sync_same()
        return fr

    def _build_backups(self, parent) -> ttk.Frame:
        fr = ttk.Frame(parent, padding=8)
        cols = ("date", "reason", "sum")
        self.btree = ttk.Treeview(fr, columns=cols, show="headings", selectmode="browse", height=12)
        for c, key, w in (("date", "b_date", 105), ("reason", "b_reason", 105), ("sum", "b_sum", 290)):
            self.btree.heading(c, text=self.t(key))
            self.btree.column(c, width=int(w * self.k), anchor="w")
        self.btree.tag_configure("first", foreground="#1a7f37")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.btree.yview)
        self.btree.configure(yscrollcommand=sb.set)
        self.btree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.btree.bind("<Double-1>", lambda e: self.on_backup_open())
        btns = ttk.Frame(fr)
        btns.grid(row=1, column=0, columnspan=2, sticky="we", pady=(8, 0))
        ttk.Button(btns, text=self.t("b_open"), command=self.on_backup_open).pack(fill="x")
        ttk.Button(btns, text=self.t("b_restore"), command=self.on_backup_restore).pack(fill="x", pady=4)
        row = ttk.Frame(btns)
        row.pack(fill="x")
        ttk.Button(row, text=self.t("b_saveas"), command=self.on_backup_saveas).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text=self.t("b_folder"),
                   command=lambda: _open_folder(self.store.folder)).pack(
            side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Label(fr, text=f"● {self.t('b_first')}", foreground="#1a7f37").grid(
            row=2, column=0, sticky="w", pady=(6, 0))
        fr.rowconfigure(0, weight=1)
        fr.columnconfigure(0, weight=1)
        return fr

    # ---------- table / editor ----------

    def _fill_table(self) -> None:
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        if self.image is None:
            self.v_sel.set(self.t("no_image"))
            return
        changed = {i for i, _, _ in diff_channels(self.base, self.image)} if self.base else set()
        for i, ch in enumerate(self.image.channels()):
            tags = ["changed"] if i in changed else (["odd"] if i % 2 else [])
            self.tree.insert("", "end", iid=str(i), tags=tags, values=(
                i + 1, format_freq(ch.rx), format_freq(ch.tx), ch.rx_tone, ch.tx_tone,
                self.t("changed") if i in changed else ""))
        keep = [s for s in sel if self.tree.exists(s)]
        if keep:
            self.tree.selection_set(keep)
        else:
            self.tree.selection_set("0")

    def _selected(self) -> list[int]:
        return sorted(int(s) for s in self.tree.selection())

    def _on_select(self, _e=None) -> None:
        idx = self._selected()
        self.v_sel.set(self.t("selected", n=len(idx)))
        if not idx or self.image is None:
            return
        ch = self.image.channel(idx[0])
        self.v_rx.set(format_freq(ch.rx))
        self.v_tx.set(format_freq(ch.tx))
        self.v_rxt.set(ch.rx_tone)
        self.v_txt.set(ch.tx_tone)
        self.v_txsame.set(ch.rx == ch.tx)
        self.v_tsame.set(ch.rx_tone == ch.tx_tone)
        self._sync_same()

    def _sync_same(self) -> None:
        self.e_tx.configure(state="disabled" if self.v_txsame.get() else "normal")
        self.e_txt.configure(state="disabled" if self.v_tsame.get() else "normal")

    def _editor_values(self) -> tuple[float, float, str, str] | None:
        try:
            rx = parse_freq(self.v_rx.get())
            tx = rx if self.v_txsame.get() else parse_freq(self.v_tx.get())
            rxt = normalize_tone(self.v_rxt.get())
            txt = rxt if self.v_tsame.get() else normalize_tone(self.v_txt.get())
        except CodecError as e:
            messagebox.showerror(self.t("bad_value"), str(e), parent=self)
            return None
        return rx, tx, rxt, txt

    def _apply_to(self, indexes: list[int]) -> None:
        if self.image is None:
            self._error(self.t("no_image"))
            return
        vals = self._editor_values()
        if vals is None:
            return
        rx, tx, rxt, txt = vals
        for i in indexes:
            old = self.image.channel(i)
            self.image.set_channel(i, Channel(rx, tx, rxt, txt, old.tail))
        self._fill_table()
        self.tree.selection_set([str(i) for i in indexes])

    def on_apply(self) -> None:
        self._apply_to(self._selected())

    def on_apply_all(self) -> None:
        self._apply_to(list(range(CH_COUNT)))
        self.tree.selection_set("0")

    def on_pick_free(self) -> None:
        if self.image is None:
            self._error(self.t("no_image"))
            return
        reference = RadioImage(factory_memory())
        used_f = {c.rx for c in reference.channels()} | {c.rx for c in self.image.channels()}
        used_t = {c.rx_tone for c in reference.channels()}
        freq = random.choice([f for f in PMR446 if f not in used_f] or PMR446)
        tone = random.choice([t for t in all_tone_names()
                              if t.startswith("D") and t.endswith("N") and t not in used_t])
        self.v_rx.set(f"{freq:.5f}")
        self.v_rxt.set(tone)
        self.v_txsame.set(True)
        self.v_tsame.set(True)
        self._sync_same()
        self._log(self.t("picked", freq=f"{freq:.5f}", tone=tone))

    def on_revert(self) -> None:
        if self.base is not None:
            self.image = self.base.copy()
            self._fill_table()
            self._on_select()

    def _has_unsaved(self) -> bool:
        return (self.image is not None and self.base is not None
                and bool(diff_channels(self.base, self.image)))

    # ---------- ports / settings ----------

    def refresh_ports(self) -> None:
        ports = list_serial_ports()
        values = [f"{dev} — {desc}" if desc else dev for dev, desc in ports]
        self.cb_port.configure(values=values)
        cur = self.v_port.get().split(" ")[0]
        match = [v for v in values if v.split(" ")[0] == cur]
        if match:
            self.v_port.set(match[0])
        elif values:
            self.v_port.set(values[0])
        self._on_demo()

    def _on_demo(self) -> None:
        self.cb_port.configure(state="disabled" if self.v_demo.get() else "readonly")

    def _set_lang(self, lang: str) -> None:
        self.lang = lang
        self.settings["lang"] = lang
        _save_settings(self.settings)
        log_text = self.log.get("1.0", "end").rstrip("\n")
        self._build()
        self.refresh_ports()
        self.refresh_backups()
        if self.image is not None and self.ident:
            self.v_ident.set(self.t("ident", model=self.image.model_string() or "?",
                                    ident=self.ident.hex(" ")))
        if log_text:
            self._log(log_text)

    def _port_factory(self):
        if self.v_demo.get():
            return self.emulator.open
        port = self.v_port.get().split(" ")[0]
        if not port:
            try:
                import serial  # noqa: F401
            except ImportError:
                raise RadioError(self.t("no_pyserial")) from None
            raise RadioError(self.t("no_port"))
        self.settings["port"] = port
        _save_settings(self.settings)
        return serial_port_factory(port)

    def _on_close(self) -> None:
        if self.busy:
            return
        self.destroy()

    # ---------- background work ----------

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (getattr(self, "btn_read", None), getattr(self, "btn_write", None)):
            if b is not None:
                b.configure(state=state)
        self.configure(cursor="watch" if busy else "")

    def _run(self, status_key: str, work, done) -> None:
        """Run work(progress) in a thread; call done(result) on the UI thread."""
        if self.busy:
            return
        try:
            factory = self._port_factory()
        except RadioError as e:
            self._error(str(e))
            return
        self._set_busy(True)
        self.v_status.set(self.t(status_key))
        self.pb.configure(value=0)

        def progress(n, total):
            self.q.put(("progress", n, total))

        def runner():
            try:
                res = work(factory, progress)
                self.q.put(("done", done, res))
            except Exception as e:   # noqa: BLE001 — shown to the user
                self.q.put(("error", e))

        threading.Thread(target=runner, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    self.pb.configure(maximum=msg[2], value=msg[1])
                elif msg[0] == "status":
                    self.v_status.set(self.t(msg[1]))
                elif msg[0] == "log":
                    self._log(msg[1])
                elif msg[0] == "done":
                    self._set_busy(False)
                    self.v_status.set(self.t("ready"))
                    msg[1](msg[2])
                elif msg[0] == "error":
                    self._set_busy(False)
                    self.v_status.set(self.t("ready"))
                    self._error(str(msg[1]))
                    self.batch_count = 0
        except queue.Empty:
            pass
        self.after(80, self._poll)

    # ---------- read ----------

    def on_read(self) -> None:
        if self._has_unsaved() and not messagebox.askyesno(APP_NAME, self.t("unsaved_q"), parent=self):
            return

        def work(factory, progress):
            img, ident = read_image(factory, progress)
            b = self.store.save(img, "read", ident)
            return img, ident, b

        def done(res):
            img, ident, b = res
            self._set_radio(img, ident)
            self._log(self.t("read_ok", name=b.path.name))
            self.refresh_backups()

        self._run("reading", work, done)

    def _set_radio(self, img: RadioImage, ident: bytes) -> None:
        self.base = img.copy()
        self.image = img.copy()
        self.ident = ident
        self.v_ident.set(self.t("ident", model=img.model_string() or "?", ident=ident.hex(" ")))
        self._fill_table()
        self._on_select()

    # ---------- write ----------

    def on_write(self) -> None:
        if self.image is None:
            self._error(self.t("no_image"))
            return
        problems = self.image.validate()
        if problems:
            self._error(self.t("invalid", list="\n".join(problems)))
            return
        self._write_flow(self.image.copy(), "before-write", ask=True)

    def _write_flow(self, target: RadioImage, backup_reason: str, ask: bool) -> None:
        """read radio -> backup -> confirm diff -> write -> read back -> verify -> backup."""

        def stage1(factory, progress):
            current, ident = read_image(factory, progress)
            b = self.store.save(current, backup_reason, ident)
            return current, ident, b

        def after_stage1(res):
            current, ident, b = res
            self._log(self.t("log_backup", name=b.path.name))
            self.refresh_backups()
            new = current.with_channels_from(target)
            changes = diff_channels(current, new)
            if not changes:
                self._set_radio(current, ident)
                messagebox.showinfo(APP_NAME, self.t("nothing"), parent=self)
                self._maybe_next(target)
                return
            if ask and not self._confirm(changes):
                return
            self._run("writing", lambda f, p: stage2(f, p, new), after_stage2)

        def stage2(factory, progress, new):
            write_image(factory, new, progress)
            self.q.put(("status", "verifying"))
            back, ident = read_image(factory, progress)
            bad = verify(new, back)
            b = self.store.save(back, "after-write", ident)
            return back, ident, bad, b

        def after_stage2(res):
            back, ident, bad, b = res
            self._set_radio(back, ident)
            self.refresh_backups()
            if bad:
                self._error(self.t("write_bad", n=len(bad)))
                self.batch_count = 0
                return
            self._log(self.t("log_written", n=len(range(0, 0x3F0, 8))))
            self.batch_count += 1
            if self.v_batch.get():
                self._maybe_next(target)
            else:
                messagebox.showinfo(APP_NAME, self.t("write_ok"), parent=self)

        self._run("reading", stage1, after_stage1)

    def _maybe_next(self, target: RadioImage) -> None:
        if not self.v_batch.get():
            return
        if messagebox.askyesno(APP_NAME, self.t("next_radio"), parent=self):
            self._write_flow(target, "before-write", ask=False)
        else:
            self._log(self.t("batch_done", n=self.batch_count))
            self.batch_count = 0

    def _confirm(self, changes) -> bool:
        win = tk.Toplevel(self)
        win.title(self.t("confirm_title"))
        win.transient(self)
        win.grab_set()
        fr = ttk.Frame(win, padding=14)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, text=self.t("confirm_head", n=len(changes)), style="Head.TLabel").pack(anchor="w")
        txt = tk.Text(fr, width=70, height=min(18, len(changes) + 1), font=("Consolas", 10),
                      relief="solid", borderwidth=1)
        for i, old, new in changes:
            txt.insert("end", f"#{i + 1:>2}  {old.describe():<26} →  {new.describe()}\n")
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, pady=8)
        ttk.Label(fr, text=self.t("confirm_note"), style="Hint.TLabel").pack(anchor="w")
        result = {"ok": False}

        def ok():
            result["ok"] = True
            win.destroy()

        btns = ttk.Frame(fr)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text=self.t("write"), style="Big.TButton", command=ok).pack(side="right")
        ttk.Button(btns, text="Отмена" if self.lang == "ru" else "Cancel",
                   command=win.destroy).pack(side="right", padx=6)
        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_width()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - win.winfo_height()) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        win.wait_window()
        return result["ok"]

    # ---------- files ----------

    def on_open(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("Radio image", "*.bin"), ("*", "*")])
        if not path:
            return
        try:
            img = RadioImage.load(path)
        except (OSError, ValueError) as e:
            self._error(str(e))
            return
        self.image = img
        if self.base is None:
            self.base = img.copy()
        self._fill_table()
        self._on_select()

    def on_save(self) -> None:
        if self.image is None:
            self._error(self.t("no_image"))
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".bin",
                                            filetypes=[("Radio image", "*.bin")])
        if path:
            self.image.save(path)

    # ---------- backups ----------

    def refresh_backups(self) -> None:
        self.btree.delete(*self.btree.get_children())
        self._backups = self.store.list()
        reasons = STRINGS[self.lang]["reasons"]
        for n, b in enumerate(self._backups):
            tags = ["first"] if n == len(self._backups) - 1 else []
            self.btree.insert("", "end", iid=str(n), tags=tags, values=(
                f"{b.created:%d.%m %H:%M:%S}", reasons.get(b.reason, b.reason), self._summary(b)))

    def _summary(self, b: Backup) -> str:
        try:
            chans = b.load().channels()
        except (OSError, ValueError):
            return "?"
        descs = [c.describe() for c in chans]
        if len(set(descs)) == 1:
            return f"{descs[0]} ×{len(descs)}"
        return self.t("b_mixed", first=descs[0], n=len(set(descs)) - 1)

    def _selected_backup(self) -> Backup | None:
        sel = self.btree.selection()
        if not sel:
            return None
        return self._backups[int(sel[0])]

    def on_backup_open(self) -> None:
        b = self._selected_backup()
        if b is None:
            return
        if self._has_unsaved() and not messagebox.askyesno(APP_NAME, self.t("unsaved_q"), parent=self):
            return
        try:
            img = b.load()
        except (OSError, ValueError) as e:
            self._error(str(e))
            return
        self.image = img
        if self.base is None:
            self.base = img.copy()
        self._fill_table()
        self._on_select()

    def on_backup_restore(self) -> None:
        b = self._selected_backup()
        if b is None:
            return
        if not messagebox.askyesno(APP_NAME, self.t("restore_q", when=f"{b.created:%d.%m.%Y %H:%M}",
                                                      sum=self._summary(b)), parent=self):
            return
        try:
            img = b.load()
        except (OSError, ValueError) as e:
            self._error(str(e))
            return
        self._write_flow(img, "before-restore", ask=False)

    def on_backup_saveas(self) -> None:
        b = self._selected_backup()
        if b is None:
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".bin",
                                            initialfile=b.path.name,
                                            filetypes=[("Radio image", "*.bin")])
        if path:
            Path(path).write_bytes(b.path.read_bytes())


def main(demo: bool = False) -> int:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    app = App(demo=demo)
    app.mainloop()
    return 0
