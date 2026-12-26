import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from imageio_ffmpeg import get_ffmpeg_exe

from audio_cache import AudioCache, configured_folder, play_stream
from controller import Controller
from library import Song
from netease import Track


class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_extract_audio_and_reopen_without_original_video(self):
        track = Track('cloudmusic.exe', '歌曲', '歌手', '专辑', 'playing', 0, None)
        with TemporaryDirectory() as temp, patch('audio_cache.SETTING', Path(temp) / 'settings.txt'):
            root = Path(temp)
            source = root / 'test.mp4'
            ffmpeg = get_ffmpeg_exe()
            create = await asyncio.create_subprocess_exec(
                ffmpeg, '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=160x90:d=2',
                '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo', '-t', '2', '-c:v', 'mpeg4',
                '-c:a', 'aac', str(source))
            self.assertEqual(await create.wait(), 0)
            async with httpx.AsyncClient() as client:
                cache = AudioCache(client, lambda _: None)
                folder = root / '本地 音乐'
                cache.change(folder)
                self.assertEqual(configured_folder(), folder)
                song = Song('', '视频', source='file', source_id='example')
                stream = await cache.prepare(song, {'path': source})
                cache.save(stream, track, 1234, 1.25)
                inspect = await asyncio.create_subprocess_exec(ffmpeg, '-i', str(stream['path']),
                                                               stderr=asyncio.subprocess.PIPE)
                _, details = await inspect.communicate()
                self.assertIn(b'Audio: aac', details)
                self.assertNotIn(b'Video:', details)
                source.rename(root / 'moved.mp4')
                cache = AudioCache(client, self.fail)
                self.assertIsNone(cache.mapping(Track(track.source,track.title,'另一位',track.album,'playing',0,None)))
                controller = Controller(lambda *_: None, cache=cache)
                controller.take_over = AsyncMock()
                controller.catalog = AsyncMock()
                await controller.lookup(track)
                controller.catalog.song.assert_not_called()
                args = controller.take_over.await_args.args
                self.assertEqual(args[2]['path'], stream['path'])
                self.assertEqual(args[3], 1.25)
                args[2]['path'].write_bytes(b'incomplete')
                self.assertIsNone(cache.cached(song))
                self.assertEqual(cache.mapping(track)['id'], 1234)

    async def test_direct_bilibili_stream_skips_cache_and_registers_no_file(self):
        engine = AsyncMock()
        engine.register = AsyncMock()
        engine.call = AsyncMock(return_value='playing')
        stream = {'direct': True, 'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s',
                  'title': '测试曲', 'author': 'UP主'}
        self.assertEqual(await play_stream(engine, stream, 12.5), 'playing')
        engine.register.assert_not_called()
        engine.call.assert_awaited_once_with(
            'play', url='https://cn-ls.bilivideo.com/a.m4s', offset=12.5, timeout=13,
            title='测试曲', artist='UP主')

    async def test_remote_bilibili_audio_downloads_for_fingerprint(self):
        from fingerprint import Fingerprinter
        seen = {}
        def handler(request):
            seen['referer'] = request.headers.get('referer')
            return httpx.Response(200, content=b'x' * 256)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            fingerprint = Fingerprinter(client)
            async def fake_file(path, seconds):
                seen['path'] = path
                seen['seconds'] = seconds
                seen['data'] = path.read_bytes()
                return [1, 2, 3]
            fingerprint.file = fake_file
            self.assertEqual(await fingerprint.remote_audio('https://cn-ls.bilivideo.com/a.m4s'), [1, 2, 3])
            with self.assertRaises(ValueError):
                await fingerprint.remote_audio('https://evil.example/a.m4s')
        self.assertEqual(seen['referer'], 'https://www.bilibili.com/')
        self.assertEqual(seen['seconds'], 0)
        self.assertEqual(len(seen['data']), 256)
        self.assertFalse(seen['path'].exists())


