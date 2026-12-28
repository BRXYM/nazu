import asyncio
from dataclasses import asdict, is_dataclass
import hmac
import json
import logging
import os
from pathlib import Path
import platform
import secrets
import sqlite3
import sys
import time
import zipfile

import httpx

from aiohttp import web

from artwork import embedded_cover, video_cover
from audio_cache import atomic_write, DEFAULT_FOLDER, configured_folder
from library import Song
from external import SearchService
from controller import RANK_RULES
from favorites import collection, folders
from player import Player
from settings import SettingsStore, normalize_appearance
from sources import DATA_DIR, LOG_DIR, ROOT, PACKAGED, RUNTIME, installation_mode
import updates
from uploaders import format_uploaders, matches_uploader, normalize_uploaders, uploader_profile
from version import APP_VERSION


LOG = logging.getLogger(__name__)


def order_search_results(songs, preferred_uploaders=(), rule='balanced', follow=None, upstream=None):
    """Keep preferred uploaders at the top of Bilibili search results."""
    profile = uploader_profile(preferred_uploaders)

    def is_preferred(song):
        return matches_uploader(profile, song.author or '', getattr(song, 'author_mid', ''))

    if follow:
        songs = follow.ranked_candidates(upstream, songs)
    if profile[0] or profile[1]:
        if follow or rule != 'popular':
            songs = sorted(songs, key=lambda song: (0 if is_preferred(song) else 1))
        else:
            songs = sorted(songs, key=lambda song: (0 if is_preferred(song) else 1, -song.play))
    elif rule == 'popular' and not follow:
        songs = sorted(songs, key=lambda song: -song.play)
    return songs


class DesktopService:
    def __init__(self, library, source_id=None):
        self.library = library
        self.settings = SettingsStore(DATA_DIR / 'settings.json')
        self.player = Player(self.event, source_id, settings=self.settings)
        self.token = secrets.token_urlsafe()
        self.state = {'folder': str(configured_folder(self.settings)), 'results': [], 'follow-candidates': []}
        self.state['sources'] = self.player.sources.describe()
        self.state['musicFolder'] = str(self.player.sources.get('local').root or '')
        self.follow_setting = DATA_DIR / 'auto-follow.txt'
        self.auto_follow = self.settings.get('autoFollow')
        self.state['autoFollow'] = self.auto_follow
        self.state['quitOnClose'] = self.settings.get('quitOnClose')
        self.replace_setting = DATA_DIR / 'auto-replace-vip.txt'
        self.player.auto_replace = self.settings.get('autoReplace')
        self.state['autoReplace'] = self.player.auto_replace
        self.rank_setting = DATA_DIR / 'search-rule.txt'
        self.player.search_rule = self.settings.get('searchRule')
        if self.player.search_rule not in RANK_RULES:
            self.player.search_rule = 'balanced'
        self.state['searchRule'] = self.player.search_rule
        self.uploader_setting = DATA_DIR / 'preferred-uploaders.txt'
        uploaders = self.settings.get('preferredUploaders') or []
        self.player.preferred_uploaders = uploaders
        self.state['preferredUploaders'] = uploaders
        self.preferences = DATA_DIR / 'appearance.json'
        appearance = self.settings.get('appearance')
        if appearance is not None:
            self.state['appearance'] = appearance
        self.collections = {}
        sources = self.player.sources
        self.state['preferred'] = getattr(sources.preferred, 'key',
                                           'bilibili' if sources.preferred is sources.get('bilibili') else '')
        self.state['videoLibrary'] = getattr(sources.library_service, 'key', '')
        self.state['installMode'] = installation_mode()
        self.state['version'] = APP_VERSION
        self.update_task = None
        self.revision = 0
        self.refresh()

    def _remember(self, key, value):
        """Save a normalized value to settings.json, and legacy files if present."""
        store = getattr(self, 'settings', None)
        if store is not None:
            store.update(**{key: value})

    async def notify(self, title, body):
        engine = getattr(getattr(self, 'player', None), 'engine', None)
        if engine is None or not hasattr(engine, 'call'):
            return
        try:
            await engine.call('notify', timeout=4, title=title, body=body)
        except (RuntimeError, OSError, TimeoutError, AttributeError):
            pass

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
            self._remember('videoLibrary', value)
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
            self._remember('searchRule', value)
            player.search_rule = value
            if player.follow:
                player.follow.rank_rule = value
            self.event('searchRule', value)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'preferredUploaders':
            uploaders = normalize_uploaders(value)
            atomic_write(self.uploader_setting, format_uploaders(uploaders))
            self._remember('preferredUploaders', uploaders)
            player.preferred_uploaders = uploaders
            if player.follow:
                player.follow.preferred_uploaders = uploaders
            self.event('preferredUploaders', uploaders)
            if player.follow and not player.follow.owned:
                await player.follow.action('retry')
            return
        if action == 'searchUploaders':
            query = value.strip() if isinstance(value, str) else ''
            if not query:
                raise ValueError('请输入要搜索的 UP 主名称')
            if len(query) > 80:
                raise ValueError('搜索关键词不能超过 80 个字符')
            results = await player.sources.get('bilibili').search_uploaders(query)
            self.event('uploaderSearch', {'query': query, 'results': results})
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
                    self._remember('videoLibrary', '')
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
            value = normalize_appearance(value)
            atomic_write(self.preferences, json.dumps(value))
            self._remember('appearance', value)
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
                    if count:
                        await self.notify('导入完成', f'已将 {count} 个音视频文件加入「{playlist.name}」')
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
            await self.notify('扫描完成', f'在本地目录中找到 {count} 首音乐')
            return
        if action == 'create':
            self.library.create(value)
        elif action == 'folder':
            chosen = DEFAULT_FOLDER if value == 'default' else await player.engine.call('folder', timeout=300)
            if chosen:
                await player.action('folder', (chosen,))
            return
        elif action == 'open':
            directory = configured_folder(getattr(self, 'settings', None))
            directory.mkdir(parents=True, exist_ok=True)
            os.startfile(directory)
            return
        elif action == 'diagnostics':
            path = await asyncio.to_thread(self.build_diagnostics)
            self.event('diagnostics', str(path))
            self.event('notice', f'诊断包已保存：{path.name}')
            return
        elif action == 'checkUpdate':
            await self.check_update(manual=True)
            return
        elif action == 'api':
            await player.action(action, (bool(value), self.api_port))
            return
        elif action == 'autoReplace':
            if type(value) is not bool:
                raise ValueError('自动替换开关需要布尔值')
            async with player.lock:
                atomic_write(self.replace_setting, '1' if value else '0')
                self._remember('autoReplace', value)
                player.auto_replace = value
                self.event('autoReplace', value)
                if player.follow:
                    await player.follow.action('auto-replace', value)
            return
        elif action == 'quit-on-close':
            self._remember('quitOnClose', value)
            self.event('quitOnClose', self.settings.get('quitOnClose'))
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
                self._remember('autoFollow', self.auto_follow)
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

    def build_diagnostics(self):
        """Create a privacy-conscious support archive with metadata and log tails."""
        folder = DATA_DIR / 'diagnostics'
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        target = folder / f'Sumi-diagnostics-{stamp}.zip'
        if target.exists():
            target = folder / f'Sumi-diagnostics-{stamp}-{os.getpid()}.zip'
        engine = getattr(getattr(self, 'player', None), 'engine', None)
        child = getattr(engine, 'child', None)
        try:
            running = bool(child and child.poll() is None)
        except (OSError, AttributeError):
            running = False
        info = {
            'app': 'Sumi',
            'version': APP_VERSION,
            'installMode': installation_mode(),
            'platform': platform.platform(),
            'python': platform.python_version(),
            'frozen': bool(getattr(sys, 'frozen', False)),
            'packaged': bool(PACKAGED),
            'dataDir': str(DATA_DIR),
            'logDir': str(LOG_DIR),
            'engineRunning': running,
            'engineConnected': getattr(engine, 'socket', None) is not None,
        }
        settings = getattr(self, 'settings', None)
        summary = {'available': settings is not None}
        if settings is not None:
            summary.update({
                'version': settings.get('version'),
                'quitOnClose': settings.get('quitOnClose'),
                'autoFollow': bool(settings.get('autoFollow')),
                'autoReplace': bool(settings.get('autoReplace')),
                'searchRule': settings.get('searchRule'),
                'preferredUploaderCount': len(settings.get('preferredUploaders') or []),
                'customSearchServiceCount': len(settings.get('searchServices') or []),
                'hasCustomMusicFolder': bool(settings.get('musicFolder')),
                'hasCustomAudioFolder': bool(settings.get('audioFolder')),
                'preferredSourceSet': settings.get('preferredSource') is not None,
                'hasAppearance': settings.get('appearance') is not None,
            })
        logs = []
        try:
            for source in sorted(LOG_DIR.glob('*.log')):
                if source.is_file() and source.name.lower() in ('playlist.log', 'desktop.log'):
                    logs.append(source)
        except OSError:
            pass
        with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('info.json', json.dumps(info, ensure_ascii=False, indent=2))
            archive.writestr('settings-summary.json', json.dumps(summary, ensure_ascii=False, indent=2))
            for source in logs:
                try:
                    data = source.read_bytes()
                except OSError:
                    continue
                if len(data) > 1_500_000:
                    data = data[-1_500_000:]
                    archive.writestr(f'logs/{source.name}.tail', data)
                else:
                    archive.writestr(f'logs/{source.name}', data)
        return target

    @staticmethod
    def _update_error_message(error):
        if isinstance(error, httpx.TimeoutException):
            return '检查更新超时，请检查网络后重试'
        if isinstance(error, httpx.HTTPError):
            return '无法连接更新服务器，请检查网络后重试'
        text = str(error).strip()
        return text if text else '检查更新失败，请稍后重试'

    async def check_update(self, manual=False):
        checked_at = time.time()
        mode = installation_mode()
        try:
            client = getattr(getattr(self, 'player', None), 'client', None)
            if client is not None:
                payload = await updates.fetch_latest_release(client)
            else:
                async with httpx.AsyncClient(timeout=10) as temporary:
                    payload = await updates.fetch_latest_release(temporary)
            result = updates.summarize_release(payload, APP_VERSION, mode, checked_at)
        except (httpx.HTTPError, ValueError, RuntimeError, OSError, TypeError) as error:
            LOG.warning('Update check failed: %s', error)
            result = updates.error_result(self._update_error_message(error), APP_VERSION, mode, checked_at)
        try:
            self._remember('lastUpdateCheck', result['checkedAt'])
        except (OSError, ValueError) as error:
            LOG.warning('Could not record update check time: %s', error)
        self.event('update', result)
        if result['status'] == 'available':
            self.event('notice', f"发现新版本 Sumi v{result['latestVersion']}，可在设置中查看")
        elif manual and result['status'] == 'error':
            self.event('notice', result['error'])
        return result

    async def auto_check_update(self):
        # Defer startup I/O so the window and playback engine appear first.
        await asyncio.sleep(5)
        if getattr(self.player, 'quit', None) is not None and self.player.quit.is_set():
            return
        store = getattr(self, 'settings', None)
        if store is None:
            return
        try:
            last = float(store.get('lastUpdateCheck') or 0)
        except (TypeError, ValueError):
            last = 0
        elapsed = time.time() - last
        if elapsed < 0 or elapsed >= updates.CHECK_INTERVAL:
            await self.check_update(manual=False)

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
        async def activate(request):
            supplied = request.headers.get('Authorization', '')
            if not hmac.compare_digest(supplied.encode(), self.token.encode()):
                raise web.HTTPUnauthorized()
            try:
                await self.player.engine.call('activate', timeout=3)
            except (RuntimeError, OSError, TimeoutError):
                raise web.HTTPServiceUnavailable()
            return web.Response(status=204)

        app.router.add_get('/', index)
        app.router.add_post('/rpc', self.command)
        app.router.add_post('/activate', activate)
        app.router.add_static('/assets', assets / 'assets')
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await runner.setup()
        await web.TCPSite(runner, '127.0.0.1', 0).start()
        port = runner.addresses[0][1]
        engine = self.player.engine
        worker = asyncio.create_task(self.player.run(api_port if enabled else None))
        instance_file = DATA_DIR / 'desktop' / 'instance.json'
        self.update_task = None
        try:
            await engine.start(f'http://127.0.0.1:{port}', self.token)
            await engine.call('ping')
            if os.environ.get('SUMI_DIAG'):
                return
            atomic_write(instance_file, json.dumps({'port': port, 'token': self.token}))
            if self.state['musicFolder']:
                try:
                    await self.player.sources.get('local').refresh()
                except (OSError, ValueError) as error:
                    self.event('notice', str(error))
            if self.auto_follow and self.player.index < 0:
                await self.player.action('follow', (True,))
            self.update_task = asyncio.create_task(self.auto_check_update())
            while not worker.done() and engine.child and engine.child.poll() is None:
                await asyncio.sleep(.2)
        finally:
            if self.update_task is not None:
                self.update_task.cancel()
                await asyncio.gather(self.update_task, return_exceptions=True)
            self.player.quit.set()
            try:
                await worker
            finally:
                try:
                    await runner.cleanup()
                finally:
                    try:
                        current = json.loads(instance_file.read_text(encoding='utf8'))
                        if current.get('token') == self.token:
                            instance_file.unlink(missing_ok=True)
                    except (OSError, ValueError):
                        pass
