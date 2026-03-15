#!/usr/bin/env python3
"""
fm.py — Terminal File Manager  (macOS / POSIX)
Two-panel, Midnight-Commander style.

NAVIGATION
  ↑ ↓  /  k j      move cursor
  PgUp PgDn        scroll page
  Home / End       first / last
  Enter            open directory / follow symlink
  Backspace        go to parent directory
  Tab              switch active panel
  .                toggle hidden files
  R                reload / refresh both panels

SELECTION
  Space            toggle select (cursor does NOT move)
  a / F7           select all  (again = deselect all)
  Escape           clear all selections

CLIPBOARD  (copy-then-paste workflow)
  y                yank  – copy file paths to clipboard
  x                cut   – mark for move on paste
  p                paste – paste clipboard here (skip conflicts)
  P                paste – paste clipboard here (auto-rename conflicts)

DIRECT PANEL OPERATIONS
  F5 / c           copy selected → other panel
  F6 / m           move selected → other panel
  F2 / r           rename item under cursor
  F8 / n           create new directory
  D / Delete       delete selected items (with confirmation)
  s                open macOS Terminal at current directory

OTHER
  q / F10          quit
"""

import curses
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

# ── colour pair indices ──────────────────────────────────────────────────────
C_NORMAL   = 1
C_HDR_ACT  = 2    # active panel header
C_HDR_INA  = 3    # inactive panel header
C_DIR      = 4    # directory entry
C_LINK     = 5    # symlink entry
C_EXEC     = 6    # executable entry
C_SEL      = 7    # selected row (no cursor)
C_CUR      = 8    # cursor row (not selected)
C_CUR_SEL  = 9    # cursor + selected
C_PARENT   = 10   # ".." row
C_STATUS   = 11   # status bar
C_KEY      = 12   # keybind key label
C_KEYDESC  = 13   # keybind description
C_MSG_OK   = 14   # toast – success
C_MSG_ERR  = 15   # toast – error
C_DIALOG   = 16   # dialog background
C_BTN      = 17   # dialog button
C_BTN_SEL  = 18   # dialog button selected
C_CLIP     = 19   # clipboard badge (yank)
C_CUT      = 20   # clipboard badge (cut)

HIDDEN_SHOW = False


# ── small utilities ───────────────────────────────────────────────────────────

def fmt_size(n: int) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024:
            return f"{n:>5}{unit}"
        n //= 1024
    return f"{n:>5}P"

def fmt_time(ts: float) -> str:
    return time.strftime("%b %d %H:%M", time.localtime(ts))

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def safe_lstat(path: Path):
    try:
        return path.lstat()
    except OSError:
        return None

def is_exec(path: Path) -> bool:
    try:
        m = path.stat().st_mode
        return bool(m & 0o111) and stat.S_ISREG(m)
    except OSError:
        return False

def is_dir_safe(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


# ── inline input ─────────────────────────────────────────────────────────────

def input_line(stdscr, prompt: str, prefill: str = "") -> str | None:
    """Single-line text input drawn on the last row. Returns None on Escape."""
    sh, sw = stdscr.getmaxyx()
    y      = sh - 1
    buf    = list(prefill)
    pos    = len(buf)
    curses.curs_set(1)

    while True:
        stdscr.move(y, 0)
        stdscr.clrtoeol()
        display = prompt + "".join(buf)
        stdscr.addstr(y, 0, display[:sw - 1],
                      curses.color_pair(C_STATUS) | curses.A_BOLD)
        stdscr.move(y, min(len(prompt) + pos, sw - 2))
        stdscr.refresh()

        k = stdscr.getch()
        if k == 27:
            curses.curs_set(0); return None
        elif k in (10, 13, curses.KEY_ENTER):
            curses.curs_set(0); return "".join(buf).strip()
        elif k in (curses.KEY_BACKSPACE, 127, 8):
            if pos > 0:
                buf.pop(pos - 1); pos -= 1
        elif k == curses.KEY_DC:
            if pos < len(buf): buf.pop(pos)
        elif k == curses.KEY_LEFT:
            pos = clamp(pos - 1, 0, len(buf))
        elif k == curses.KEY_RIGHT:
            pos = clamp(pos + 1, 0, len(buf))
        elif k == curses.KEY_HOME:
            pos = 0
        elif k == curses.KEY_END:
            pos = len(buf)
        elif 32 <= k < 256:
            buf.insert(pos, chr(k)); pos += 1


# ── Panel ─────────────────────────────────────────────────────────────────────

class Panel:
    def __init__(self, start_path: str):
        self.path      = Path(start_path).resolve()
        self.cursor    = 0
        self.offset    = 0
        self.selected: set[str]  = set()
        self.entries:  list[Path] = []
        self.load()

    # ── filesystem ──────────────────────────────────────────────────────────

    def load(self):
        entries = []
        try:
            with os.scandir(self.path) as it:
                for e in it:
                    try:
                        if not HIDDEN_SHOW and e.name.startswith("."):
                            continue
                        entries.append(Path(e.path))
                    except OSError:
                        pass
            entries.sort(key=lambda p: (not is_dir_safe(p), p.name.lower()))
        except (PermissionError, OSError):
            pass
        self.entries = entries
        self.cursor  = clamp(self.cursor, 0, max(0, len(self.entries) - 1))
        # keep only valid selections
        names = {p.name for p in entries}
        self.selected &= names

    def full_list(self) -> list:
        if self.path.parent != self.path:
            return [None] + self.entries   # None == ".."
        return list(self.entries)

    def current_item(self):
        lst = self.full_list()
        if 0 <= self.cursor < len(lst):
            return lst[self.cursor]
        return None

    def get_targets(self) -> list[Path]:
        if self.selected:
            return [self.path / n for n in sorted(self.selected)]
        item = self.current_item()
        if item is not None:
            return [item]
        return []

    # ── navigation ──────────────────────────────────────────────────────────

    def move(self, delta: int, listh: int):
        lst = self.full_list()
        self.cursor = clamp(self.cursor + delta, 0, max(0, len(lst) - 1))
        self._fix_scroll(listh)

    def move_to(self, idx: int, listh: int):
        lst = self.full_list()
        self.cursor = clamp(idx, 0, max(0, len(lst) - 1))
        self._fix_scroll(listh)

    def _fix_scroll(self, listh: int):
        if self.cursor < self.offset:
            self.offset = self.cursor
        elif self.cursor >= self.offset + listh:
            self.offset = self.cursor - listh + 1

    def enter(self, listh: int) -> bool:
        item = self.current_item()
        if item is None:
            old = self.path.name
            self.path = self.path.parent
            self.selected.clear()
            self.load()
            for i, e in enumerate(self.full_list()):
                if e is not None and e.name == old:
                    self.cursor = i; break
            else:
                self.cursor = 0
            self.offset = 0
            self._fix_scroll(listh)
            return True
        try:
            resolved = item.resolve()
            if resolved.is_dir():
                self.path = resolved
                self.cursor = 0; self.offset = 0
                self.selected.clear()
                self.load()
                return True
        except OSError:
            pass
        return False

    def go_parent(self, listh: int):
        if self.path.parent == self.path:
            return
        old = self.path.name
        self.path = self.path.parent
        self.selected.clear()
        self.load()
        for i, e in enumerate(self.full_list()):
            if e is not None and e.name == old:
                self.cursor = i; break
        else:
            self.cursor = 0
        self.offset = 0
        self._fix_scroll(listh)

    def toggle_select(self):
        """Toggle selection on cursor item. Cursor does NOT move."""
        item = self.current_item()
        if item is None:
            return
        n = item.name
        if n in self.selected:
            self.selected.discard(n)
        else:
            self.selected.add(n)

    def select_all(self):
        if len(self.selected) == len(self.entries):
            self.selected.clear()
        else:
            self.selected = {p.name for p in self.entries}


# ── Clipboard ─────────────────────────────────────────────────────────────────

class Clipboard:
    def __init__(self):
        self.paths:  list[Path] = []
        self.is_cut: bool       = False

    def yank(self, paths: list[Path], cut: bool = False):
        self.paths  = list(paths)
        self.is_cut = cut

    def clear(self):
        self.paths  = []
        self.is_cut = False

    @property
    def empty(self) -> bool:
        return len(self.paths) == 0


# ── Dialog ────────────────────────────────────────────────────────────────────

def confirm_dialog(stdscr, title: str, lines: list[str],
                   buttons=("Cancel", "OK"), default: int = 1) -> int:
    """Draw a modal dialog. Returns button index or -1 for Escape."""
    sh, sw = stdscr.getmaxyx()
    content_w = max((len(l) for l in lines), default=20)
    w  = clamp(content_w + 6, 52, sw - 4)
    h  = len(lines) + 6
    y0 = clamp((sh - h) // 2, 0, sh - h)
    x0 = clamp((sw - w) // 2, 0, sw - w)

    win = curses.newwin(h, w, y0, x0)
    sel = default

    def render():
        win.erase()
        win.bkgd(" ", curses.color_pair(C_DIALOG))
        win.box()
        ts = f" {title} "
        win.addstr(0, clamp((w - len(ts)) // 2, 1, w - 2),
                   ts, curses.color_pair(C_DIALOG) | curses.A_BOLD)
        for i, line in enumerate(lines):
            try:
                win.addstr(i + 1, 2, line[:w - 4], curses.color_pair(C_DIALOG))
            except curses.error:
                pass
        bx = 2
        for bi, btn in enumerate(buttons):
            label = f"[ {btn} ]"
            attr  = (curses.color_pair(C_BTN_SEL) | curses.A_BOLD
                     if bi == sel else curses.color_pair(C_BTN))
            try:
                win.addstr(h - 2, bx, label, attr)
            except curses.error:
                pass
            bx += len(label) + 2
        win.refresh()

    while True:
        render()
        k = stdscr.getch()
        if k == curses.KEY_LEFT:
            sel = max(0, sel - 1)
        elif k == curses.KEY_RIGHT:
            sel = min(len(buttons) - 1, sel + 1)
        elif k == ord("\t"):
            sel = (sel + 1) % len(buttons)
        elif k in (10, 13, curses.KEY_ENTER):
            win.erase(); win.refresh(); return sel
        elif k == 27:
            win.erase(); win.refresh(); return -1


# ── App ───────────────────────────────────────────────────────────────────────

class App:
    def __init__(self, stdscr):
        self.scr       = stdscr
        self.active    = 0
        self.clipboard = Clipboard()
        self._msg      = ""
        self._msg_err  = False
        self._msg_ts   = 0.0

        home = Path.home()
        dl   = home / "Downloads"
        self.panels = [
            Panel(str(home)),
            Panel(str(dl) if dl.is_dir() else str(home)),
        ]

        self._init_colors()
        curses.curs_set(0)
        self.scr.timeout(400)

    # ── colours ─────────────────────────────────────────────────────────────

    def _init_colors(self):
        curses.start_color()
        curses.use_default_colors()
        bg = -1
        W, K, C, B, Y, G, R, M = (
            curses.COLOR_WHITE, curses.COLOR_BLACK,
            curses.COLOR_CYAN,  curses.COLOR_BLUE,
            curses.COLOR_YELLOW, curses.COLOR_GREEN,
            curses.COLOR_RED,   curses.COLOR_MAGENTA,
        )
        pairs = [
            (C_NORMAL,  W,  bg),
            (C_HDR_ACT, K,  C),
            (C_HDR_INA, W,  B),
            (C_DIR,     C,  bg),
            (C_LINK,    M,  bg),
            (C_EXEC,    G,  bg),
            (C_SEL,     Y,  bg),
            (C_CUR,     K,  W),
            (C_CUR_SEL, Y,  W),
            (C_PARENT,  W,  bg),
            (C_STATUS,  K,  C),
            (C_KEY,     K,  G),
            (C_KEYDESC, K,  W),
            (C_MSG_OK,  G,  bg),
            (C_MSG_ERR, R,  bg),
            (C_DIALOG,  W,  B),
            (C_BTN,     W,  B),
            (C_BTN_SEL, K,  C),
            (C_CLIP,    K,  Y),
            (C_CUT,     K,  R),
        ]
        for idx, fg, bg2 in pairs:
            curses.init_pair(idx, fg, bg2)

    # ── layout ───────────────────────────────────────────────────────────────

    def _layout(self):
        sh, sw  = self.scr.getmaxyx()
        pw      = sw // 2
        lw, rw  = pw, sw - pw
        keybary = sh - 3    # 2-line keybar at very bottom
        statusy = sh - 4
        listh   = max(1, statusy - 2)
        return sh, sw, lw, rw, statusy, keybary, listh

    # ── drawing ──────────────────────────────────────────────────────────────

    def _draw_panel(self, pidx: int, x0: int, w: int, listh: int):
        scr    = self.scr
        panel  = self.panels[pidx]
        active = (pidx == self.active)
        clip   = self.clipboard
        clip_set = set(clip.paths)

        hattr = curses.color_pair(C_HDR_ACT if active else C_HDR_INA) | curses.A_BOLD

        # header: path
        path_s = str(panel.path)
        if len(path_s) > w - 3:
            path_s = "…" + path_s[-(w - 4):]
        try:
            scr.addstr(0, x0, f" {path_s} ".ljust(w)[:w], hattr)
        except curses.error:
            pass

        # column labels
        name_w = max(10, w - 25)
        col    = f" {'NAME':<{name_w}} {'SIZE':>6}  {'MODIFIED':<14}"
        try:
            scr.addstr(1, x0, col[:w], curses.color_pair(C_HDR_ACT if active else C_HDR_INA))
        except curses.error:
            pass

        lst     = panel.full_list()
        visible = lst[panel.offset: panel.offset + listh]

        for row, item in enumerate(visible):
            abs_idx   = panel.offset + row
            is_cursor = (abs_idx == panel.cursor)
            is_parent = (item is None)
            is_sel    = (not is_parent and item.name in panel.selected)
            in_clip   = (not is_parent and item in clip_set)

            if is_parent:
                name      = ".."
                type_ch   = " "
                size_s    = ""
                date_s    = ""
                base_attr = curses.color_pair(C_PARENT)
            else:
                name  = item.name
                st    = safe_lstat(item)
                is_ln = item.is_symlink()
                try:
                    is_d = item.is_dir()
                except OSError:
                    is_d = False

                if st:
                    size_s = "<DIR>" if is_d else fmt_size(st.st_size)
                    date_s = fmt_time(st.st_mtime)
                else:
                    size_s = " ????"; date_s = "???"

                if is_ln:
                    type_ch   = "@"
                    base_attr = curses.color_pair(C_LINK)
                elif is_d:
                    type_ch   = "/"
                    base_attr = curses.color_pair(C_DIR) | curses.A_BOLD
                elif is_exec(item):
                    type_ch   = "*"
                    base_attr = curses.color_pair(C_EXEC)
                else:
                    type_ch   = " "
                    base_attr = curses.color_pair(C_NORMAL)

            # selection / clipboard mark
            if in_clip and not is_parent:
                mark      = "%" if clip.is_cut else "#"
            elif is_sel:
                mark      = "*"
            else:
                mark      = " "

            # row colour
            if is_cursor:
                row_attr = curses.color_pair(C_CUR_SEL if is_sel else C_CUR) | curses.A_BOLD
            elif is_sel:
                row_attr = curses.color_pair(C_SEL) | curses.A_BOLD
            else:
                row_attr = base_attr

            name_field = (name + type_ch)[:name_w]
            line = f"{mark}{name_field:<{name_w}} {size_s:>6}  {date_s:<14}"
            line = line[:w]

            try:
                scr.addstr(2 + row, x0, line, row_attr)
            except curses.error:
                pass

        # blank remaining rows
        blank = " " * w
        for row in range(len(visible), listh):
            try:
                scr.addstr(2 + row, x0, blank[:w], curses.color_pair(C_NORMAL))
            except curses.error:
                pass

    def _draw_status(self, y: int, sw: int):
        panel  = self.panels[self.active]
        sel    = len(panel.selected)
        total  = len(panel.entries)
        clip   = self.clipboard

        try:
            free = fmt_size(shutil.disk_usage(str(panel.path)).free)
        except OSError:
            free = "  ???"

        sel_s  = f"  {sel} selected" if sel else ""
        clip_s = ""
        if not clip.empty:
            op     = "CUT" if clip.is_cut else "COPY"
            clip_s = f"  [{op}: {len(clip.paths)}]"

        left = f" {total} items  free:{free}{sel_s}{clip_s}"
        try:
            self.scr.addstr(y, 0, left.ljust(sw)[:sw], curses.color_pair(C_STATUS))
            # tint clipboard badge
            if clip_s:
                cattr = curses.color_pair(C_CUT if clip.is_cut else C_CLIP) | curses.A_BOLD
                cx    = len(left) - len(clip_s)
                self.scr.addstr(y, cx, clip_s[:sw - cx], cattr)
            # toast
            if self._msg and time.time() - self._msg_ts < 3.5:
                mattr = curses.color_pair(C_MSG_ERR if self._msg_err else C_MSG_OK) | curses.A_BOLD
                mx    = clamp((sw - len(self._msg)) // 2, 0, sw - 1)
                self.scr.addstr(y, mx, self._msg[:sw - mx], mattr)
            else:
                self._msg = ""
        except curses.error:
            pass

    def _draw_keybars(self, y: int, sw: int):
        row1 = [("SPC","Sel"),("a","SelAll"),("F5/c","Copy→"),("F6/m","Move→"),
                ("y","Yank"),("x","Cut"),("p","Paste"),("P","Paste+Rename")]
        row2 = [("Ent","Open"),("Bksp","Parent"),("Tab","Switch"),
                ("F2/r","Rename"),("F8/n","MkDir"),("D","Delete"),
                (".","Hidden"),("R","Reload"),("s","Shell"),("q","Quit")]

        def row(ry, pairs):
            try:
                self.scr.addstr(ry, 0, " " * sw, curses.color_pair(C_KEYDESC))
            except curses.error:
                pass
            cx = 0
            for key, desc in pairs:
                if cx >= sw - 2:
                    break
                ks = key; ds = desc + " "
                try:
                    self.scr.addstr(ry, cx, ks, curses.color_pair(C_KEY) | curses.A_BOLD)
                    cx += len(ks)
                    self.scr.addstr(ry, cx, ds, curses.color_pair(C_KEYDESC))
                    cx += len(ds)
                except curses.error:
                    break

        row(y,     row1)
        row(y + 1, row2)

    def redraw(self):
        sh, sw, lw, rw, statusy, keybary, listh = self._layout()
        self.scr.erase()
        self._draw_panel(0, 0,  lw, listh)
        self._draw_panel(1, lw, rw, listh)
        for r in range(listh + 2):
            try:
                self.scr.addstr(r, lw, "│", curses.color_pair(C_NORMAL))
            except curses.error:
                pass
        self._draw_status(statusy, sw)
        self._draw_keybars(keybary, sw)
        self.scr.refresh()

    # ── toast ────────────────────────────────────────────────────────────────

    def toast(self, msg: str, err: bool = False):
        self._msg     = f"  {msg}  "
        self._msg_err = err
        self._msg_ts  = time.time()

    # ── shortcuts ────────────────────────────────────────────────────────────

    def _src(self)   -> Panel: return self.panels[self.active]
    def _other(self) -> Panel: return self.panels[1 - self.active]

    # ── file operations ──────────────────────────────────────────────────────

    def _do_copy(self, files: list[Path], dest_dir: Path,
                 overwrite: bool = True,
                 rename_conflict: bool = False) -> list[str]:
        errs = []
        for f in files:
            dst = dest_dir / f.name
            if dst.exists():
                if rename_conflict:
                    dst = self._unique(dest_dir, f.name)
                elif not overwrite:
                    errs.append(f"'{f.name}' already exists — skipped")
                    continue
            try:
                if f.is_dir() and not f.is_symlink():
                    shutil.copytree(str(f), str(dst), symlinks=True,
                                    dirs_exist_ok=overwrite)
                else:
                    shutil.copy2(str(f), str(dst))
            except Exception as e:
                errs.append(str(e))
        return errs

    def _do_move(self, files: list[Path], dest_dir: Path,
                 rename_conflict: bool = False) -> list[str]:
        errs = []
        for f in files:
            dst = dest_dir / f.name
            if dst.exists():
                if rename_conflict:
                    dst = self._unique(dest_dir, f.name)
                else:
                    errs.append(f"'{f.name}' already exists — skipped")
                    continue
            try:
                shutil.move(str(f), str(dst))
            except Exception as e:
                errs.append(str(e))
        return errs

    @staticmethod
    def _unique(directory: Path, name: str) -> Path:
        stem, suf = Path(name).stem, Path(name).suffix
        i = 1
        while True:
            c = directory / f"{stem}_{i}{suf}"
            if not c.exists():
                return c
            i += 1

    # ── op: copy to other panel ──────────────────────────────────────────────

    def op_copy_to_other(self):
        src, dst = self._src(), self._other()
        files    = src.get_targets()
        if not files:
            self.toast("Nothing selected", err=True); return

        lines = [f"Copy {len(files)} item(s) to:", f"  {dst.path}", ""]
        lines += [f"  {f.name}" for f in files[:8]]
        if len(files) > 8: lines.append(f"  … +{len(files)-8} more")

        if confirm_dialog(self.scr, "Copy", lines, ("Cancel", "Copy"), 1) != 1:
            return
        errs = self._do_copy(files, dst.path, overwrite=False)
        src.selected.clear(); dst.load()
        if errs: self.toast(errs[0], err=True)
        else:    self.toast(f"Copied {len(files)} item(s) → {dst.path.name}")

    # ── op: move to other panel ──────────────────────────────────────────────

    def op_move_to_other(self):
        src, dst = self._src(), self._other()
        files    = src.get_targets()
        if not files:
            self.toast("Nothing selected", err=True); return

        lines = [f"Move {len(files)} item(s) to:", f"  {dst.path}", ""]
        lines += [f"  {f.name}" for f in files[:8]]
        if len(files) > 8: lines.append(f"  … +{len(files)-8} more")

        if confirm_dialog(self.scr, "Move", lines, ("Cancel", "Move"), 1) != 1:
            return
        errs = self._do_move(files, dst.path)
        src.selected.clear(); src.load(); dst.load()
        if errs: self.toast(errs[0], err=True)
        else:    self.toast(f"Moved {len(files)} item(s) → {dst.path.name}")

    # ── op: yank / cut ───────────────────────────────────────────────────────

    def op_yank(self, cut: bool = False):
        files = self._src().get_targets()
        if not files:
            self.toast("Nothing selected", err=True); return
        self.clipboard.yank(files, cut=cut)
        verb = "Cut" if cut else "Yanked"
        self.toast(f"{verb} {len(files)} item(s)  — press p to paste")

    # ── op: paste ────────────────────────────────────────────────────────────

    def op_paste(self, rename_conflict: bool = False):
        if self.clipboard.empty:
            self.toast("Clipboard is empty", err=True); return
        dst    = self._src()
        files  = [f for f in self.clipboard.paths if f.exists() or f.is_symlink()]
        is_cut = self.clipboard.is_cut

        if not files:
            self.toast("Clipboard files no longer exist", err=True)
            self.clipboard.clear(); return

        verb  = "Move" if is_cut else "Copy"
        lines = [f"{verb} {len(files)} item(s) here:", f"  {dst.path}", ""]
        lines += [f"  {f.name}" for f in files[:8]]
        if len(files) > 8: lines.append(f"  … +{len(files)-8} more")

        if confirm_dialog(self.scr, f"Paste ({verb})", lines, ("Cancel", "Paste"), 1) != 1:
            return

        if is_cut:
            errs = self._do_move(files, dst.path, rename_conflict)
            if not errs:
                self.clipboard.clear()
                for pnl in self.panels:
                    pnl.load()
            else:
                dst.load()
        else:
            errs = self._do_copy(files, dst.path,
                                  overwrite=not rename_conflict,
                                  rename_conflict=rename_conflict)
            dst.load()

        if errs: self.toast(errs[0], err=True)
        else:    self.toast(f"Pasted {len(files)} item(s)")

    # ── op: delete ───────────────────────────────────────────────────────────

    def op_delete(self):
        src   = self._src()
        files = src.get_targets()
        if not files:
            self.toast("Nothing selected", err=True); return

        lines = ["! This CANNOT be undone !", ""]
        lines += [f"  {f.name}" for f in files[:8]]
        if len(files) > 8: lines.append(f"  … +{len(files)-8} more")
        lines += ["", f"  Delete {len(files)} item(s)?"]

        if confirm_dialog(self.scr, "Delete", lines, ("Cancel", "DELETE"), 0) != 1:
            return

        errs = []
        for f in files:
            try:
                if f.is_dir() and not f.is_symlink():
                    shutil.rmtree(str(f))
                else:
                    f.unlink(missing_ok=True)
            except Exception as e:
                errs.append(str(e))

        src.selected.clear(); src.load()
        if errs: self.toast(errs[0], err=True)
        else:    self.toast(f"Deleted {len(files)} item(s)")

    # ── op: rename ───────────────────────────────────────────────────────────

    def op_rename(self):
        src  = self._src()
        item = src.current_item()
        if item is None:
            self.toast("Cannot rename '..'", err=True); return

        new_name = input_line(self.scr, "Rename → ", item.name)
        if not new_name or new_name == item.name:
            return
        dst = item.parent / new_name
        if dst.exists():
            self.toast(f"'{new_name}' already exists", err=True); return
        try:
            item.rename(dst)
            src.load()
            for i, e in enumerate(src.full_list()):
                if e is not None and e.name == new_name:
                    src.cursor = i; break
            self.toast(f"Renamed → {new_name}")
        except Exception as e:
            self.toast(str(e), err=True)

    # ── op: mkdir ────────────────────────────────────────────────────────────

    def op_mkdir(self):
        src  = self._src()
        name = input_line(self.scr, "New directory: ")
        if not name:
            return
        new_dir = src.path / name
        try:
            new_dir.mkdir(parents=True, exist_ok=False)
            src.load()
            for i, e in enumerate(src.full_list()):
                if e is not None and e.name == name:
                    src.cursor = i; break
            self.toast(f"Created {name}/")
        except Exception as e:
            self.toast(str(e), err=True)

    # ── op: open shell ───────────────────────────────────────────────────────

    def op_shell(self):
        cwd    = str(self._src().path)
        script = (
            'tell application "Terminal"\n'
            f'  do script "cd {shutil.quote(cwd)}"\n'
            '  activate\n'
            'end tell'
        )
        try:
            subprocess.Popen(["osascript", "-e", script])
            self.toast(f"Terminal opened at {self._src().path.name}")
        except Exception as e:
            self.toast(str(e), err=True)

    # ── event loop ───────────────────────────────────────────────────────────

    def run(self):
        while True:
            _, _, _, _, _, _, listh = self._layout()
            self.redraw()
            k = self.scr.getch()
            if k == -1:
                continue

            p = self.panels[self.active]

            if   k in (ord("q"), ord("Q"), curses.KEY_F10):
                break

            # navigation
            elif k in (curses.KEY_UP,    ord("k")): p.move(-1,      listh)
            elif k in (curses.KEY_DOWN,  ord("j")): p.move(1,       listh)
            elif k == curses.KEY_PPAGE:              p.move(-listh,  listh)
            elif k == curses.KEY_NPAGE:              p.move(listh,   listh)
            elif k == curses.KEY_HOME:               p.move_to(0,    listh)
            elif k == curses.KEY_END:
                p.move_to(len(p.full_list()) - 1, listh)

            # open / parent
            elif k in (10, 13, curses.KEY_ENTER):
                p.enter(listh)
            elif k in (curses.KEY_BACKSPACE, 127, 8):
                p.go_parent(listh)

            # switch panel
            elif k == ord("\t"):
                self.active = 1 - self.active

            # select — SPACE does NOT move cursor
            elif k == ord(" "):
                p.toggle_select()

            # select all
            elif k in (ord("a"), curses.KEY_F7):
                p.select_all()

            # clear selection
            elif k == 27:
                p.selected.clear()

            # toggle hidden
            elif k == ord("."):
                global HIDDEN_SHOW
                HIDDEN_SHOW = not HIDDEN_SHOW
                for pnl in self.panels: pnl.load()
                self.toast("Hidden: " + ("shown" if HIDDEN_SHOW else "hidden"))

            # reload
            elif k == ord("R"):
                for pnl in self.panels: pnl.load()
                self.toast("Reloaded")

            # copy / move to other panel
            elif k in (curses.KEY_F5, ord("c")): self.op_copy_to_other()
            elif k in (curses.KEY_F6, ord("m")): self.op_move_to_other()

            # clipboard
            elif k == ord("y"): self.op_yank(cut=False)
            elif k == ord("x"): self.op_yank(cut=True)
            elif k == ord("p"): self.op_paste(rename_conflict=False)
            elif k == ord("P"): self.op_paste(rename_conflict=True)

            # rename
            elif k in (curses.KEY_F2, ord("r")): self.op_rename()

            # mkdir
            elif k in (curses.KEY_F8, ord("n")): self.op_mkdir()

            # delete
            elif k in (curses.KEY_DC, ord("D")): self.op_delete()

            # shell
            elif k == ord("s"): self.op_shell()


# ── entry point ──────────────────────────────────────────────────────────────

def main(stdscr):
    App(stdscr).run()

if __name__ == "__main__":
    curses.wrapper(main)
