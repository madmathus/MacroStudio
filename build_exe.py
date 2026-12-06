"""Run on Windows using Python. Creates a windowless standalone executable."""
import os
from pathlib import Path
import subprocess
import sys
import venv
from make_icon import make_icon

BASE = Path(__file__).resolve().parent

def main():
    if sys.platform != 'win32':
        raise RuntimeError('Build on your Windows PC. This builder cannot cross-compile.')
    os.chdir(BASE)
    make_icon(BASE / 'macro_studio.ico')
    env = BASE / 'build_environment'
    python = env / 'Scripts' / 'python.exe'
    if not python.exists():
        print('1/3  Preparing an isolated build environment...', flush=True)
        venv.EnvBuilder(with_pip=True).create(env)
    print('2/3  Installing PyInstaller from PyPI (internet required)...', flush=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '--index-url',
                    'https://pypi.org/simple', 'pyinstaller>=6.9,<7'], check=True)
    print('3/3  Building MacroStudio.exe. This can take a few minutes...', flush=True)
    subprocess.run([str(python), '-m', 'PyInstaller', '--noconfirm', '--clean',
                    '--onefile', '--windowed', '--noupx', '--name', 'MacroStudio',
                    '--icon', str(BASE / 'macro_studio.ico'),
                    '--add-data', str(BASE / 'macro_studio.ico') + ';.',
                    '--add-data', str(BASE / 'app_info.json') + ';.',
                    '--distpath', str(BASE / 'App'),
                    '--workpath', str(BASE / 'build'),
                    '--specpath', str(BASE / 'build'),
                    str(BASE / 'macro_studio.py')], check=True)
    exe = BASE / 'App' / 'MacroStudio.exe'
    if not exe.is_file():
        raise RuntimeError('Build finished without producing the expected executable.')
    print('\nDONE! Your standalone app is:\n' + str(exe), flush=True)
    print('\nOpen it, then right-click its taskbar icon and choose Pin to taskbar.')
    print('Unpin the old Command Prompt icon. Keep the new EXE in this location.')
    if '--ci' not in sys.argv:
        os.startfile(str(exe.parent))

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('\nBUILD FAILED: ' + str(exc), file=sys.stderr)
        sys.exit(1)
