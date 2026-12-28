import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import httpx
import mutagen

from audio_cache import atomic_write
from library import BVID, Song
from external import Registry, Direct
from sources import DATA_DIR


@dataclass(frozen=True)
class Capabilities:
    name: str
    directory: bool = False
    playlist_import: bool = False


class Source(Protocol):
    capabilities: Capabilities

    async def search(self, query: str) -> tuple[list[Song], int]: ...
    async def resolve(self, song: Song) -> dict: ...


class ImportedFiles:
    def import_files(self, paths):
        songs = []
        for value in paths:
            path = Path(value).resolve()
            if path.is_file():
                uid = sha256(str(path).casefold().encode()).hexdigest()
                songs.append(Song('', path.stem, '本地文件', source='file', source_id=uid, media_url=str(path)))
        return songs

    async def resolve(self, song):
        path = Path(song.media_url)
        if not path.is_file():
            raise ValueError('找不到原始媒体文件')
        return dict(asdict(song), path=path)


class LocalMusic:
    capabilities = Capabilities('本地音乐', directory=True)
    extensions = {'.mp3', '.flac', '.wav', '.m4a', '.ogg', '.opus', '.mp4', '.webm', '.m4v', '.mkv', '.avi', '.flv', '.mov', '.mpeg', '.wmv', '.ts', '.mpg', '.m2ts'}

    def __init__(self, setting=DATA_DIR / 'music-folder.txt', settings=None):
        self.setting = setting
        self.settings = settings
        self.root = Path.home() / 'Music'
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r'Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders') as key:
                self.root = Path(winreg.QueryValueEx(key, 'My Music')[0])
        except (ImportError, OSError):
            pass
        self.imported = ()
        self.scanned = False
        self.entries = {}
        self.lock = asyncio.Lock()
        configured = settings.get('musicFolder') if settings is not None else ''
        if configured:
            path = Path(configured)
            if path.is_absolute():
                self.root = path
        elif setting.is_file():
            path = Path(setting.read_text(encoding='utf8').strip())
            if path.is_absolute():
                self.root = path

    @staticmethod
    def scan(root):
        if not root.is_dir():
            raise ValueError('本地音乐目录不可用')
        found = {}
        for path in root.walk(follow_symlinks=False):
            folder, directories, files = path
            directories[:] = [name for name in directories if not (folder / name).is_junction()]
            for name in sorted(files, key=str.casefold):
                file = folder / name
                if file.suffix.lower() not in LocalMusic.extensions or file.is_symlink():
                    continue
                try:
                    audio = mutagen.File(file, easy=True)
                    if audio is None:
                        if file.suffix.lower() not in ('.mp4', '.webm', '.m4v', '.mkv', '.avi', '.flv', '.mov', '.mpeg', '.wmv', '.ts', '.mpg', '.m2ts'):
                            continue
                        title, artist, length = file.stem, '本地视频', 0
                    else:
                        title = str(audio.get('title', [file.stem])[0])
                        artist = str(audio.get('artist', ['本地音乐'])[0])
                        length = round(audio.info.length)
                except (OSError, mutagen.MutagenError, ValueError, TypeError, IndexError, AttributeError):
                    continue
                uid = sha256(str(file).casefold().encode()).hexdigest()
                found[uid] = (Song('', title, artist, length, source='local', source_id=uid), file)
        return found

    async def refresh(self, folder=None):
        async with self.lock:
            root = Path(folder).resolve() if folder else self.root
            if root is None:
                raise ValueError('请先在设置中选择音乐目录')
            entries = await asyncio.to_thread(self.scan, root)
            if folder:
                atomic_write(self.setting, str(root))
                if self.settings is not None:
                    self.settings.update(musicFolder=str(root))
            self.root, self.entries = root, entries
            self.scanned = True
            return len(entries)

    async def search(self, query):
        if not self.scanned and self.root.is_dir():
            await self.refresh()
        from netease import normalized
        terms = [normalized(term) for term in query.split()]
        songs = {path: song for song, path in self.entries.values()}
        for song in self.imported:
            songs.setdefault(Path(song.media_url), song)
        return [song for song in songs.values()
                if all(term in normalized(song.title + ' ' + song.author) for term in terms)], 0

    async def resolve(self, song):
        if song.source_id not in self.entries:
            await self.refresh()
        pair = self.entries.get(song.source_id)
        if not pair or not pair[1].is_file() or pair[1].is_symlink() or not pair[1].resolve().is_relative_to(self.root):
            raise ValueError('本地文件已移动或不在所选目录')
        return {**asdict(pair[0]), 'path': pair[1], 'id': 'sumi:local:' + song.source_id}


class NeteasePlaylist:
    capabilities = Capabilities('网易云音乐', playlist_import=True)

    def __init__(self, player):
        self.player = player

    async def search(self, query):
        from favorites import collection
        _, tracks = await collection(self.player, 'netease', query)
        return tracks, 0

    async def resolve(self, song):
        from netease import normalized
        from audio_cache import read_index
        cache = self.player.cache
        records = read_index(cache.folder)['netease'].values()
        for record in sorted(records, key=lambda row: str(row.get('album', '')).startswith('playlist:')):
            if str(record.get('id')) == song.source_id:
                cached = cache.mapped(record)
                if cached:
                    return cached
        title = normalized(song.title)
        artist = normalized(song.author.split(' / ')[0])
        matches, _ = await self.player.find_tracks(song.title + ' ' + song.author)
        for candidate in matches:
            key = normalized(candidate.title + candidate.author)
            if title and artist and title in key and artist in key:
                if song.duration and candidate.duration and abs(candidate.duration - song.duration) > 12:
                    continue
                if any(tag in key and tag not in title for tag in ('翻唱', '伴奏', 'live', 'remix', '加速')):
                    continue
                return await self.player.prepare(candidate)
        raise ValueError('没有匹配的音源，请手动搜索添加')

class Bilibili:
    capabilities = Capabilities('哔哩哔哩')

    def __init__(self, player):
        self.player = player

    async def search(self, query):
        if not query.strip():
            return [], 0
        rows = await self.player.engine.call('bili-search', query=query, timeout=23)
        return [Song.from_result(row) for row in rows if BVID.fullmatch(row.get('bvid', ''))], 0

    async def search_uploaders(self, query):
        query = query.strip() if isinstance(query, str) else ''
        if not query:
            return []
        rows = await self.player.engine.call('bili-uploader-search', query=query, timeout=25)
        if not isinstance(rows, list):
            return []
        results = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            mid = str(row.get('mid') or '').strip()
            name = str(row.get('name') or '').replace('\r', ' ').replace('\n', ' ').strip()
            if not (mid.isascii() and mid.isdigit() and len(mid) <= 20) or not name:
                continue
            if mid in seen:
                continue
            seen.add(mid)
            info = str(row.get('info') or '').replace('\r', ' ').replace('\n', ' ').strip()
            results.append({'mid': mid, 'name': name[:60].strip(), 'info': info[:160]})
            if len(results) >= 24:
                break
        return results

    async def resolve(self, song):
        local = self.player.sources.get('local')
        if not local.scanned and local.root.is_dir():
            await local.refresh()
        files = [item for item, path in local.entries.values() if song.bvid.casefold() in path.stem.casefold()]
        files.extend(item for item in local.imported if song.bvid.casefold() in Path(item.media_url).stem.casefold())
        for item in files:
            provider = self.player.sources.get(item.source)
            stream = await provider.resolve(item)
            if song.bvid.casefold() in stream['path'].stem.casefold():
                return stream
        service = self.player.sources.library_service
        if service:
            from engine import media_url
            try:
                result = await service.get('/resolve', id=song.bvid, page=song.page)
                return dict(asdict(song), audioUrl=media_url(result.get('url')))
            except (RuntimeError, ValueError, OSError, httpx.HTTPError, KeyError, TypeError):
                pass
        try:
            data = await self.player.engine.call('bili-resolve', bvid=song.bvid, page=song.page, timeout=30)
        except (RuntimeError, ValueError, OSError, TimeoutError) as error:
            raise RuntimeError('该视频尚无可用音轨：' + str(error)) from error
        if not isinstance(data, dict):
            raise RuntimeError('该视频尚无可用音轨')
        try:
            audio_url = data.get('audioUrl')
            if not isinstance(audio_url, str) or not audio_url:
                raise ValueError('音轨地址缺失')
            parsed = urlsplit(audio_url)
            host = (parsed.hostname or '').lower()
            if parsed.scheme != 'https' or parsed.username is not None or not host.endswith(
                    ('.bilivideo.com', '.bilivideo.cn', '.hdslb.com')):
                raise ValueError('音轨地址无效')
            duration = int(round(float(data.get('duration') or song.duration or 0)))
            page = int(data.get('page') or song.page)
            author_mid = str(data.get('author_mid') or song.author_mid or '').strip()
            from artwork import video_cover
            return dict(asdict(song), audioUrl=audio_url, direct=True, duration=duration, page=page,
                        cid=data.get('cid'), cover=video_cover(data.get('cover')),
                        author_mid=author_mid)
        except (ValueError, TypeError, KeyError) as error:
            raise RuntimeError('该视频尚无可用音轨') from error


class Sources:
    def __init__(self, player, settings=None):
        self.settings = settings
        self.services = Registry(settings=settings)
        self.direct = Direct()
        self.files = ImportedFiles()
        self.providers: dict[str, Source] = {
            'bilibili': Bilibili(player),
            'local': LocalMusic(settings=settings),
            'netease': NeteasePlaylist(player),
        }

    @property
    def library_service(self):
        if self.settings is not None:
            key = self.settings.get('videoLibrary') or ''
        else:
            setting = self.services.path.with_name('video-library.txt')
            key = setting.read_text('utf8').strip() if setting.is_file() else ''
        return self.services.items.get(key) if key else None

    @property
    def preferred(self):
        registry = self.services
        if registry.preferred:
            return registry.preferred
        if registry.preferred_key() == '':
            return self.get('local')
        return self.get('bilibili')

    def describe(self):
        sources = {key: asdict(provider.capabilities) for key, provider in self.providers.items()}
        sources['url'] = asdict(Capabilities('媒体直链'))
        for key, item in self.services.items.items():
            sources[key] = dict(name=item.name, base=item.base)
        return sources

    def get(self, key):
        if key == 'file':
            return self.files
        if key == 'url':
            return self.direct
        if key in self.services.items:
            return self.services.items[key]
        if key not in self.providers:
            raise ValueError('当前音源不可用')
        return self.providers[key]
