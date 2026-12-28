from engine import Engine
import asyncio
from dataclasses import dataclass, replace
import logging

import httpx

from artwork import video_cover
from audio_cache import AudioCache, play_stream
from providers import Sources
from external import direct_song
from controller import Controller
from library import Song
from local_api import LocalAudioAPI, local_token
from sources import DATA_DIR


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Playback:
    song: Song | None = None
    playlist: str = ''
    state: str = 'idle'
    position: float = 0
    duration: float = 0
    local: bool = False
    provider: str = ""


class Player:
    def __init__(self, post, source_id=None, settings=None):
        self.post = post
        self.settings = settings
        self.engine = Engine()
        self.sources = Sources(self, settings=settings)
        self.lock = asyncio.Lock()
        self.api_lock = asyncio.Lock()
        self.api = None
        self.source_id = source_id
        self.auto_replace = True
        self.search_rule = 'balanced'
        self.preferred_uploaders = []
        self.follow = None
        self.follow_task = None
        self.quit = asyncio.Event()
        self.tasks = set()
        self.songs = ()
        self.playlist = ''
        self.index = -1
        self.playback = Playback()
        self.cover_path = None
        self.volume = 0.5
        self.repeat = False

    async def run(self, api_port=None):
        async with httpx.AsyncClient(timeout=8) as client:
            self.client = client
            self.cache = AudioCache(client, lambda message: self.post("notice", message),
                                    settings=self.settings)
            try:
                if api_port is not None:
                    await self.configure_api(True, api_port)
                while not self.quit.is_set():
                    if self.follow_task and self.follow_task.done():
                        async with self.lock:
                            if self.follow_task and self.follow_task.done():
                                await self.stop_follow()
                                self.post('notice', '网易云跟随已结束，请重新开启')
                    if self.index >= 0 and self.playback.state in {'playing', 'paused'}:
                        async with self.lock:
                            if self.playback.state in {'playing', 'paused'}:
                                await self.poll()
                    try:
                        await asyncio.wait_for(self.quit.wait(), 0.4)
                    except TimeoutError:
                        pass
            finally:
                for task in tuple(self.tasks):
                    task.cancel()
                await asyncio.gather(*tuple(self.tasks), return_exceptions=True)
                await self.stop_follow()
                if self.api:
                    await self.api.close()
                await self.cache.close()
                await self.engine.close()

    def update(self, **fields):
        self.playback = replace(self.playback, **fields)
        self.post('playback', self.playback)

    async def find_tracks(self, text):
        if text.startswith(('http://', 'https://')):
            return await self.sources.direct.search(text)
        return await self.sources.preferred.search(text)

    async def prepare(self, song):
        cached = self.cache.cached(song)
        if cached:
            return cached
        if song.bvid:
            stream = await self.sources.get('bilibili').resolve(song)
            if stream.get('direct'):
                return stream
            return await self.cache.prepare(song, stream)
        stream = await self.sources.get(song.source).resolve(song)
        if 'cache_key' in stream or stream.get('bvid'):
            return stream
        if 'path' in stream and stream['path'].suffix.lower() in {'.wav', '.mp3', '.flac', '.ogg', '.opus', '.m4a'}:
            return stream
        return await self.cache.prepare(song, stream)

    async def resolve_track(self, song):
        return await self.prepare(song)

    async def play_incoming(self, data):
        song = direct_song(data['url'], data.get('title'), data.get('artist', ''))
        async with self.lock:
            if self.follow and not self.follow.owned and not self.follow.track:
                await self.stop_follow()
            if self.follow or self.quit.is_set():
                raise RuntimeError('播放器当前不可用')
            await self.start_track('外部播放', (song,), 0)

    async def configure_api(self, enabled, port):
        async with self.api_lock:
            try:
                if not enabled and self.api:
                    api, self.api = self.api, None
                    await api.close()
                elif enabled and not self.api:
                    token = local_token(DATA_DIR / 'local-api.token')
                    api = LocalAudioAPI(self.client, self.find_tracks, self.resolve_track, token, port, play=self.play_incoming)
                    await api.start()
                    self.api = api
            except OSError as error:
                LOG.warning('Local audio API: %s', error)
                self.post('notice', f'无法启用本机接口，请检查端口 {port} 是否可用')
            self.post('api', (self.api.url, self.api.token) if self.api else None)

    async def stop_follow(self):
        if self.follow:
            await self.follow.action('quit')
            result = await asyncio.gather(self.follow_task, return_exceptions=True)
            self.follow = self.follow_task = None
            self.post('follow-state', False)
            if isinstance(result[0], Exception):
                LOG.error('NetEase follow stopped: %s', result[0])

    async def set_follow(self, enabled):
        if not enabled:
            await self.stop_follow()
            return
        if self.follow:
            return
        if self.engine.child and self.engine.child.poll() is None:
            await self.engine.call('stop', timeout=4)
        self.cover_path = None
        self.post("cover", "")
        self.songs, self.playlist, self.index = (), '', -1
        self.update(song=None, playlist='', state='idle', position=0, duration=0)
        self.follow = Controller(lambda kind, value: self.post('follow-' + kind, value), self.source_id, self.engine, self.cache, self.sources)
        self.follow.auto_replace = self.auto_replace
        self.follow.rank_rule = self.search_rule
        self.follow.preferred_uploaders = list(self.preferred_uploaders)
        self.follow_task = asyncio.create_task(self.follow.run())
        self.post('follow-state', True)

    async def follow_command(self, name, value=None):
        if self.follow:
            if self.follow_task.done():
                await self.stop_follow()
                self.post('notice', '网易云跟随已结束，请重新开启')
                return
            await self.follow.action(name, value)

    async def start_track(self, playlist, songs, index):
        track = songs[index]
        stream = await self.prepare(track)
        try:
            await self.engine.call('volume', volume=self.volume, timeout=4)
            state = await play_stream(self.engine, stream)
            if state == 'playing' and track.source == 'netease':
                from netease import Track
                identity = Track('playlist', track.title, track.author, 'playlist:' + track.source_id, 'playing', track.duration, None)
                self.cache.save(stream, identity, int(track.source_id))
            if state != 'playing':
                raise RuntimeError('音源未能开始播放')
        except (OSError, RuntimeError):
            self.update(state='error')
            raise
        self.cover_path = stream.get('path')
        self.post('cover', video_cover(stream.get('cover')))
        self.playlist, self.songs, self.index = playlist, songs, index
        self.update(song=track, playlist=playlist, state='playing', position=0,
                    duration=stream['duration'] or track.duration, local='path' in stream,
                    provider=self.sources.describe().get(track.source, {}).get('name', '本地音频'))
        self.post('notice', f'正在播放 · {track.title[:56]}')

    async def advance(self, shift, automatic=False):
        if self.index < 0:
            return
        count = len(self.songs)
        target = self.index + shift
        remaining = count if automatic else 1
        while remaining:
            if self.repeat:
                target %= count
            if not 0 <= target < count:
                if automatic:
                    self.update(state='ended')
                else:
                    self.post('notice', '已到队列末尾' if shift > 0 else '已到队列开头')
                return
            try:
                await self.start_track(self.playlist, self.songs, target)
                return
            except (OSError, RuntimeError, ValueError, httpx.HTTPError) as error:
                if not automatic:
                    raise
                LOG.warning('Skipped %s: %s', self.songs[target].bvid, error)
                self.post('notice', f'已跳过无法播放的音源 · {self.songs[target].title}')
                target += 1
                remaining -= 1
        self.update(state='error')

    async def poll(self):
        try:
            if not self.engine.child or self.engine.child.poll() is not None:
                raise RuntimeError('Sumi 已关闭')
            info = await self.engine.call('status', timeout=3)
            if info['state'] == 'ended':
                self.update(state='ended', position=info['duration'] or self.playback.duration)
                await self.advance(1, automatic=True)
            elif info['state'] in {'idle', 'error'}:
                raise RuntimeError('这首歌的音源已中断')
            else:
                self.update(state=info['state'], position=info['position'],
                            duration=info['duration'] or self.playback.duration)
        except (OSError, RuntimeError, KeyError) as error:
            self.update(state='error')
            self.post('notice', str(error))

    async def action(self, name, args):
        if name == 'quit':
            self.quit.set()
            return
        if self.quit.is_set():
            return
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            if name == 'folder':
                self.cache.change(args[0])
                self.post('folder', str(self.cache.folder))
                return
            if name == 'search':
                self.post('results', await self.find_tracks(args[0]))
                return
            if name == 'api':
                await self.configure_api(*args)
                return
            async with self.lock:
                if name == 'follow':
                    await self.set_follow(args[0])
                    return
                if name == 'follow-command':
                    await self.follow_command(*args)
                    return
                if name == 'play' and self.follow and not self.follow.owned:
                    await self.stop_follow()
                if self.follow and name in {'play', 'step', 'toggle', 'seek'}:
                    self.post('notice', '正在跟随网易云。暂停跟随后可以播放自选歌单。')
                    return
                match name:
                    case 'play':
                        await self.start_track(*args)
                    case 'step':
                        await self.advance(args[0])
                    case 'toggle':
                        if self.playback.state in {'playing', 'paused'}:
                            await self.engine.call('toggle', timeout=5)
                        elif self.index >= 0:
                            await self.start_track(self.playlist, self.songs, self.index)
                    case 'seek':
                        if self.playback.state in {'playing', 'paused'}:
                            await self.engine.call('seek', position=args[0], timeout=4)
                    case 'repeat':
                        self.repeat = args[0]
                    case 'volume':
                        self.volume = args[0]
                        if self.playback.state in {'playing', 'paused'} or (self.follow and self.follow.owned):
                            await self.engine.call('volume', volume=self.volume, timeout=4)
        except (httpx.HTTPError, KeyError, OSError, RuntimeError, ValueError) as error:
            LOG.warning('%s: %s', name, error)
            message = str(error) if not isinstance(error, httpx.HTTPError) else '音源当前无法访问，请稍后重试'
            self.post('search-error' if name == 'search' else 'notice', message)
            if name == 'follow':
                self.post('follow-state', self.follow is not None)
        finally:
            self.tasks.discard(task)
