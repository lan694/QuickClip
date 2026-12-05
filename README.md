# QuickClip

A lightweight, local-first Windows floating text clipboard for collecting snippets and pasting them one by one.

QuickClip is an early Windows utility. The source in this repository is the application; local clipboard data, databases, and preferences are user data and must not be committed.

Licensed under [MIT](LICENSE). See [CHANGELOG.md](CHANGELOG.md) for version notes.

## Features

- Always-on-top desktop window
- Preview new clipboard text in “待添加” and click “添加” to save it
- Keep the preview hidden until new clipboard text arrives; open **设置** for display and startup preferences
- Add one text item with Enter
- Batch import with newline, blank-line, or custom-delimiter splitting and a live preview
- Copy each item independently to the Windows clipboard
- Mark copied items and select the next item automatically
- Edit and delete items
- Find Edit and Delete in each item's **⋯** menu; find cleanup commands in the bottom **清理** menu
- Drag-and-drop reorder
- Search saved snippets
- Clear completed items or clear all
- SQLite persistence in `%LOCALAPPDATA%\QuickClip\quickclip.db`
- Windows global hotkeys: `Ctrl+Shift+Space` to show/hide, `Alt+1` through `Alt+9` to copy the corresponding item
- `Esc` hides the window when the app has focus

## Run from source

1. Install Python 3.10 or later on Windows.
2. Double-click `run.bat`, or run:

   ```powershell
   py -m pip install -r requirements.txt
   py quickclip.py
   ```

## Build a standalone EXE

Run `build.bat`. The output will be `dist\QuickClip.exe`.

The build script installs the latest compatible PySide6 Essentials and PyInstaller versions allowed by `requirements.txt`; builds are therefore not guaranteed to be byte-for-byte identical. Build on Windows and test the resulting EXE before publishing a release. A release should state its source commit, app version, Windows version used for testing, and SHA-256 checksum.

## Run checks

After installing `requirements.txt`, run `py -m unittest discover -s tests -v`. The checks use an isolated temporary database and Qt's offscreen platform plugin.

## Privacy and contributions

See [SECURITY.md](SECURITY.md) for how clipboard text is handled and [CONTRIBUTING.md](CONTRIBUTING.md) for bug reports and changes. `.gitignore` excludes local databases, settings, virtual environments, and build output.

## Notes

- While the app is running, new text placed on the clipboard is shown in the preview. Nothing is saved from the preview until you click its “添加” button. Copying or cutting text, including through an application menu or QuickClip itself, can update the preview; clipboard monitoring does not intercept keyboard shortcuts. Images, files and empty text are ignored. The existing preview remains visible when non-text content is copied.
- The current clipboard is not read at startup; copy new text after opening QuickClip. The preview is temporary and is not saved when the app exits.
- The app stores data locally; no network connection is required.
- Global hotkeys are registered on Windows. On other platforms, the same shortcuts work while the app is active.
- This is an early MVP. Task groups, tray integration, customizable hotkeys, and richer content types are intentionally left for later versions.

## Updating an existing installation

1. Close QuickClip. Back up `%LOCALAPPDATA%\QuickClip\quickclip.db` (and any `quickclip.db-wal` and `quickclip.db-shm` files if present).
2. Extract this ZIP to a new folder. Run `run.bat` there, or build a new EXE using `build.bat` and replace your old EXE after closing it.
3. The database path and schema are unchanged. Launch under the same Windows user account to use the existing list. Do not replace the data folder with an empty one.
4. Copy text in another application, check “待添加”, and click its “添加” button. The separate original input and its Enter action still work.

