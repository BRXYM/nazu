import asyncio
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from storage import atomic_write, read_data, write_data
from library import BVID, Song
from hashlib import sha256
from dataclasses import asdict
from uuid import uuid4
from sources import CREATE_NO_WINDOW, RUNTIME, DATA_DIR, PACKAGED, ROOT, USER_AGENT, APP_DIR


DEFAULT_FOLDER = (APP_DIR if PACKAGED else ROOT) / 'AudioCache'
SETTING = DATA_DIR / 'audio-folder.txt'


def configured_folder(settings=None):
    try:
        value = settings.get('audioFolder') if settings is not None else ''
        if value:
            folder = Path(value)
            if folder.is_absolute():
                return folder
        folder = Path(SETTING.read_text(encoding='utf8').strip())
        if folder.is_absolute():
            return folder
    except (OSError, ValueError):
        pass
    return DEFAULT_FOLDER


def read_index(folder):
    path = folder / 'biu-index.json'
    data = read_data(path)
    if data is None:
        return {'files': {}, 'netease': {}}
    if not isinstance(data, dict) or not all(isinstance(data.get(k), dict) for k in ('files', 'netease')):
        raise ValueError('缓存索引格式错误')
    if not path.with_suffix('.sqlite3').exists():
        write_data(path, data)
    return data


def cloud_key(track):
    return json.dumps([track.title, track.artist, track.album], ensure_ascii=False)


class AudioCache:
    def __init__(self, client, notify, folder=None, settings=None):
        self.client = client
        self.notify = notify
        self.settings = settings
        self.folder = folder or configured_folder(settings)
        self.pending = {}
        self.slots = asyncio.Semaphore(2)

    def change(self, folder):
        folder = Path(folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        read_index(folder)
        with NamedTemporaryFile(dir=folder):
            pass
        if folder == DEFAULT_FOLDER:
            SETTING.unlink(missing_ok=True)
            if self.settings is not None:
                self.settings.update(audioFolder='')
        else:
            atomic_write(SETTING, str(folder))
            if self.settings is not None:
                self.settings.update(audioFolder=str(folder))
        self.folder = folder

    def find(self, bvid, page):
        if not BVID.fullmatch(bvid) or type(page) is not int or page < 1:
            return None
        key = f'{bvid}-{page}'
        path = self.folder / (key + '.m4a')
        try:
            record = read_index(self.folder)['files'].get(key)
            if not record or path.is_symlink() or path.stat().st_size != record['size']:
                return None
            if Song.from_result(record).key != (bvid, page):
                return None
            with path.open('rb') as source:
                if source.read(8)[4:] != b'ftyp':
                    return None
            return {**record, 'id': 'sumi:local:' + key, 'path': path}
        except (ValueError, OSError, KeyError, TypeError):
            return None

    def mapping(self, track):
        try:
            return read_index(self.folder)['netease'].get(cloud_key(track))
        except (OSError, ValueError):
            return None

    def cached(self, song):
        if song.bvid:
            return self.find(song.bvid, song.page) or self.by_key(self.media_key(song)) or self.by_key(sha256(json.dumps(('legacy', f'{song.bvid}-{song.page}')).encode()).hexdigest())
        return self.by_key(self.media_key(song))

    @staticmethod
    def media_key(song):
        return sha256(json.dumps(song.key).encode()).hexdigest()

    def by_key(self, key):
        if not isinstance(key, str) or len(key) != 64 or not all(c in '0123456789abcdef' for c in key):
            return None
        try:
            record = read_index(self.folder)['files'][key]
            path = self.folder / (key + '.m4a')
            if path.is_symlink() or path.stat().st_size != record['size']:
                return None
            with path.open('rb') as source:
                if source.read(8)[4:] != b'ftyp':
                    return None
            return {**record, 'path': path, 'cache_key': key}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def mapped(self, record):
        if 'cache_key' in record:
            return self.by_key(record['cache_key'])
        return self.find(record.get('bvid', ''), record.get('page', 1))

    def save(self, stream, track, song_id, offset=0):
        if not stream.get('cache_key'):
            return
        data = read_index(self.folder)
        data['netease'][cloud_key(track)] = dict(id=song_id, title=track.title, artist=track.artist,
            album=track.album, cache_key=stream['cache_key'], offset=offset)
        write_data(self.folder / 'biu-index.json', data)

    async def prepare(self, song, stream):
        key = self.media_key(song)
        folder = self.folder
        cached = self.by_key(key)
        if cached:
            return cached
        if (folder, key) not in self.pending:
            self.pending[folder, key] = asyncio.create_task(self.extract(folder, key, song, stream))
        task = self.pending[folder, key]
        return await asyncio.shield(task)

    async def extract(self, folder, key, song, stream):
        raw = folder / (uuid4().hex + '.part')
        output = folder / (uuid4().hex + '.m4a')
        try:
            folder.mkdir(parents=True, exist_ok=True)
            async with self.slots:
                source = stream.get('path')
                if not source:
                    self.notify('正在读取媒体 · ' + song.title[:45])
                    async with self.client.stream('GET', stream['audioUrl'], timeout=30, follow_redirects=True,
                                                  headers={'User-Agent': USER_AGENT}) as response:
                        response.raise_for_status()
                        if response.headers.get('content-type', '').startswith('text/'):
                            raise ValueError('需要可直接访问的音视频文件，请使用外部服务解析网页')
                        with raw.open('xb') as target:
                            async for chunk in response.aiter_bytes(262144):
                                target.write(chunk)
                    source = raw
                self.notify('正在提取音轨 · ' + song.title[:45])
                if PACKAGED:
                    exe = str(RUNTIME / 'ffmpeg.exe')
                else:
                    from imageio_ffmpeg import get_ffmpeg_exe
                    exe = get_ffmpeg_exe()
                process = await asyncio.create_subprocess_exec(
                    exe, '-nostdin', '-loglevel', 'error', '-protocol_whitelist', 'file',
                    '-format_whitelist', 'mov,matroska,webm,avi,flv,mpegts,mpeg,asf,wav,flac,ogg,mp3,aac,ac3,aiff,ape,mpc,wv,amr,rm,opus',
                    '-i', str(source), '-map', '0:a:0', '-vn', '-sn', '-dn', '-c:a', 'aac', '-b:a', '192k',
                    '-movflags', '+faststart', str(output), stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
                try:
                    code = await process.wait()
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
                if code or not output.exists() or output.stat().st_size < 128:
                    raise ValueError('没有可提取的音轨，或媒体格式不受支持')
                data = read_index(folder)
                record = dict(asdict(song), size=output.stat().st_size, cover=stream.get('cover', ''))
                path = folder / (key + '.m4a')
                output.replace(path)
                data['files'][key] = record
                write_data(folder / 'biu-index.json', data)
                self.notify('已提取音轨 · ' + song.title[:45])
                return {**record, 'path': path, 'cache_key': key}
        finally:
            self.pending.pop((folder, key), None)
            raw.unlink(missing_ok=True)
            output.unlink(missing_ok=True)

    async def close(self):
        tasks = tuple(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def play_stream(engine, stream, offset=0):
    url = stream['audioUrl'] if stream.get('direct') and stream.get('audioUrl') else engine.register(stream)
    return await engine.call('play', url=url, offset=offset, timeout=13,
                             title=stream.get('title', ''), artist=stream.get('author', ''))
