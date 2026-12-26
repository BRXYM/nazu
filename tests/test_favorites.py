import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch


from desktop_service import DesktopService
from favorites import collection_id
from library import Library


class FavoritesTests(unittest.IsolatedAsyncioTestCase):
    def test_collection_links(self):
        self.assertEqual(collection_id('netease', 'https://music.163.com/#/playlist?id=3778678'), '3778678')
        with self.assertRaises(ValueError):
            collection_id('netease', 'https://example.com/playlist?id=123')

    async def test_add_from_playlist_and_reopen(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'playlists.json'
            service = DesktopService(Library(path))
            playlist = service.library.playlists[0]
            service.player.client = None
            data = {'playlist': {'name': '测试', 'tracks': [
                {'id': 1, 'name': '歌曲', 'ar': [{'name': '歌手'}], 'dt': 250000}]}}
            with patch('favorites.netease', AsyncMock(return_value=data)):
                await service.dispatch({'action': 'collection', 'value': {'source': 'netease', 'id': '123'}})
            cloud = service.state['collection']['key']
            command = {'action': 'combine', 'list': playlist.id, 'value': [[cloud, 0]]}
            await service.dispatch(command)
            await service.dispatch(command)
            songs = Library(path).get(playlist.id).songs
            self.assertEqual([song.source for song in songs], ['netease'])
