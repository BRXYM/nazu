import asyncio
from dataclasses import dataclass
import hmac
from pathlib import Path
import re
import secrets
import time


from aiohttp import web
import httpx





DEFAULT_PORT = 17864
TICKET_LIFETIME = 1800
BYTE_RANGE = re.compile(r'bytes=(?:[0-9]{1,19}-[0-9]{0,19}|-[0-9]{1,19})')


def local_token(path: Path):
    try:
        token = path.read_text(encoding='ascii').strip()
        if re.fullmatch(r'[a-zA-Z0-9_-]{43}', token):
            return token
    except (FileNotFoundError, UnicodeError):
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(token + '\n', encoding='ascii')
    temporary.replace(path)
    return token


@dataclass(frozen=True)
class Ticket:
    expires: float
    stream: dict


class LocalAudioAPI:
    def __init__(self, client, find_tracks, resolve, token, port=DEFAULT_PORT, save=None, play=None):
        self.play = play
        self.save = save
        self.client = client
        self.find_tracks = find_tracks
        self.resolve = resolve
        self.token = token
        self.port = port
        self.runner = None
        self.tickets = {}
        self.matches = {}
        self.lookups = asyncio.Semaphore(2)
        self.streams = asyncio.Semaphore(6)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}'

    async def start(self):
        app = web.Application(middlewares=[self.guard], client_max_size=4096)
        app.add_routes([web.get('/v1/search', self.search), web.post('/v1/resolve', self.create_ticket),
                        web.get('/v1/audio/{ticket}.m4a', self.audio)])
        if self.play:
            app.router.add_post('/v1/play', self.play_request)
        runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=1)
        await runner.setup()
        try:
            await web.TCPSite(runner, '127.0.0.1', self.port).start()
        except (OSError, asyncio.CancelledError):
            await runner.cleanup()
            raise
        self.port = runner.addresses[0][1]
        self.runner = runner
        return self.url

    async def close(self):
        if self.runner:
            runner, self.runner = self.runner, None
            self.tickets.clear()
            await runner.cleanup()

    @staticmethod
    def error(message, status):
        return web.json_response({'error': message}, status=status, headers={'Cache-Control': 'no-store'})

    @web.middleware
    async def guard(self, request, handler):
        if request.host not in {f'127.0.0.1:{self.port}', f'localhost:{self.port}'}:
            return self.error('仅限本机访问', 403)
        if not request.path.startswith('/v1/audio/'):
            authorization = request.headers.get('Authorization', '').encode('utf-8')
            if not hmac.compare_digest(authorization, f'Bearer {self.token}'.encode('ascii')):
                return self.error('需要 API 访问令牌', 401)
        return await handler(request)

    async def play_request(self, request):
        if request.content_type != 'application/json':
            return self.error('请求需要 application/json', 415)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError('需要媒体信息')
            await self.play(body)
            return web.json_response({'state': 'playing'})
        except (ValueError, KeyError, TypeError):
            return self.error('请提供 HTTP(S) 媒体地址', 400)
        except (OSError, RuntimeError, httpx.HTTPError):
            return self.error('无法播放，请检查音源或停止网易云跟随', 409)

    async def search(self, request):
        query = request.query.get('q', '').strip()
        if not 1 <= len(query) <= 2048:
            return self.error('请输入关键词或媒体直链', 400)
        if self.lookups.locked():
            return self.error('搜索服务正在处理请求', 429)
        try:
            async with self.lookups:
                tracks, selected = await self.find_tracks(query)
        except ValueError as error:
            return self.error(str(error), 400)
        except (httpx.HTTPError, RuntimeError, OSError, KeyError):
            return self.error('音源搜索暂不可用', 502)
        results = []
        for song in tracks[:1000]:
            key = secrets.token_urlsafe(18)
            self.matches[key] = song
            results.append({'id': key, 'title': song.title, 'artist': song.author, 'duration': song.duration})
        while len(self.matches) > 4000:
            self.matches.pop(next(iter(self.matches)))
        return web.json_response({'tracks': results, 'selected': selected if results else None},
                                 headers={'Cache-Control': 'no-store'})

    async def create_ticket(self, request):
        if request.content_type != 'application/json':
            return self.error('请求需要 application/json', 415)
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            return self.error('JSON 格式无效', 400)
        if not isinstance(body, dict):
            return self.error('JSON 请求需要对象', 400)
        from external import direct_song
        try:
            song = direct_song(body['url'], body.get('title', '')) if 'url' in body else self.matches.get(body.get('id'))
        except (ValueError, TypeError):
            return self.error('无效的媒体地址或编号', 400)
        if not song:
            return self.error('请提供搜索结果 id 或媒体 url', 400)
        if self.lookups.locked():
            return self.error('音源服务正在处理请求', 429)
        try:
            async with self.lookups:
                result = await self.resolve(song)
        except (httpx.HTTPError, RuntimeError, OSError, KeyError, ValueError):
            return self.error('无法读取音轨', 502)
        now = time.time()
        self.tickets = {k: v for k, v in self.tickets.items() if v.expires > now}
        if len(self.tickets) >= 512:
            return self.error('播放链接已达上限', 429)
        ticket_id = secrets.token_urlsafe(24)
        expires = int(now) + TICKET_LIFETIME
        self.tickets[ticket_id] = Ticket(expires, result)
        return web.json_response({'track': {'title': song.title, 'artist': song.author, 'duration': song.duration},
                                  'url': f'{self.url}/v1/audio/{ticket_id}.m4a', 'expires_at': expires},
                                 headers={'Cache-Control': 'no-store'})

    async def audio(self, request):
        ticket = self.tickets.get(request.match_info['ticket'])
        if not ticket or ticket.expires < time.time():
            return self.error('播放链接不存在或已过期', 404)
        return web.FileResponse(ticket.stream['path'], headers={'Cache-Control': 'no-store'})
