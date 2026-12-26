from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock

from aiohttp import web
import httpx

from external import Registry, SearchService, direct_song
from local_api import LocalAudioAPI


class ExternalTests(unittest.IsolatedAsyncioTestCase):
    async def test_independent_search_and_resolution(self):
        app = web.Application()

        async def search(request):
            return web.json_response({'tracks': [
                {'title': request.query['q'], 'id': '123'},
                {'title': '第二首', 'url': 'https://media.example/song.mp3'}]})

        async def resolve(request):
            return web.json_response({'url': 'https://media.example/' + request.query['id'] + '.mp4'})

        app.router.add_get('/search', search)
        app.router.add_get('/resolve', resolve)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, '127.0.0.1', 0).start()
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'services.json'
            service = SearchService('测试', f'http://127.0.0.1:{runner.addresses[0][1]}')
            registry = Registry(path)
            registry.update(service)
            registry.select(service.key)
            loaded = Registry(path).preferred
            tracks, _ = await loaded.search('测试 搜索')
            self.assertEqual(tracks[0].title, '测试 搜索')
            self.assertEqual((await loaded.resolve(tracks[0]))['audioUrl'], 'https://media.example/123.mp4')
            self.assertEqual((await loaded.resolve(tracks[1]))['audioUrl'], 'https://media.example/song.mp3')
            registry.update(remove=service.key)
            self.assertIsNone(Registry(path).preferred)

    async def test_play_requires_authorization_and_media_url(self):
        callback = AsyncMock()
        service = LocalAudioAPI(None, None, None, 'test-key', 0, play=callback)
        await service.start()
        self.addAsyncCleanup(service.close)
        async with httpx.AsyncClient(base_url=service.url, trust_env=False) as caller:
            payload = {'url': 'https://media.example/song.mp3'}
            response = await caller.post('/v1/play', json=payload)
            self.assertEqual(response.status_code, 401)
            callback.assert_not_awaited()
            response = await caller.post('/v1/play', json=payload, headers={'Authorization': 'Bearer test-key'})
            self.assertEqual(response.status_code, 200)
            callback.assert_awaited_once_with(payload)
        with self.assertRaises(ValueError):
            direct_song('file:///C:/private.txt')
