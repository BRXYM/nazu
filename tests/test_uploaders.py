import pathlib
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

from controller import Controller
from desktop_service import DesktopService, normalize_uploaders, order_search_results
from library import Song
from uploaders import format_uploaders


class UploaderTests(unittest.IsolatedAsyncioTestCase):
    def test_legacy_and_uid_text_entries_are_normalized_and_formatted(self):
        self.assertEqual(normalize_uploaders('UP甲, up乙\nUP甲，UP丙'), [
            {'mid': '', 'name': 'UP甲'},
            {'mid': '', 'name': 'up乙'},
            {'mid': '', 'name': 'UP丙'},
        ])
        entries = normalize_uploaders(' 123 \t UP甲 \nUP乙')
        self.assertEqual(entries, [
            {'mid': '123', 'name': 'UP甲'},
            {'mid': '', 'name': 'UP乙'},
        ])
        self.assertEqual(format_uploaders(entries), '123\tUP甲\nUP乙')
        self.assertEqual(normalize_uploaders('123\t'), [{'mid': '123', 'name': ''}])
        self.assertEqual(format_uploaders([{'mid': '123', 'name': ''}]), '123\t')
        self.assertEqual(normalize_uploaders(''), [])
        with self.assertRaises(ValueError):
            normalize_uploaders([{'mid': 'not-a-uid', 'name': 'UP甲'}])
        with self.assertRaises(ValueError):
            normalize_uploaders([{'mid': '1', 'name': '名' * 61}])

    def test_uid_entries_upgrade_legacy_names_and_allow_duplicate_display_names(self):
        self.assertEqual(
            normalize_uploaders(['旧UP', {'mid': '111', 'name': '旧UP'}]),
            [{'mid': '111', 'name': '旧UP'}],
        )
        self.assertEqual(
            normalize_uploaders([{'mid': '111', 'name': '同名UP'}, {'mid': '222', 'name': '同名UP'}]),
            [{'mid': '111', 'name': '同名UP'}, {'mid': '222', 'name': '同名UP'}],
        )
        self.assertEqual(
            normalize_uploaders([{'mid': '111', 'name': '旧名'}, {'mid': '111', 'name': '新名'}]),
            [{'mid': '111', 'name': '新名'}],
        )
        with self.assertRaises(ValueError):
            normalize_uploaders([{'mid': str(index), 'name': f'UP{index}'} for index in range(101)])

    def test_mid_matching_survives_rename_and_rejects_another_uid_with_same_name(self):
        controller = Controller(lambda *_: None)
        controller.preferred_uploaders = [{'mid': '111', 'name': '旧名字'}]
        renamed = Song('BV1xx411c7mD', '测试曲', '新名字', 180, author_mid='111')
        impostor = Song('BV1xx411c7mE', '测试曲', '旧名字', 180, author_mid='222')
        self.assertTrue(controller.is_preferred_uploader(renamed))
        self.assertFalse(controller.is_preferred_uploader(impostor))

        controller.preferred_uploaders = [{'mid': '111', 'name': '改名后'}]
        no_mid = Song('BV1xx411c7mF', '测试曲', '改名后', 180)
        self.assertTrue(controller.is_preferred_uploader(no_mid))

        controller.preferred_uploaders = [{'mid': '', 'name': '旧版UP'}]
        legacy = Song('BV1xx411c7mG', '测试曲', '旧版UP', 180, author_mid='333')
        self.assertTrue(controller.is_preferred_uploader(legacy))

    def test_search_order_uses_uid_instead_of_mutable_display_name(self):
        preferred = Song('BV1xx411c7mD', '测试曲', '新名字', 180, play=10, author_mid='111')
        impostor = Song('BV1xx411c7mE', '测试曲', '新名字', 180, play=5000000, author_mid='222')
        other = Song('BV1xx411c7mF', '另一首', '其他UP', 180, play=100)
        entries = [{'mid': '111', 'name': '旧名字'}]
        self.assertEqual(order_search_results([impostor, other, preferred], entries),
                         [preferred, impostor, other])
        self.assertEqual(order_search_results([impostor, other, preferred], entries, 'popular'),
                         [preferred, impostor, other])

    def test_uploader_search_dispatch_validates_query_and_publishes_results(self):
        service = object.__new__(DesktopService)
        service.library = Mock()
        service.player = Mock()
        provider = Mock()
        row = {'mid': '1475762', 'name': '音乐', 'info': '600粉丝 · 0个视频'}
        provider.search_uploaders = AsyncMock(return_value=[row])
        service.player.sources.get.return_value = provider
        service.event = Mock()

        async def run():
            await service.dispatch({'action': 'searchUploaders', 'value': ' 音乐 '})
            with self.assertRaises(ValueError):
                await service.dispatch({'action': 'searchUploaders', 'value': '  '})

        import asyncio
        asyncio.run(run())
        provider.search_uploaders.assert_awaited_once_with('音乐')
        service.event.assert_called_once_with('uploaderSearch', {'query': '音乐', 'results': [row]})

    async def test_uid_preferred_uploaders_persist_and_reload(self):
        service = object.__new__(DesktopService)
        service.library = Mock()
        service.player = Mock()
        service.player.preferred_uploaders = []
        service.player.follow = Mock()
        service.player.follow.owned = False
        service.player.follow.action = AsyncMock()
        service.event = Mock()
        entries = [{'mid': '1475762', 'name': '音乐'}, {'mid': '', 'name': '手动UP'}]
        with tempfile.TemporaryDirectory() as folder:
            service.uploader_setting = pathlib.Path(folder) / 'preferred-uploaders.txt'
            await service.dispatch({'action': 'preferredUploaders', 'value': entries})
            saved = service.uploader_setting.read_text(encoding='utf8')
            self.assertEqual(saved, '1475762\t音乐\n手动UP')
            self.assertEqual(normalize_uploaders(saved), entries)
        self.assertEqual(service.player.preferred_uploaders, entries)
        self.assertEqual(service.player.follow.preferred_uploaders, entries)
        service.event.assert_called_once_with('preferredUploaders', entries)


if __name__ == '__main__':
    unittest.main()
