import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audio_cache import AudioCache
from external import Registry, SearchService
from providers import LocalMusic
from settings import CURRENT_VERSION, SettingsStore


class SettingsTests(unittest.TestCase):
    def test_missing_settings_uses_migrated_legacy_files_without_writing(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            music = root / 'music'
            cache = root / 'cache'
            (root / 'auto-follow.txt').write_text('0', encoding='utf8')
            (root / 'auto-replace-vip.txt').write_text('0', encoding='utf8')
            (root / 'search-rule.txt').write_text('match', encoding='utf8')
            (root / 'preferred-uploaders.txt').write_text('123\t测试UP\n旧名称\n', encoding='utf8')
            (root / 'appearance.json').write_text(json.dumps({
                'background': 'plain', 'mode': 'off', 'strength': 35, 'blur': 12,
            }), encoding='utf8')
            (root / 'music-folder.txt').write_text(str(music), encoding='utf8')
            (root / 'audio-folder.txt').write_text(str(cache), encoding='utf8')
            (root / 'video-library.txt').write_text('service-library', encoding='utf8')
            (root / 'preferred-search.txt').write_text('service-search', encoding='utf8')
            (root / 'search-services.json').write_text(json.dumps([
                {'name': '测试服务', 'base': 'https://example.com'},
            ]), encoding='utf8')

            store = SettingsStore(root / 'settings.json')
            self.assertFalse((root / 'settings.json').exists())
            self.assertEqual(store.get('version'), CURRENT_VERSION)
            self.assertFalse(store.get('autoFollow'))
            self.assertFalse(store.get('autoReplace'))
            self.assertEqual(store.get('searchRule'), 'match')
            self.assertEqual(store.get('preferredUploaders'), [
                {'mid': '123', 'name': '测试UP'}, {'mid': '', 'name': '旧名称'},
            ])
            self.assertEqual(store.get('appearance'), {
                'background': 'plain', 'mode': 'off', 'strength': 35, 'blur': 12,
            })
            self.assertEqual(store.get('musicFolder'), str(music))
            self.assertEqual(store.get('audioFolder'), str(cache))
            self.assertEqual(store.get('videoLibrary'), 'service-library')
            self.assertEqual(store.get('preferredSource'), 'service-search')
            self.assertEqual(store.get('searchServices'), [
                {'name': '测试服务', 'base': 'https://example.com'},
            ])
            self.assertEqual(store.get('lastUpdateCheck'), 0)

    def test_missing_and_invalid_legacy_files_fall_back_safely(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'search-rule.txt').write_text('unknown', encoding='utf8')
            (root / 'preferred-uploaders.txt').write_text('not-a-valid-mid\tName', encoding='utf8')
            (root / 'appearance.json').write_text('{broken', encoding='utf8')
            (root / 'music-folder.txt').write_text('relative\\music', encoding='utf8')
            (root / 'audio-folder.txt').write_text('relative\\cache', encoding='utf8')
            (root / 'search-services.json').write_text('{"wrong": "shape"}', encoding='utf8')
            store = SettingsStore(root / 'settings.json')
            self.assertTrue(store.get('autoFollow'))
            self.assertTrue(store.get('autoReplace'))
            self.assertEqual(store.get('searchRule'), 'balanced')
            self.assertEqual(store.get('preferredUploaders'), [])
            self.assertIsNone(store.get('appearance'))
            self.assertEqual(store.get('musicFolder'), '')
            self.assertEqual(store.get('audioFolder'), '')
            self.assertEqual(store.get('searchServices'), [])
            self.assertFalse((root / 'settings.json').exists())

    def test_version_migration_accepts_legacy_aliases_and_preserves_file_on_load(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'settings.json'
            original = {
                'auto_follow': False,
                'auto_replace': False,
                'search_rule': 'duration',
                'preferred_uploaders': [{'uid': '456', 'name': '旧配置'}],
                'music_folder': f'  {root / "music"}  ',
                'audio_folder': str(root / 'audio'),
                'video_library': 'service-x',
                'preferred_source': '',
                'search_services': [{'name': 'S', 'base': 'https://example.com'}],
                'last_update_check': 123.5,
                'appearance': {'background': 'audio', 'mode': 'line', 'strength': 50, 'blur': 20},
                'futureField': 'untouched',
            }
            path.write_text(json.dumps(original), encoding='utf8')
            store = SettingsStore(path)
            self.assertEqual(store.get('version'), 1)
            self.assertFalse(store.get('autoFollow'))
            self.assertFalse(store.get('autoReplace'))
            self.assertEqual(store.get('searchRule'), 'duration')
            self.assertEqual(store.get('preferredUploaders'), [{'mid': '456', 'name': '旧配置'}])
            self.assertEqual(store.get('musicFolder'), str(root / 'music'))
            self.assertEqual(store.get('audioFolder'), str(root / 'audio'))
            self.assertEqual(store.get('videoLibrary'), 'service-x')
            self.assertEqual(store.get('preferredSource'), '')
            self.assertEqual(store.get('searchServices'), [{'name': 'S', 'base': 'https://example.com'}])
            self.assertEqual(store.get('lastUpdateCheck'), 123.5)
            self.assertEqual(store.get('appearance')['background'], 'audio')
            self.assertEqual(json.loads(path.read_text(encoding='utf8')), original)

    def test_versioned_file_validates_fields_individually(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'settings.json'
            path.write_text(json.dumps({
                'version': 1,
                'autoFollow': 'yes',
                'autoReplace': False,
                'searchRule': 'unsupported',
                'preferredUploaders': [{'mid': 'bad', 'name': 'x'}],
                'appearance': {'background': 'bad'},
                'musicFolder': 12,
                'audioFolder': '  /tmp/a  ',
                'lastUpdateCheck': -5,
                'searchServices': 'nope',
                'preferredSource': 123,
            }), encoding='utf8')
            store = SettingsStore(path)
            self.assertTrue(store.get('autoFollow'))
            self.assertFalse(store.get('autoReplace'))
            self.assertEqual(store.get('searchRule'), 'balanced')
            self.assertEqual(store.get('preferredUploaders'), [])
            self.assertIsNone(store.get('appearance'))
            self.assertEqual(store.get('musicFolder'), '')
            self.assertEqual(store.get('audioFolder'), '/tmp/a')
            self.assertEqual(store.get('lastUpdateCheck'), 0)
            self.assertEqual(store.get('searchServices'), [])
            self.assertIsNone(store.get('preferredSource'))

    def test_update_writes_versioned_json_and_rejects_invalid_changes_atomically(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'settings.json'
            store = SettingsStore(path)
            self.assertFalse(path.exists())
            self.assertEqual(store.update(autoFollow=False, searchRule='popular'),
                             {'autoFollow': False, 'searchRule': 'popular'})
            saved = json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(saved['version'], CURRENT_VERSION)
            self.assertFalse(saved['autoFollow'])
            self.assertEqual(saved['searchRule'], 'popular')
            self.assertEqual(SettingsStore(path).get('searchRule'), 'popular')

            with self.assertRaises(ValueError):
                store.update(searchRule='duration', autoFollow='not-a-bool')
            self.assertFalse(store.get('autoFollow'))
            self.assertEqual(store.get('searchRule'), 'popular')
            self.assertEqual(json.loads(path.read_text(encoding='utf8'))['searchRule'], 'popular')

            for bad in (1, 'true', None):
                with self.assertRaises(ValueError):
                    store.update(autoFollow=bad)
            with self.assertRaises(ValueError):
                store.update(searchRule='invalid')
            with self.assertRaises(ValueError):
                store.update(appearance={
                    'background': 'auto', 'mode': 'bars', 'strength': True, 'blur': 10,
                })
            with self.assertRaises(ValueError):
                store.update(lastUpdateCheck=-1)
            with self.assertRaises(KeyError):
                store.update(unknownField=1)
            with self.assertRaises(KeyError):
                store.update(version=2)
            self.assertIsNone(store.get('unknownField'))

    def test_update_restores_memory_when_save_fails(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'settings.json'
            store = SettingsStore(path)
            store.update(autoFollow=False, searchRule='match')
            with patch.object(store, 'save', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    store.update(autoFollow=True, searchRule='duration')
            self.assertFalse(store.get('autoFollow'))
            self.assertEqual(store.get('searchRule'), 'match')
            reopened = SettingsStore(path)
            self.assertFalse(reopened.get('autoFollow'))
            self.assertEqual(reopened.get('searchRule'), 'match')


class SettingsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_registry_reads_and_dual_writes_settings_and_legacy_files(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = SettingsStore(root / 'settings.json')
            legacy_services = root / 'search-services.json'
            legacy_preference = root / 'preferred-search.txt'
            registry = Registry(legacy_services, settings=store)
            service = SearchService('本地服务', 'https://example.com/music')
            registry.update(service)
            expected = [{'name': '本地服务', 'base': 'https://example.com/music'}]
            self.assertEqual(store.get('searchServices'), expected)
            self.assertEqual(json.loads(legacy_services.read_text(encoding='utf8')), expected)
            self.assertIn(service.key, registry.items)

            registry.select(service.key)
            self.assertEqual(legacy_preference.read_text(encoding='utf8'), service.key)
            self.assertEqual(store.get('preferredSource'), service.key)

            reopened_store = SettingsStore(root / 'settings.json')
            reopened = Registry(legacy_services, settings=reopened_store)
            self.assertIn(service.key, reopened.items)
            self.assertEqual(reopened.preferred_key(), service.key)
            reopened.update(remove=service.key)
            self.assertEqual(reopened_store.get('searchServices'), [])
            self.assertEqual(json.loads(legacy_services.read_text(encoding='utf8')), [])

    async def test_local_music_updates_settings_and_legacy_setting(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'music'
            folder.mkdir()
            store = SettingsStore(root / 'settings.json')
            legacy = root / 'music-folder.txt'
            local = LocalMusic(setting=legacy, settings=store)
            self.assertEqual(await local.refresh(folder), 0)
            self.assertEqual(legacy.read_text(encoding='utf8'), str(folder.resolve()))
            self.assertEqual(store.get('musicFolder'), str(folder.resolve()))

    async def test_audio_cache_change_dual_writes_and_resets_default(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings_path = root / 'settings.json'
            legacy = root / 'audio-folder.txt'
            default = (root / 'default-cache').resolve()
            custom = (root / 'custom-cache').resolve()
            store = SettingsStore(settings_path)
            with patch('audio_cache.SETTING', legacy), patch('audio_cache.DEFAULT_FOLDER', default):
                cache = AudioCache(None, lambda _: None, settings=store)
                cache.change(custom)
                self.assertEqual(cache.folder, custom.resolve())
                self.assertEqual(legacy.read_text(encoding='utf8'), str(custom.resolve()))
                self.assertEqual(store.get('audioFolder'), str(custom.resolve()))
                self.assertEqual(json.loads(settings_path.read_text(encoding='utf8'))['audioFolder'],
                                 str(custom.resolve()))

                cache.change(default)
                self.assertFalse(legacy.exists())
                self.assertEqual(store.get('audioFolder'), '')
                self.assertEqual(json.loads(settings_path.read_text(encoding='utf8'))['audioFolder'], '')
                self.assertEqual(cache.folder, default.resolve())
