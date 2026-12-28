import asyncio
from dataclasses import asdict, is_dataclass
import hmac
import json
import os
from pathlib import Path
import re
import httpx
import secrets
import sqlite3

from aiohttp import web

from artwork import embedded_cover, video_cover
from audio_cache import atomic_write, DEFAULT_FOLDER, configured_folder
from library import Song
from external import SearchService
from controller import RANK_RULES
from favorites import collection, folders
from netease import normalized
from player import Player
from sources import DATA_DIR, ROOT, PACKAGED, RUNTIME


def normalize_uploaders(value):
    if value is None:
        values = []
    elif isinstance(value, str):
        values = re.split(r'[\r\n,，]+', value)
    elif isinstance(value, (list, tuple)):
        values = value
    else:
        raise ValueError('优先 UP 主格式无效')
    result = []
    seen = set()
    for item in values:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if not name:
            continue
        if len(name) > 60:
            raise ValueError('UP 主名称不能超过 60 个字符')
        key = normalized(name)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(name)
        if len(result) > 100:
            raise ValueError('优先 UP 主最多设置 100 个')
    return result


def order_search_results(songs, preferred_uploaders=(), rule='balanced', follow=None, upstream=None):
    """Keep preferred uploaders at the top of Bilibili search results."""
    if follow:
        songs = follow.ranked_candidates(upstream, songs)
    preferred = {normalized(name) for name in preferred_uploaders}
    if preferred:
        if follow or rule != 'popular':
            songs = sorted(songs, key=lambda song: (
                0 if normalized(song.author or '') in preferred else 1))
        else:
            songs = sorted(songs, key=lambda song: (
                0 if normalized(song.author or '') in preferred else 1, -song.play))
    elif rule == 'popular' and not follow:
        songs = sorted(songs, key=lambda song: -song.play)
    return songs


class DesktopService:
    def __init__(self, library, source_id=None):
        self.library = library
        self.player = Player(self.event, source_id)
        self.token = secrets.token_urlsafe()
        self.state = {'folder': str(configured_folder()), 'results': [], 'follow-candidates': []}
        self.state['sources'] = self.player.sources.describe()
        self.state['musicFolder'] = str(self.player.sources.get('local').root or '')
        self.follow_setting = DATA_DIR / 'auto-follow.txt'
        self.auto_follow = not self.follow_setting.exists() or self.follow_setting.read_text().strip() != '0'
        self.state['autoFollow'] = self.auto_follow
        self.replace_setting = DATA_DIR / 'auto-replace-vip.txt'
        self.player.auto_replace = not self.replace_setting.exists() or self.replace_setting.read_text().strip() != '0'
        self.state['autoReplace'] = self.player.auto_replace
        self.rank_setting = DATA_DIR / 'search-rule.txt'
        rank_rule = self.rank_setting.read_text(encoding='utf8').strip() if self.rank_setting.exists() else ''
        self.player.search_rule = rank_rule if rank_rule in RANK_RULES else 'balanced'
        self.state['searchRule'] = self.player.search_rule
        self.uploader_setting = DATA_DIR / 'preferred-uploaders.txt'
        try:
            uploaders = normalize_uploaders(
                self.uploader_setting.read_text(encoding='utf8')) if self.uploader_setting.exists() else []
        except (OSError, ValueError):
            uploaders = []
        self.player.preferred_uploaders = uploaders
        self.state['preferredUploaders'] = uploaders
        self.preferences = DATA_DIR / 'appearance.json'
        if self.preferences.exists():
            try:
                self.state['appearance'] = json.loads(self.preferences.read_text(encoding='utf8'))
            except (OSError, ValueError):
                pass
        self.collections = {}
        sources = self.player.sources
        self.state['preferred'] = getattr(sources.preferred, 'key',
                                           'bilibili' if sources.preferred is sources.get('bilibili') else '')
        self.state['videoLibrary'] = getattr(sources.library_service, 'key', '')
        self.revision = 0
        self.refresh()

    def refresh(self):
        self.player.sources.get('local').imported = tuple(
            song for playlist in self.library.playlists for song in playlist.songs if song.source == 'file')
        self.state['lists'] = [asdict(item) for item in self.library.playlists]
        self.revision += 1

    def event(self, name, value):
        if name == 'follow-notice':
            name = 'notice'
        if name == 'follow-cover':
            value = video_cover(value)
        if name == 'follow-owned' and not value:
            self.state.pop('follow-progress', None)
            self.state.pop('follow-cover', None)
        if name == 'results':
            songs, index = value
            self.state['selected'] = index
            self.state['results'] = [asdict(song) for song in songs]
        elif name == 'follow-candidates':
            self.state[name] = [asdict(song) for song in value]
        elif name == 'search-error':
            self.state['notice'] = value
        else:
            self.state[name] = asdict(value) if is_dataclass(value) else value
        if name == 'follow-state' and not value:
            for key in ('follow-track', 'follow-song', 'follow-matches', 'follow-membership', 'follow-status', 'follow-owned', 'follow-elapsed', 'follow-progress', 'follow-cover'):
                self.state.pop(key, None)
            self.state['follow-candidates'] = []
        self.revision += 1

    async def command(self, request):
        if not hmac.compare_digest(request.headers.get('Authorization', '').encode(), self.token.encode()):
            raise web.HTTPUnauthorized()
        try:
            data = await request.json()
            if data['action'] == 'session-cover':
                follow = self.player.follow
                if follow and follow.track:
                    picture = await asyncio.wait_for(follow.cloud.artwork(follow.track), 3)
                    if picture:
                        return web.Response(body=picture, content_type='application/octet-stream')
                return web.Response(status=204)
            if data['action'] == 'cover':
                picture = await asyncio.to_thread(embedded_cover, self.player.cover_path)
                if not picture or len(picture) > 16_000_000:
                    return web.Response(status=204)
                return web.Response(body=picture, content_type='application/octet-stream')
            if data['action'] == 'state':
                if data.get('revision') == self.revision:
                    return web.Response(status=204)
            else:
                await self.dispatch(data)
            return web.json_response(dict(self.state, revision=self.revision))
        except httpx.HTTPError:
            return web.json_response({'error': '音源暂时无法访问，请稍后重试或使用视频链接'}, status=502)
        except (OSError, KeyError, ValueError, TypeError, RuntimeError, IndexError, sqlite3.Error) as error:
            return web.json_response({'error': str(error)}, status=400)

    async def dispatch(self, data):
        action = data['action']
        value = data.get('value')
        playlist = self.library.get(data.get('list'))
        player = self.player
        if action in ('bili-login', 'bili-status', 'bili-logout'):
            status = await player.engine.call(action, timeout=25)
            self.event('biliStatus', status or '请在官方页面登录，完成后刷新状态')
            if action == 'bili-status' and status == '已登录' and player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'videoLibrary':
            if value and value not in player.sources.services.items:
                raise ValueError('媒体库不存在')
            atomic_write(player.sources.services.path.with_name('video-library.txt'), value)
            self.event('videoLibrary', value)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'preferred':
            player.sources.services.select(value)
            self.event('preferred', value)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'searchRule':
            if value not in RANK_RULES:
                raise ValueError('未知搜索排序规则')
            atomic_write(self.rank_setting, value)
            player.search_rule = value
            if player.follow:
                player.follow.rank_rule = value
            self.event('searchRule', value)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'preferredUploaders':
            uploaders = normalize_uploaders(value)
            atomic_write(self.uploader_setting, '\n'.join(uploaders))
            player.preferred_uploaders = uploaders
            if player.follow:
                player.follow.preferred_uploaders = uploaders
            self.event('preferredUploaders', uploaders)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action in ('connect', 'disconnect'):
            registry = player.sources.services
            if action == 'connect':
                registry.update(SearchService(value['name'], value['base']))
            else:
                if self.state['preferred'] == value:
                    registry.select('')
                    self.event('preferred', '')
                if self.state['videoLibrary'] == value:
                    atomic_write(registry.path.with_name('video-library.txt'), '')
                    self.event('videoLibrary', '')
                registry.update(remove=value)
            self.event('sources', player.sources.describe())
            return
        if action == 'folders':
            self.event('folders', await folders(player, value['source'], value['uid']))
            return
        if action == 'collection':
            title, songs = await collection(player, value['source'], value['id'])
            key = value['source'] + ':' + secrets.token_hex(8)
            self.collections[key] = songs
            self.event('collection', dict(key=key, title=title, songs=[asdict(song) for song in songs]))
            return
        if action == 'combine' and playlist:
            selected = [self.collections[key][index] for key, index in value]
            count = self.library.add(playlist, selected)
            self.event('notice', f'已加入 {count} 首，跳过 {len(selected)-count} 首重复曲目')
            self.refresh()
            return
        if action == 'appearance':
            if (value['background'] not in ('auto', 'video', 'audio', 'plain')
                    or value['mode'] not in ('bars', 'line', 'off')
                    or not 1 <= value['strength'] <= 100 or not 0 <= value['blur'] <= 60):
                raise ValueError('无效的播放设置')
            atomic_write(self.preferences, json.dumps(value))
            self.event('appearance', value)
            return
        if action == 'search':
            follow = player.follow
            upstream = follow.track if follow and not follow.owned else None
            source = player.sources.get(value['source'])
            self.event('results', ([], 0))
            songs, index = await source.search(value['query'])
            if value['source'] == 'bilibili':
                songs = order_search_results(
                    songs, player.preferred_uploaders, player.search_rule, follow, upstream)
            self.event('results', (songs, index))
            if (upstream and upstream.state == 'playing' and player.follow is follow
                    and value['query'].strip() and value.get('relay') is True):
                await follow.relay_results(upstream, songs)
            return
        if action == 'files' and playlist:
            paths = await player.engine.call('files', timeout=300)
            if paths:
                songs = await asyncio.to_thread(player.sources.files.import_files, paths)
                current = self.library.get(playlist.id)
                if current:
                    count = self.library.add(current, songs)
                    self.refresh()
                    if player.follow and not player.follow.owned:
                        await player.follow.action('retry')
                    self.event('notice', f'已导入 {count} 个音视频文件')
            return
        if action == 'scan':
            local = player.sources.get('local')
            chosen = None
            if value == 'choose':
                chosen = await player.engine.call('folder', timeout=300)
                if not chosen:
                    return
            count = await local.refresh(chosen)
            self.event('musicFolder', str(local.root))
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            self.event('notice', f'找到 {count} 首本地音乐')
            return
        if action == 'create':
            self.library.create(value)
        elif action == 'folder':
            chosen = DEFAULT_FOLDER if value == 'default' else await player.engine.call('folder', timeout=300)
            if chosen:
                await player.action('folder', (chosen,))
            return
        elif action == 'open':
            directory = configured_folder()
            directory.mkdir(parents=True, exist_ok=True)
            os.startfile(directory)
            return
        elif action == 'api':
            await player.action(action, (bool(value), self.api_port))
            return
        elif action == 'autoReplace':
            if type(value) is not bool:
                raise ValueError('自动替换开关需要布尔值')
            async with player.lock:
                atomic_write(self.replace_setting, '1' if value else '0')
                player.auto_replace = value
                self.event('autoReplace', value)
                if player.follow:
                    await player.follow.action('auto-replace', value)
            return
        elif action == 'follow-command':
            if value not in ('next', 'previous', 'seek', 'return', 'retry', 'search', 'toggle', 'select'):
                raise ValueError('未知操作')
            args = (value,)
            if value == 'seek':
                position = float(data['index'])
                if not 0 <= position <= 86400:
                    raise ValueError('进度超出范围')
                args += (position,)
            if value == 'select':
                if not player.follow:
                    return
                args += (player.follow.candidates[data['index']],)
            await player.action(action, args)
            return
        elif action in ('volume', 'repeat', 'toggle', 'step', 'seek', 'follow'):
            if action == 'follow':
                self.auto_follow = bool(value)
                self.event('autoFollow', self.auto_follow)
                atomic_write(self.follow_setting, '1' if value else '0')
            await player.action(action, (value,))
            return
        elif not playlist:
            raise ValueError('歌单已变更')
        elif action == 'rename':
            self.library.rename(playlist, value)
        elif action == 'delete':
            self.library.delete(playlist)
        elif action == 'remove':
            self.library.remove(playlist, {playlist.songs[i].key for i in value})
        elif action == 'move':
            self.library.move(playlist, value[0], value[1])
        elif action in ('add', 'preview'):
            songs = tuple(Song(**self.state['results'][i]) for i in value)
            if action == 'preview':
                follow = player.follow
                if follow and follow.track:
                    await follow.relay_results(follow.track, songs[:1], selected=True)
                else:
                    await player.action('play', ('试听', songs[:1], 0))
                return
            count = self.library.add(playlist, songs)
            self.event('notice', f'已添加 {count} 首到「{playlist.name}」' if count else '歌曲已在歌单中')
        elif action == 'play':
            await player.action('play', (playlist.name, playlist.songs, value))
            return
        else:
            raise ValueError('未知操作')
        self.refresh()

    async def run(self, api_port, enabled):
        self.api_port = api_port
        assets = RUNTIME / 'ui' if PACKAGED else ROOT / 'ui' / 'dist'
        if not (assets / 'index.html').is_file():
            raise RuntimeError('缺少 React 界面，请重新构建')
        app = web.Application()
        async def index(request):
            return web.FileResponse(assets / 'index.html', headers={
                'Content-Security-Policy': "default-src 'self'; connect-src 'self' ws://127.0.0.1:*; img-src 'self' blob: https:; media-src 'self' blob: https://*.bilivideo.com https://*.bilivideo.cn https://*.hdslb.com; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
            })
        app.router.add_get('/engine', self.player.engine.connect)
        app.router.add_get('/media/{key}', self.player.engine.media)
        app.router.add_get('/', index)
        app.router.add_post('/rpc', self.command)
        app.router.add_static('/assets', assets / 'assets')
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await runner.setup()
        await web.TCPSite(runner, '127.0.0.1', 0).start()
        port = runner.addresses[0][1]
        engine = self.player.engine
        worker = asyncio.create_task(self.player.run(api_port if enabled else None))
        try:
            await engine.start(f'http://127.0.0.1:{port}', self.token)
            await engine.call('ping')
            if os.environ.get('SUMI_DIAG'):
                return
            if self.state['musicFolder']:
                try:
                    await self.player.sources.get('local').refresh()
                except (OSError, ValueError) as error:
                    self.event('notice', str(error))
            if self.auto_follow and self.player.index < 0:
                await self.player.action('follow', (True,))
            while not worker.done() and engine.child and engine.child.poll() is None:
                await asyncio.sleep(.2)
        finally:
            self.player.quit.set()
            await worker
            await runner.cleanup()
