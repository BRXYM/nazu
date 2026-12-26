import time
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

import httpx

from library import Song
from local_api import LocalAudioAPI


TRACK = Song('BV1BZbSzZEGT', '晴天', 'UP 主', 270)
TOKEN = 'a' * 43


class LocalAudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'audio.m4a'
        self.file.write_bytes(b'00audi000000')
        self.client = httpx.AsyncClient()
        self.lookup = AsyncMock(return_value=([TRACK], 0))
        self.resolve = AsyncMock(return_value={'path': self.file})
        self.service = LocalAudioAPI(self.client, self.lookup, self.resolve, TOKEN, port=0)
        await self.service.start()
        self.caller = httpx.AsyncClient(base_url=self.service.url, trust_env=False)
        self.auth = {'Authorization': 'Bearer ' + TOKEN}

    async def asyncTearDown(self):
        await self.caller.aclose()
        await self.service.close()
        await self.client.aclose()

    async def test_requires_token_and_local_host(self):
        path = '/v1/search'
        self.assertEqual((await self.caller.get(path)).status_code, 401)
        self.assertEqual((await self.caller.get(path, headers={**self.auth, 'Host': 'outside.example'})).status_code, 403)
        self.lookup.assert_not_awaited()
        result = await self.caller.get(path, params={'q': TRACK.title}, headers=self.auth)
        self.assertEqual(result.json()['tracks'][0]['title'], TRACK.title)

    async def test_ticket_plays_ranged_audio_without_exposing_provider_url(self):
        result = await self.caller.post('/v1/resolve', json={'url': 'https://example.org/video.mp4'}, headers=self.auth)
        self.assertEqual(result.status_code, 200, result.text)
        ticket = result.json()
        self.assertGreater(ticket['expires_at'], time.time())
        self.assertTrue(ticket['url'].startswith(self.service.url))
        chunk = await self.caller.get(ticket['url'], headers={'Range': 'bytes=2-5'})
        self.assertEqual(chunk.status_code, 206, chunk.text)
        self.assertEqual(chunk.content, b'audi')
        self.assertEqual(chunk.headers['Content-Range'], 'bytes 2-5/12')

    async def test_unknown_ticket_and_local_file_are_rejected(self):
        for body in ({'id':'invalid'}, {'url':'file:///private.txt'}):
            response = await self.caller.post('/v1/resolve', json=body, headers=self.auth)
            self.assertEqual(response.status_code, 400)
        self.resolve.assert_not_awaited()
