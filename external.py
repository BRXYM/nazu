"""Search providers run independently. Only metadata and media URLs cross the boundary."""
from dataclasses import asdict
from hashlib import sha256
import json
from urllib.parse import unquote, urlsplit

import httpx

from audio_cache import atomic_write
from engine import media_url
from library import Song, duration_seconds
from sources import DATA_DIR


def endpoint(value):
    url = urlsplit(media_url(value))
    if url.hostname not in ('127.0.0.1', 'localhost', '::1') and url.scheme != 'https':
        raise ValueError('远程搜索服务请使用 HTTPS')
    if url.query or url.fragment:
        raise ValueError('搜索服务根地址不能包含参数或片段')
    return value.rstrip('/')


def direct_song(url, title='', author='', duration=0):
    url = media_url(url)
    filename = unquote(urlsplit(url).path.split('/')[-1])
    return Song('', str(title or filename or '网络音频'), str(author), duration_seconds(duration),
                source='url', source_id=sha256(url.encode()).hexdigest(), media_url=url)


class Direct:
    async def search(self, query):
        return [direct_song(query)], 0

    async def resolve(self, song):
        return dict(asdict(song), audioUrl=media_url(song.media_url))


class SearchService:
    def __init__(self, name, base):
        self.name = name.strip()
        if not 1 <= len(self.name) <= 32:
            raise ValueError('请输入 1 到 32 字的服务名称')
        self.base = endpoint(base)
        self.key = 'service-' + sha256(self.base.encode()).hexdigest()[:20]

    async def get(self, path, **params):
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            response = await client.get(self.base + path, params=params)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError('搜索接口需返回 JSON 对象')
            return data

    async def search(self, query):
        data = await self.get('/search', q=query)
        if not isinstance(data.get('tracks'), list):
            raise ValueError('搜索结果缺少 tracks 数组')
        songs = {}
        for row in data['tracks']:
            if not isinstance(row, dict):
                continue
            url = row.get('url') or ''
            if url:
                media_url(url)
            uid = str(row['id']) if row.get('id') is not None else ''
            if not uid and not url:
                continue
            key = uid or sha256(url.encode()).hexdigest()
            songs[key] = Song('', str(row.get('title') or key), str(row.get('artist') or row.get('author') or ''),
                              duration_seconds(row.get('duration')), source=self.key, source_id=key,
                              media_url=url, refreshable=bool(uid and not url))
        return list(songs.values()), 0

    async def resolve(self, song):
        url = song.media_url
        if song.refreshable:
            data = await self.get('/resolve', id=song.source_id)
            url = data.get('url')
        return dict(asdict(song), audioUrl=media_url(url))


class Registry:
    def __init__(self, path=DATA_DIR / 'search-services.json', settings=None):
        self.path = path
        self.settings = settings
        self.preference = path.with_name('preferred-search.txt')
        self.items = {}
        if settings is not None:
            rows = settings.get('searchServices') or []
        elif path.is_file():
            rows = json.loads(path.read_text(encoding='utf8'))
        else:
            rows = []
        for item in rows:
            try:
                service = SearchService(**item)
            except (TypeError, ValueError):
                continue
            self.items[service.key] = service

    def preferred_key(self):
        if self.settings is not None:
            return self.settings.get('preferredSource')
        if self.preference.is_file():
            return self.preference.read_text(encoding='utf8').strip()
        return None

    @property
    def preferred(self):
        key = self.preferred_key()
        return self.items.get(key) if key else None

    def select(self, key):
        if key and key != 'bilibili' and key not in self.items:
            raise ValueError('搜索服务不存在')
        atomic_write(self.preference, key)
        if self.settings is not None:
            self.settings.update(preferredSource=key)

    def update(self, service=None, remove=None):
        items = dict(self.items)
        if service:
            items[service.key] = service
        if remove:
            items.pop(remove, None)
        config = [dict(name=item.name, base=item.base) for item in items.values()]
        atomic_write(self.path, json.dumps(config, ensure_ascii=False))
        if self.settings is not None:
            self.settings.update(searchServices=config)
        self.items = items
