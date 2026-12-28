import argparse
import asyncio
import ctypes
from ctypes import wintypes
import json
import logging
from pathlib import Path
import urllib.request

import sources

sources.migrate_legacy_data()

from desktop_service import DesktopService
from library import Library
from local_api import DEFAULT_PORT
from sources import DATA_DIR, LOG_DIR, PACKAGED


async def diagnose():
    import os
    from tempfile import TemporaryDirectory
    os.environ['SUMI_DIAG'] = '1'
    with TemporaryDirectory() as folder:
        await DesktopService(Library(Path(folder) / 'playlists.json')).run(DEFAULT_PORT, False)
    return 'Sumi 桌面窗口与音频引擎可用'


def activate_existing(instance_file=None):
    """Ask the already-running window to restore and focus itself."""
    path = instance_file or DATA_DIR / 'desktop' / 'instance.json'
    try:
        info = json.loads(path.read_text(encoding='utf8'))
        port = int(info['port'])
        token = str(info['token'])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not 1024 <= port <= 65535 or not token:
        return False
    request = urllib.request.Request(
        f'http://127.0.0.1:{port}/activate', data=b'', method='POST',
        headers={'Authorization': token})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=2) as response:
            return response.status == 204
    except (OSError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser(description="Sumi")
    parser.add_argument('--diagnose', type=Path, metavar='报告文件', help='检查桌面界面和播放组件')
    parser.add_argument('--api', action='store_true', help='启动时启用本机音频接口')
    parser.add_argument('--api-port', type=int, default=DEFAULT_PORT, help='本机音频接口的端口')
    parser.add_argument('--source-id', help='指定网易云的 Windows 媒体会话 ID')
    args = parser.parse_args()
    if not 1024 <= args.api_port <= 65535:
        parser.error('--api-port 必须在 1024 至 65535 之间')

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_DIR / 'playlist.log', encoding='utf-8', level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    if args.diagnose:
        try:
            result = asyncio.run(diagnose())
        except Exception as error:
            args.diagnose.write_text(f'诊断失败：{error}\n', encoding='utf-8')
            return 1
        args.diagnose.write_text(result, encoding='utf-8')
        return 0

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, 'Local\\SumiPlaylist')
    duplicate = ctypes.get_last_error() == 183
    install_handle = None
    try:
        if duplicate:
            if not activate_existing():
                ctypes.windll.user32.MessageBoxW(None, '播放器已经启动。', 'Sumi', 64)
            return 0
        if PACKAGED:
            install_handle = kernel.CreateMutexW(None, False, 'Local\\SumiPackaged')
        try:
            library = Library(DATA_DIR / 'playlists.json')
            asyncio.run(DesktopService(library, args.source_id).run(args.api_port, args.api))
            return 0
        except Exception as error:
            logging.exception('Startup failed')
            ctypes.windll.user32.MessageBoxW(None, str(error), 'Sumi', 16)
            return 1
    finally:
        if install_handle:
            kernel.CloseHandle(install_handle)
        if handle:
            kernel.CloseHandle(handle)


if __name__ == '__main__':
    raise SystemExit(main())
