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
