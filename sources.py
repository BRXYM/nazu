import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
PACKAGED = getattr(sys, 'frozen', False)
DATA_DIR = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'CloudMusicBiu'
LOG_DIR = DATA_DIR / 'logs'
RUNTIME = Path(sys.executable).resolve().parent / 'runtime' if PACKAGED else ROOT / '.runtime'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
