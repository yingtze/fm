# Changelog

All notable changes to **fm** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
This project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

- Mouse click support for cursor navigation
- File preview pane (text, images via sixel)
- Bookmarks / jump list for frequently visited directories
- Bulk rename with pattern substitution
- `fd` / `find` integration for fuzzy search

---

## [1.1.0] — 2025-03-15

### Added
- **Internal clipboard** (`y` yank, `x` cut, `p` paste, `P` paste-with-rename) — copy or move files to any directory without restriction to the other panel
- **Auto-rename on conflict** — `P` pastes and renames duplicates as `file_1.txt`, `file_2.txt`, etc.
- **Rename** (`r` / `F2`) — inline editor pre-filled with current filename; edit in place and confirm with `Enter`
- **New directory** (`n` / `F8`) — create nested directories with a single prompt
- **macOS Terminal integration** (`s`) — opens a new Terminal window at the current directory via AppleScript
- **Reload** (`R`) — manually refresh both panels (useful after external changes)
- **Clipboard status badge** — status bar shows `[COPY: N]` or `[CUT: N]` badge with colour-coded highlight
- **Clipboard file markers** — `#` marks yanked files, `%` marks cut files in the file list
- **Two-row keybind bar** — all shortcuts visible at a glance without truncation
- **Cursor memory on parent navigation** — `Backspace` lands cursor on the directory you just left

### Fixed
- **`Space` no longer moves the cursor** — selection toggles in place; use `↓` to advance manually
- **`/Applications` and permission-restricted directories** — switched to `os.scandir()` with per-entry error handling; macOS `.app` bundles and system directories now load correctly
- **Selection indicator now spans the entire row** — selected rows are highlighted in full yellow, not just the leading character
- **Symlinks resolved correctly on `Enter`** — follows the link target; broken links are handled without crash
- **Cursor clamped correctly after delete/move** — cursor no longer goes out of bounds when the last item in a directory is removed
- **Selection preserved across reloads** — only items that no longer exist are removed from the selection set

### Changed
- `Space` now marks/unmarks without advancing the cursor (breaking change from v1.0.0)
- `d` (lowercase) removed as delete shortcut to avoid accidental deletion; use `D` (uppercase) or `Delete` key
- Panel header now bold when active for clearer visual distinction

---

## [1.0.0] — 2025-03-01

### Added
- Initial release
- Two-panel layout with independent navigation
- `Tab` to switch active panel
- `Space` to toggle file selection (moved cursor down — changed in v1.1.0)
- `a` / `F7` to select all / deselect all
- `F5` / `c` to copy selected items to the other panel
- `F6` / `m` to move selected items to the other panel
- `D` / `Delete` to delete with confirmation dialog
- `Escape` to clear all selections
- `.` to toggle hidden dotfiles
- `Enter` to open directories, `Backspace` to go to parent
- `Page Up` / `Page Down`, `Home` / `End` navigation
- Colour coding: cyan for directories, magenta for symlinks, green for executables
- Type indicators: `/` directory, `@` symlink, `*` executable
- File size and modification date columns
- Free disk space shown in status bar
- Confirmation dialogs for destructive operations (copy, move, delete)
- Toast notifications for operation results
- Zero external dependencies — Python standard library only

---

[Unreleased]: https://github.com/yourusername/fm/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/yourusername/fm/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/yourusername/fm/releases/tag/v1.0.0
