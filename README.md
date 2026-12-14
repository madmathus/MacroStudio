# Macro Studio

A Windows macro builder with a prompt editor, sequence preview, Page Down toggle,
F8 emergency stop, and game-compatible scan-code input.

## Install

Download **MacroStudio.exe** from [Releases](https://github.com/madmathus/MacroStudio/releases/latest).
Put it in a permanent, writable folder such as Documents/MacroStudio and run it.
Pin the running app to your taskbar. Python is not needed for the compiled app.
This replaces the old manually built app once; existing JSON macros open as before.
Keep the filename **MacroStudio.exe** so the updater can replace it in place.

## Updates

The app checks the latest public GitHub release on startup. There is also a
**Check for updates** button. Accept a newer version to download and install it;
the app stops any macro, closes, replaces its executable, and restarts. The previous
executable is retained alongside it as **MacroStudio.exe.previous**.
Checks and downloads run in the background. No dialogs interrupt running macros.
No GitHub account or API token is stored in the app. Checks send requests to GitHub;
macro prompts and saved files are not uploaded. Downloads must match the release's
SHA-256 checksum. Checksums are integrity checks, not publisher signatures; the
repository and its releases are the trusted source. The EXE is unsigned.

The app must be in a folder your account can write. Do not place it in Program Files.
If installation cannot finish, reopen the existing app. To restore a backup, close
all instances, move the current EXE aside, and copy the .previous file to MacroStudio.exe.

## Publish a new version

1. Update the code and RELEASE_NOTES.md.
2. Increase `version` in app_info.json, e.g. 4.0.0 → 4.0.1.
3. Push to main. The Windows workflow runs tests, builds the EXE, smoke-tests its
   embedded updater, calculates SHA-256, and publishes both assets together.
4. Check Actions for a green build. The installed app will find the new release
   on its next startup or through Check for updates.

Commits alone do not change installed copies until a new release succeeds.
The first release also triggers automatically when this workflow is added to main.
If Actions needs enabling, enable it in the Actions tab, then run
**Build Windows release → Run workflow**. Existing release tags are never overwritten.

## Build locally

Python 3.10+ on Windows is needed only for building. Run Build_EXE.bat.
It creates an isolated environment and downloads PyInstaller from PyPI.
The executable appears in App/MacroStudio.exe.

## Validation

`python -m unittest discover -s tests -v`

Tests cover release selection, malformed metadata, URL restrictions, checksums,
download failures, replacement/backup behavior, and existing macro playback logic.
Windows CI additionally checks actual bundled app startup. Actual game input and
an in-place update on the user's PC still need an end-to-end check.

## Keys and sequence prompts

New prompts repeat until stopped by default. Add `then run once` to run one
cycle. **Repeat until stopped** in the preview also lets you change the behavior
of a loaded macro. Save the macro to keep that setting.

- `hold /` or `hold + until stopped`: hold until Stop, F8, or Page Down.
- `hold / for 2 seconds, wait 1 second, press , then hold + for 250 ms and repeat`
- `hold W then wait 1 second then release W`: keep W down across the wait.
- `press / every 100 ms` or `press , 10 times a second`: repeating taps.
- `hold F12 for 500 ms then press CTRL+C`

Supports letters, digits, punctuation, arrows, navigation keys, modifiers,
F1–F24, numpad keys, Windows keys and common media keys. F8 and Page Down are
reserved. Fn and other hardware-only keys may not be injectable by Windows.
Symbols use the active keyboard layout and include required modifiers (e.g. Shift
for + on a US layout). Standard key names and aliases such as COMMA, PLUS,
SLASH, left shift and right control are accepted. Use RCTRL for right control.

Duration units: ms, seconds, minutes, hours (decimals supported), 1 ms–24 hours.
Windows timing is approximate, especially at very short intervals.
A bare press is a 30 ms tap. A timed hold releases before the next wait.
A durationless hold followed by more steps keeps that key down until release
or until the macro stops. Every/rate prompts are standalone repeating presses.
Saved JSON can use action: hold, press, down, up alongside key and ms; older
JSON files remain compatible. Persistent down/up steps use ms:1, and waits
use key:WAIT. Shared modifiers in overlapping chords should be avoided.

## Local AI for plain-English prompts

Install [Ollama for Windows](https://ollama.com/download/windows) and open it.
In PowerShell run `ollama pull qwen2.5:3b` once. Create macro then uses that
local model whenever the built-in parser cannot understand a description.
Macro Studio sends the prompt only to Ollama on your PC. The model unloads after
each request. Review the resulting steps before starting the macro.
