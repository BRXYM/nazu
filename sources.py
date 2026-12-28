import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
PACKAGED = getattr(sys, 'frozen', False)
APP_DIR = Path(sys.executable).resolve().parent if PACKAGED else ROOT
PORTABLE_MARKER = 'portable.flag'


def data_base():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home())


def migrate_data_dir(base):
    current = base / 'Sumi'
    if current.exists():
        return current
    for name in ('Nazu', 'Daizou', 'CloudMusicBiu'):
        legacy = base / name
        if not legacy.is_dir():
            continue
        try:
            legacy.rename(current)
        except OSError:
            try:
                shutil.copytree(legacy, current)
            except OSError:
                shutil.rmtree(current, ignore_errors=True)
                return legacy
        return current
    return current


def resolve_data_dir(app_dir, packaged, base):
    app_dir = Path(app_dir)
    if packaged and (app_dir / PORTABLE_MARKER).is_file():
        return app_dir / 'data'
    return migrate_data_dir(base)


def installation_mode(app_dir=None, packaged=None):
    if packaged is None:
        packaged = PACKAGED
    if not packaged:
        return 'development'
    app_dir = Path(APP_DIR if app_dir is None else app_dir)
    return 'portable' if (app_dir / PORTABLE_MARKER).is_file() else 'installed'


def migrate_legacy_data():
    global DATA_DIR, LOG_DIR
    DATA_DIR = resolve_data_dir(APP_DIR, PACKAGED, data_base())
    LOG_DIR = DATA_DIR / 'logs'
    return DATA_DIR


DATA_DIR = data_base() / 'Sumi'
LOG_DIR = DATA_DIR / 'logs'
RUNTIME = APP_DIR / 'runtime' if PACKAGED else ROOT / '.runtime'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
