import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

from audio_cache import read_index
from library import Library, Song
from providers import Bilibili, LocalMusic
from sources import installation_mode, migrate_data_dir, resolve_data_dir
from unittest.mock import AsyncMock, Mock


class SourceTests(unittest.IsolatedAsyncioTestCase):
    def test_legacy_data_directory_migration(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            legacy = base / 'CloudMusicBiu'
            (legacy / 'logs').mkdir(parents=True)
            (legacy / 'playlists.json').write_text('{"version":1,"playlists":[]}', encoding='utf8')
            (legacy / 'logs' / 'playlist.log').write_text('log', encoding='utf8')
            current = migrate_data_dir(base)
            self.assertEqual(current, base / 'Sumi')
            self.assertFalse(legacy.exists())
            self.assertEqual((current / 'playlists.json').read_text(encoding='utf8'), '{"version":1,"playlists":[]}')
            self.assertTrue((current / 'logs' / 'playlist.log').is_file())

    def test_previous_data_directory_migration(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            legacy = base / 'Daizou'
            legacy.mkdir()
            (legacy / 'playlists.json').write_text('{"version":1,"playlists":[]}', encoding='utf8')
            current = migrate_data_dir(base)
            self.assertEqual(current, base / 'Sumi')
            self.assertFalse(legacy.exists())
            self.assertTrue((current / 'playlists.json').is_file())

    def test_nazu_data_directory_migration(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            legacy = base / 'Nazu'
            legacy.mkdir()
            (legacy / 'playlists.sqlite3').write_bytes(b'sqlite')
            (legacy / 'search-rule.txt').write_text('1', encoding='utf8')
            current = migrate_data_dir(base)
            self.assertEqual(current, base / 'Sumi')
            self.assertFalse(legacy.exists())
            self.assertEqual((current / 'playlists.sqlite3').read_bytes(), b'sqlite')
            self.assertTrue((current / 'search-rule.txt').is_file())

    def test_portable_data_directory(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / 'Sumi'
            app.mkdir()
            base = root / 'local'
            self.assertEqual(resolve_data_dir(app, True, base), base / 'Sumi')
            (app / 'portable.flag').write_text('portable', encoding='utf8')
            self.assertEqual(resolve_data_dir(app, True, base), app / 'data')
            self.assertEqual(resolve_data_dir(app, False, base), base / 'Sumi')

    def test_installation_mode_distinguishes_development_installer_and_portable(self):
        with TemporaryDirectory() as temp:
            app = Path(temp) / 'Sumi'
            app.mkdir()
            self.assertEqual(installation_mode(app, False), 'development')
            self.assertEqual(installation_mode(app, True), 'installed')
            (app / 'portable.flag').write_text('portable', encoding='utf8')
            self.assertEqual(installation_mode(app, True), 'portable')
            self.assertEqual(installation_mode(app, False), 'development')

    def test_existing_data_directory_is_not_overwritten(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            current = base / 'Sumi'
            legacy = base / 'Daizou'
            current.mkdir()
            legacy.mkdir()
            (current / 'playlist.txt').write_text('new', encoding='utf8')
            (legacy / 'playlist.txt').write_text('old', encoding='utf8')
            self.assertEqual(migrate_data_dir(base), current)
            self.assertEqual((current / 'playlist.txt').read_text(encoding='utf8'), 'new')
            self.assertTrue(legacy.exists())

    async def test_legacy_library_and_mixed_playlist(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'playlists.json'
            legacy = {'version': 1, 'playlists': [{'id': 'a', 'name': '歌单', 'songs': [
                {'title': '版本一', 'bvid': 'BV1BZbSzZEGT', 'page': 2}]}]}
            path.write_text(json.dumps(legacy))
            library = Library(path)
            folder = root / '音乐'
            folder.mkdir()
            with wave.open(str(folder / '测试.wav'), 'wb') as output:
                output.setparams((1, 2, 44100, 0, 'NONE', 'NONE'))
                output.writeframes(bytes(88200))
            provider = LocalMusic(root / 'folder.txt')
            self.assertEqual(await provider.refresh(folder), 1)
            songs, _ = await provider.search('测试')
            self.assertEqual(library.add(library.get('a'), songs), 1)
            reopened = Library(path).get('a')
            self.assertEqual(reopened.songs[0], Song('BV1BZbSzZEGT', '版本一', page=2))
            self.assertEqual(reopened.songs[1].source, 'local')
            stream = await LocalMusic(root / 'folder.txt').resolve(reopened.songs[1])
            self.assertEqual(stream['path'], folder / '测试.wav')
            self.assertEqual(json.loads(path.read_text()), legacy)
            self.assertTrue(path.with_suffix('.sqlite3').exists())

    def test_legacy_audio_index(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            entries = {'files': {'a': {'size': 5}}, 'netease': {'曲目': {'id': 123}}}
            (root / 'biu-index.json').write_text(json.dumps(entries))
            self.assertEqual(read_index(root), entries)
            self.assertTrue((root / 'biu-index.sqlite3').exists())
            self.assertEqual(read_index(root), entries)

    async def test_web_video_search_and_authorized_library(self):
        player = Mock()
        player.engine.call = AsyncMock(return_value=[
            {'bvid': 'BV1BZbSzZEGT', 'title': '测试视频', 'author': '作者', 'author_mid': '778899',
             'duration': '03:05', 'play': 10429203},
            {'bvid': 'invalid', 'title': '忽略'}])
        provider = Bilibili(player)
        songs, _ = await provider.search('测试 视频')
        self.assertEqual(len(songs), 1)
        self.assertEqual(songs[0].duration, 185)
        self.assertEqual(songs[0].play, 10429203)
        self.assertEqual(songs[0].author_mid, '778899')
        player.engine.call.assert_awaited_once_with('bili-search', query='测试 视频', timeout=23)
        local = player.sources.get.return_value
        local.scanned, local.entries, local.imported = True, {}, ()
        library = player.sources.library_service
        library.get = AsyncMock(return_value={'url': 'https://example.org/video.mp4'})
        self.assertEqual((await provider.resolve(songs[0]))['audioUrl'], 'https://example.org/video.mp4')
        library.get.assert_awaited_once_with('/resolve', id='BV1BZbSzZEGT', page=1)
        player.sources.library_service = None
        player.engine.call.reset_mock()
        player.engine.call.return_value = {
            'audioUrl': 'https://cn-ls.bilivideo.com/audio.m4s', 'duration': 185.4, 'page': 1,
            'cid': 42, 'author_mid': '778899', 'cover': 'http://i0.hdslb.com/cover.jpg',
        }
        stream = await provider.resolve(songs[0])
        player.engine.call.assert_awaited_once_with(
            'bili-resolve', bvid='BV1BZbSzZEGT', page=1, timeout=30)
        self.assertTrue(stream['direct'])
        self.assertEqual(stream['audioUrl'], 'https://cn-ls.bilivideo.com/audio.m4s')
        self.assertEqual(stream['duration'], 185)
        self.assertEqual(stream['author_mid'], '778899')
        self.assertEqual(stream['cover'], 'https://i0.hdslb.com/cover.jpg')

    async def test_bilibili_uploader_search_is_cleaned_and_keeps_unique_mids(self):
        player = Mock()
        player.engine.call = AsyncMock(return_value=[
            {'mid': '1475762', 'name': '音乐', 'info': '600粉丝 · 0个视频'},
            {'mid': 1475762, 'name': '重复'},
            {'mid': 'bad', 'name': '忽略'},
            {'mid': '32708543', 'name': '大家的音乐机\n', 'info': '160万粉丝'},
            {'mid': '607217518', 'name': ''},
        ])
        provider = Bilibili(player)
        self.assertEqual(await provider.search_uploaders(' 音乐 '), [
            {'mid': '1475762', 'name': '音乐', 'info': '600粉丝 · 0个视频'},
            {'mid': '32708543', 'name': '大家的音乐机', 'info': '160万粉丝'},
        ])
        player.engine.call.assert_awaited_once_with('bili-uploader-search', query='音乐', timeout=25)
        self.assertEqual(await provider.search_uploaders('  '), [])
        player.engine.call.assert_awaited_once()

    async def test_bilibili_resolve_rejects_missing_or_foreign_audio(self):
        player = Mock()
        local = player.sources.get.return_value
        local.scanned, local.entries, local.imported = True, {}, ()
        player.sources.library_service = None
        player.engine.call = AsyncMock(side_effect=[
            {'audioUrl': 'https://evil.example/audio.m4s', 'duration': 185},
            RuntimeError('B 站音轨获取失败'),
            ['not', 'a', 'dict'],
        ])
        provider = Bilibili(player)
        song = Song('BV1BZbSzZEGT', '测试视频', '作者', 185)
        for _ in range(3):
            with self.assertRaisesRegex(RuntimeError, '音轨'):
                await provider.resolve(song)
