from dataclasses import asdict, dataclass, replace
from storage import read_data, write_data
from pathlib import Path
import re
from uuid import uuid4


BVID = re.compile(r'BV[a-zA-Z0-9]{10}')


def duration_seconds(value):
    try:
        seconds = 0
        for part in str(value).split(':'):
            seconds = seconds * 60 + int(part)
        return max(0, seconds)
    except ValueError:
        return 0


@dataclass(frozen=True)
class Song:
    bvid: str
    title: str
    author: str = ''
    duration: int = 0
    page: int = 1
    source: str = "bilibili"
    source_id: str = ""
    media_url: str = ""
    refreshable: bool = False
    play: int = 0
    author_mid: str = ""

    @property
    def key(self):
        if self.source != 'bilibili':
            return self.source, self.source_id
        return self.bvid, self.page

    @classmethod
    def from_result(cls, result):
        try:
            play = max(0, int(float(result.get('play', 0))))
        except (ValueError, TypeError):
            play = 0
        author_mid = result.get('author_mid') or result.get('mid') or result.get('uploader_mid') or ''
        return cls(result['bvid'], result.get('title') or result['bvid'], result.get('author') or '',
                   duration_seconds(result.get('duration', 0)), int(result.get('page', 1)),
                   play=play, author_mid=str(author_mid).strip())


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    songs: tuple[Song, ...] = ()


class Library:
    def __init__(self, path):
        self.path = Path(path)
        data = read_data(self.path)
        if data is None:
            self.playlists = (Playlist(uuid4().hex, '我的收藏'),)
            self._save(self.playlists)
            return
        try:
            if not isinstance(data, dict):
                raise ValueError('invalid format')
            if data['version'] != 1:
                raise ValueError('unsupported version')
            self.playlists = tuple(Playlist(row['id'], row['name'], tuple(Song(**song) for song in row['songs']))
                                   for row in data['playlists'])
            if not self.playlists or len({row.id for row in self.playlists}) != len(self.playlists):
                raise ValueError('invalid playlists')
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f'歌单文件无法读取：{self.path}') from error

        if not self.path.with_suffix('.sqlite3').exists():
            self._save(self.playlists)

    def _save(self, playlists):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {'version': 1, 'playlists': [asdict(playlist) for playlist in playlists]}
        write_data(self.path, data)
        self.playlists = playlists

    def get(self, playlist_id):
        return next((row for row in self.playlists if row.id == playlist_id), None)

    def _name(self, name, except_id=None):
        name = name.strip()
        if not 1 <= len(name) <= 60:
            raise ValueError('歌单名称需要 1 到 60 个字符')
        if any(row.id != except_id and row.name.casefold() == name.casefold() for row in self.playlists):
            raise ValueError('已有同名歌单')
        return name

    def create(self, name):
        playlist = Playlist(uuid4().hex, self._name(name))
        self._save((*self.playlists, playlist))
        return playlist

    def _change(self, playlist):
        self._save(tuple(playlist if row.id == playlist.id else row for row in self.playlists))

    def rename(self, playlist, name):
        self._change(replace(playlist, name=self._name(name, playlist.id)))

    def delete(self, playlist):
        remaining = tuple(row for row in self.playlists if row.id != playlist.id)
        self._save(remaining or (Playlist(uuid4().hex, '我的收藏'),))

    def add(self, playlist, songs):
        known = {song.key for song in playlist.songs}
        unique = []
        for song in songs:
            if song.key not in known:
                known.add(song.key)
                unique.append(song)
        if unique:
            self._change(replace(playlist, songs=(*playlist.songs, *unique)))
        return len(unique)

    def remove(self, playlist, keys):
        self._change(replace(playlist, songs=tuple(song for song in playlist.songs if song.key not in keys)))

    def move(self, playlist, index, shift):
        target = index + shift
        if not 0 <= target < len(playlist.songs):
            return index
        songs = list(playlist.songs)
        songs[index], songs[target] = songs[target], songs[index]
        self._change(replace(playlist, songs=tuple(songs)))
        return target
