# About

**fm** is a terminal file manager for macOS and Linux, written in Python.

## Why fm?

Most file operations on the command line involve typing long paths, switching directories back and forth, or reaching for a GUI just to copy a few files. `fm` gives you a two-panel view of your filesystem — source on the left, destination on the right — so you can see both at once and act immediately.

It is intentionally minimal: one file, no dependencies, no installation beyond `python3 fm.py`.

## Design principles

**Keyboard first.** Every operation has a keybinding. Nothing requires a mouse.

**No surprises.** Destructive operations (delete, overwrite) always show a confirmation dialog. The clipboard shows a visible badge in the status bar. Cut files are marked `%` in the list so you never lose track of what is staged for a move.

**Standard library only.** `fm` uses nothing outside Python's stdlib — `curses`, `pathlib`, `shutil`, `os`. It runs on any macOS or Linux system with Python 3.10+ and no setup step.

**macOS aware.** Uses `os.scandir()` with per-entry error handling to navigate directories like `/Applications` that contain `.app` bundles and have mixed permission boundaries. Symlinks are followed correctly and displayed with `@`.

## What fm is not

- A replacement for `ranger`, `nnn`, or `lf` for users who want plugin ecosystems, image previews, or config files
- A GUI application — it lives entirely in the terminal
- Cross-platform in the GUI sense — it targets POSIX systems; Windows is not supported

## Stack

| Component | Technology |
|---|---|
| UI rendering | Python `curses` |
| File operations | `shutil`, `pathlib`, `os` |
| macOS integration | `osascript` (AppleScript via subprocess) |
| Language | Python 3.10+ |
| Dependencies | None |

## Project status

Active. Core functionality is stable. See [CHANGELOG](CHANGELOG.md) for version history and [README](README.md) for full usage documentation.

## Author

Built as a practical tool for daily terminal use on macOS.  
Contributions and issues welcome — see [README § Contributing](README.md#contributing).
