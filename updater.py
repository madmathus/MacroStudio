"""GitHub release updates. No account tokens; public releases only."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from tkinter import messagebox

ASSET = 'MacroStudio.exe'
MAX_EXE = 200 * 1024 * 1024


def bundle_file(name):
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / name


def app_info():
    data = json.loads(bundle_file('app_info.json').read_text(encoding='utf-8'))
    version_tuple(data['version'])
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', data['repository']):
        raise ValueError('Invalid release repository.')
    return data


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'v?\d+\.\d+\.\d+', value):
        raise ValueError('Release versions must look like 4.0.1.')
    return tuple(int(x) for x in value.lstrip('v').split('.'))


def read_url(url, limit):
    if urlsplit(url).scheme != 'https':
        raise ValueError('Updates require HTTPS.')
    req = Request(url, headers={'User-Agent': 'MacroStudio-Updater', 'Accept': 'application/vnd.github+json' if 'api.github.com/' in url else 'application/octet-stream'})
    with urlopen(req, timeout=30) as response:
        if urlsplit(response.url).scheme != 'https':
            raise ValueError('Insecure download redirect.')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Release metadata is too large.')
    return data


def release_candidate(release, info):
    if release.get('draft') or release.get('prerelease'):
        return None
    tag = release.get('tag_name')
    if version_tuple(tag) <= version_tuple(info['version']):
        return None
    assets = {a['name']: a for a in release.get('assets', []) if isinstance(a, dict) and 'name' in a}
    result = {'tag': tag, 'notes': str(release.get('body') or '')[:1600]}
    for name in (ASSET, 'SHA256SUMS.txt'):
        item = assets.get(name)
        if not item or item.get('state') != 'uploaded':
            raise ValueError('The new release is not ready: an update asset is missing.')
        expected = f"https://github.com/{info['repository']}/releases/download/{quote(tag, safe='')}/{quote(name, safe='')}"
        if item.get('browser_download_url') != expected:
            raise ValueError('Update asset points outside the configured release.')
        result[name] = expected
    return result


def latest_release(info):
    url = f"https://api.github.com/repos/{info['repository']}/releases/latest"
    try:
        release = json.loads(read_url(url, 1024 * 1024))
    except HTTPError as e:
        if e.code == 404:
            raise ValueError('No public release is available yet. The repository may still need setup.') from e
        raise
    return release_candidate(release, info)


def expected_digest(text):
    for line in text.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[1].lstrip('*') == ASSET and re.fullmatch('[0-9a-fA-F]{64}', parts[0]):
            return parts[0].lower()
    raise ValueError('The release does not contain a valid SHA-256 checksum.')


def file_digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def download_release(candidate, directory):
    digest = expected_digest(read_url(candidate['SHA256SUMS.txt'], 8192).decode('utf-8'))
    target = Path(directory) / ASSET
    req = Request(candidate[ASSET], headers={'User-Agent': 'MacroStudio-Updater'})
    try:
        with urlopen(req, timeout=30) as response, target.open('wb') as out:
            if urlsplit(response.url).scheme != 'https':
                raise ValueError('Insecure download redirect.')
            size = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_EXE:
                    raise ValueError('Update exceeds the 200 MB size limit.')
                out.write(chunk)
        with target.open('rb') as f:
            if f.read(2) != b'MZ':
                raise ValueError('The download is not a Windows executable.')
        if file_digest(target) != digest:
            raise ValueError('Checksum mismatch. The update was not installed.')
        return target, digest
    except Exception:
        target.unlink(missing_ok=True)
        raise


def replace_executable(staged, target, digest):
    """Atomic final replacement; the prior version is retained beside the target."""
    staged, target = Path(staged), Path(target)
    if target.name != ASSET or staged.name != ASSET or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('Invalid installation request.')
    if staged.resolve() == target.resolve() or file_digest(staged) != digest:
        raise ValueError('The update failed verification before installation.')
    replacement = target.with_name(target.name + '.new')
    backup = target.with_name(target.name + '.previous')
    try:
        shutil.copy2(staged, replacement)
        if file_digest(replacement) != digest:
            raise ValueError('The copied update failed verification.')
        shutil.copy2(target, backup)
        os.replace(replacement, target)
    finally:
        replacement.unlink(missing_ok=True)
    return target


def wait_for_exit(pid):
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # The process has already exited.
            return
        raise OSError('Could not wait for the running app to close.')
    try:
        if kernel.WaitForSingleObject(handle, 60000) != 0:
            raise TimeoutError('The running app did not close within 60 seconds.')
    finally:
        kernel.CloseHandle(handle)


def helper_main(args):
    try:
        if sys.platform != 'win32' or len(args) != 4:
            raise ValueError('Invalid updater arguments.')
        pid, target, staged, digest = args
        wait_for_exit(int(pid))
        for attempt in range(30):
            try:
                installed = replace_executable(staged, target, digest)
                break
            except PermissionError:
                if attempt == 29:
                    raise
                time.sleep(0.5)
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
        subprocess.Popen([str(installed)], cwd=str(installed.parent), env=env,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                         close_fds=True)
    except Exception as exc:
        if sys.platform == 'win32':
            ctypes.windll.user32.MessageBoxW(None, f'Update could not finish:\n{exc}\n\nYour previous app is retained as MacroStudio.exe.previous.', 'Macro Studio update', 0x10)
        return 1
    return 0


class Updater:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.info = app_info()
        self.events = queue.Queue()
        self.busy = False
        self.closed = False
        self.root.after(150, self.poll)
        self.root.after(3000, lambda: self.check(silent=True))

    def work(self, action, success, silent=False):
        if self.busy:
            return
        self.busy = True
        self.app.update_message.config(text='Downloading update...' if success == 'downloaded' else 'Checking for updates...')
        def worker():
            try:
                self.events.put((success, action(), silent))
            except Exception as exc:
                self.events.put(('error', str(exc), silent))
        threading.Thread(target=worker, daemon=True).start()

    def check(self, silent=False):
        if self.busy:
            if not silent:
                messagebox.showinfo('Updates', 'An update check or download is already in progress.')
            return
        self.work(lambda: latest_release(self.info), 'checked', silent)

    def poll(self):
        if self.closed:
            return
        # Avoid showing a dialog while the macro is sending keys.
        if not self.app.running:
            try:
                kind, payload, silent = self.events.get_nowait()
            except queue.Empty:
                pass
            else:
                self.busy = False
                if kind == 'error':
                    self.app.update_message.config(text='Check / download unavailable')
                    if not silent:
                        messagebox.showerror('Update unavailable', payload)
                elif kind == 'checked':
                    self.app.update_message.config(text='Update available' if payload else 'You are up to date')
                    if payload is None:
                        if not silent:
                            messagebox.showinfo('Up to date', f"You have Macro Studio {self.info['version']}.")
                    else:
                        try:
                            self.offer(payload)
                        except Exception as exc:
                            messagebox.showerror('Update could not start', str(exc))
                elif kind == 'downloaded':
                    self.app.update_message.config(text='Installing update...')
                    self.install(*payload)
        if not self.closed:
            self.root.after(150, self.poll)

    def offer(self, candidate):
        if not getattr(sys, 'frozen', False):
            messagebox.showinfo('Update available', f"Version {candidate['tag']} is available. Build the EXE once to enable in-app installation.")
            return
        if messagebox.askyesno('Update Macro Studio',
                f"Version {candidate['tag']} is available.\n\n{candidate['notes']}\n\nDownload and install? The app will close and restart. Your saved macros remain in place."):
            base = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MacroStudio' / 'updates'
            base.mkdir(parents=True, exist_ok=True)
            directory = tempfile.mkdtemp(prefix='release-', dir=base)
            self.work(lambda: download_release(candidate, directory), 'downloaded')

    def install(self, staged, digest):
        try:
            self.app.stop()
            target = Path(sys.executable).resolve()
            if target.name != ASSET:
                raise ValueError(f'Keep the installed application named {ASSET}.')
            helper = staged.parent / 'MacroStudioUpdater.exe'
            shutil.copy2(target, helper)
            env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
            subprocess.Popen([str(helper), '--apply-update', str(os.getpid()), str(target), str(staged), digest],
                             cwd=str(helper.parent), env=env,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                             close_fds=True)
            self.app.close()
        except Exception as exc:
            messagebox.showerror('Update could not start', str(exc))
