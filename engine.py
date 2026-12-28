import asyncio
import hmac
import os
import secrets
import subprocess
from urllib.parse import urlsplit

from aiohttp import web


from sources import CREATE_NO_WINDOW, DATA_DIR, LOG_DIR, PACKAGED, ROOT, RUNTIME



def media_url(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('缺少媒体地址')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('需要 HTTP 或 HTTPS 媒体直链')
    return value


class Engine:
    def __init__(self):
        self.address = ""
        self.token = secrets.token_urlsafe()
        self.child = None
        self.socket = None
        self.pending = {}
        self.resources = {}
        self.ready = asyncio.Event()

    async def start(self, address, token):
        self.token = token
        self.address = address
        folder = RUNTIME / 'ui' if PACKAGED else ROOT / 'ui'
        exe = RUNTIME / 'electron' / 'electron.exe' if PACKAGED else folder / 'node_modules/electron/dist/electron.exe'
        profile = DATA_DIR / 'desktop'
        profile.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PLAYLIST_WINDOW=address + '/#' + token, SUMI_PROFILE=str(profile),
                   PLAYLIST_ICON=str(folder / ('assets' if PACKAGED else 'public/assets') / 'mark.png'))
        env.pop('ELECTRON_RUN_AS_NODE', None)
        with (LOG_DIR / 'desktop.log').open('w', encoding='utf8') as log:
            self.child = subprocess.Popen([str(exe), str(folder / 'shell.cjs')], env=env, cwd=folder,
                                          stdout=log, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        await asyncio.wait_for(self.ready.wait(), 25)

    async def connect(self, request):
        if request.headers.get('Origin') != self.address:
            raise web.HTTPForbidden()
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        if not hmac.compare_digest((await socket.receive_str(timeout=5)).encode(), self.token.encode()):
            await socket.close()
            return socket
        self.socket = socket
        self.ready.set()
        try:
            async for msg in socket:
                if msg.type != web.WSMsgType.TEXT:
                    break
                reply = msg.json()
                future = self.pending.get(reply.get('id'))
                if future and not future.done():
                    if reply.get('error'):
                        future.set_exception(RuntimeError(reply['error']))
                    else:
                        future.set_result(reply.get('data'))
        finally:
            if self.socket is socket:
                self.socket = None
                self.ready.clear()
                for future in self.pending.values():
                    if not future.done():
                        future.set_exception(RuntimeError('播放窗口已关闭'))
        return socket

    async def call(self, command, timeout=12, **args):
        if not self.ready.is_set():
            raise RuntimeError('播放窗口尚未连接')
        key = secrets.token_hex(12)
        future = asyncio.get_running_loop().create_future()
        self.pending[key] = future
        try:
            await self.socket.send_json(dict(id=key, cmd=command, args=args))
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as error:
            raise RuntimeError('播放器响应超时') from error
        finally:
            self.pending.pop(key, None)

    def register(self, stream):
        key = secrets.token_urlsafe(24)
        if len(self.resources) >= 8:
            del self.resources[next(iter(self.resources))]
        self.resources[key] = stream
        return self.address + '/media/' + key

    async def media(self, request):
        stream = self.resources.get(request.match_info['key'])
        if not stream:
            raise web.HTTPNotFound()
        return web.FileResponse(stream['path'], headers={'Cache-Control': 'no-store'})

    async def close(self):
        if self.child and self.child.poll() is None:
            if self.ready.is_set():
                try:
                    await self.call('shutdown', timeout=1)
                    await asyncio.to_thread(self.child.wait, 2)
                except (RuntimeError, OSError, subprocess.TimeoutExpired):
                    pass
            if self.child.poll() is None:
                self.child.terminate()
                await asyncio.to_thread(self.child.wait, 5)
        self.child = None
