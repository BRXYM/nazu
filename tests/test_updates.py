import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import zipfile

import httpx

from desktop_service import DesktopService
import updates
from version import APP_VERSION


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeSettings:
    def __init__(self, values):
        self.values = dict(values)
        self.updates = []

    def get(self, key, default=None):
        return self.values.get(key, default)

    def update(self, **changes):
        self.updates.append(changes)
        self.values.update(changes)


class UpdateHelpersTests(unittest.TestCase):
    def test_parse_version_and_is_newer(self):
        self.assertEqual(updates.parse_version('0.5.3'), (0, 5, 3))
        self.assertEqual(updates.parse_version(' V1.20.0 '), (1, 20, 0))
        for bad in ('1.2', '1.2.3.4', 'v1.2.x', '', None, '1.2.3-beta'):
            self.assertIsNone(updates.parse_version(bad), bad)
        self.assertTrue(updates.is_newer('0.6.0', '0.5.3'))
        self.assertTrue(updates.is_newer('v1.0.0', '0.99.99'))
        self.assertFalse(updates.is_newer('0.5.3', '0.5.3'))
        self.assertFalse(updates.is_newer('0.5.2', '0.5.3'))
        self.assertFalse(updates.is_newer('invalid', '0.5.3'))

    def test_release_url_only_trusts_sumi_release_pages(self):
        valid = 'https://github.com/BRXYM/sumi/releases/tag/v0.6.0'
        self.assertEqual(updates.release_url(valid), valid)
        self.assertEqual(updates.release_url('https://github.com/BRXYM/sumi/releases/releases'),
                         'https://github.com/BRXYM/sumi/releases/releases')
        for bad in (
            'https://github.com/BRXYM/sumi/releases-evil',
            'https://github.com/BRXYM/other/releases',
            'http://github.com/BRXYM/sumi/releases/tag/v1',
            'https://evil.example/BRXYM/sumi/releases',
            'https://github.com.evil/BRXYM/sumi/releases',
            'https://user@github.com/BRXYM/sumi/releases',
            'https://github.com:444/BRXYM/sumi/releases',
            'https://github.com:bad/BRXYM/sumi/releases',
            'https://github.com:99999/BRXYM/sumi/releases',
            'https://[broken/BRXYM/sumi/releases',
        ):
            self.assertEqual(updates.release_url(bad), updates.RELEASES_URL, bad)

    def test_summarize_release_reports_available_and_latest(self):
        payload = {
            'tag_name': 'v0.6.0',
            'html_url': 'https://github.com/BRXYM/sumi/releases/tag/v0.6.0',
            'body': 'x' * 5000,
            'published_at': '2026-01-02T03:04:05Z',
        }
        result = updates.summarize_release(payload, '0.5.3', 'installed', checked_at=1700000000)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['currentVersion'], '0.5.3')
        self.assertEqual(result['latestVersion'], '0.6.0')
        self.assertEqual(result['url'], payload['html_url'])
        self.assertEqual(len(result['notes']), 4000)
        self.assertEqual(result['mode'], 'installed')
        self.assertEqual(result['checkedAt'], 1700000000)
        self.assertIsNone(result['error'])

        latest = updates.summarize_release({**payload, 'tag_name': 'v0.5.3'}, '0.5.3', 'portable', 1)
        self.assertEqual(latest['status'], 'latest')
        self.assertEqual(latest['latestVersion'], '0.5.3')
        self.assertEqual(latest['mode'], 'portable')

    def test_summarize_release_rejects_bad_payloads_and_falls_back_url(self):
        for payload in (None, [], {}, {'tag_name': 'nightly'}, {'tag_name': ''}):
            with self.assertRaises(ValueError):
                updates.summarize_release(payload, '0.5.3', 'installed', 1)
        result = updates.summarize_release({
            'tag_name': '1.0.0', 'html_url': 'https://evil.example/release', 'body': None,
        }, '0.5.3', 'installed', 1)
        self.assertEqual(result['url'], updates.RELEASES_URL)
        self.assertEqual(result['notes'], '')

    def test_error_result_contains_safe_fallback(self):
        result = updates.error_result('', '0.5.3', 'portable', 42)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['latestVersion'], None)
        self.assertEqual(result['url'], updates.RELEASES_URL)
        self.assertEqual(result['mode'], 'portable')
        self.assertEqual(result['checkedAt'], 42)
        self.assertEqual(result['error'], '检查更新失败，请稍后重试')


class UpdateFetchTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_latest_release_handles_success_and_http_errors(self):
        payload = {'tag_name': 'v0.6.0'}
        client = FakeClient(FakeResponse(200, payload))
        self.assertEqual(await updates.fetch_latest_release(client), payload)
        url, kwargs = client.calls[0]
        self.assertEqual(url, updates.LATEST_API_URL)
        self.assertEqual(kwargs['headers']['Accept'], 'application/vnd.github+json')
        self.assertIn(APP_VERSION, kwargs['headers']['User-Agent'])
        self.assertEqual(kwargs['timeout'], 10)

        for status, message in ((404, '尚未发布可用版本'), (403, '暂时无法检查更新'), (500, '检查更新失败（500）')):
            with self.assertRaises(RuntimeError) as caught:
                await updates.fetch_latest_release(FakeClient(FakeResponse(status, {})))
            self.assertIn(message, str(caught.exception))

    async def test_check_update_emits_result_and_uses_configured_release_check(self):
        service = object.__new__(DesktopService)
        service.player = SimpleNamespace(client=object())
        service.settings = FakeSettings({'lastUpdateCheck': 0})
        events = []
        service.event = lambda name, value: events.append((name, value))
        payload = {
            'tag_name': 'v9.9.9',
            'html_url': 'https://github.com/BRXYM/sumi/releases/tag/v9.9.9',
            'body': '更新说明',
        }
        with patch('desktop_service.updates.fetch_latest_release', AsyncMock(return_value=payload)), \
                patch('desktop_service.installation_mode', return_value='portable'), \
                patch('desktop_service.APP_VERSION', '0.5.3'):
            result = await service.check_update(manual=False)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['latestVersion'], '9.9.9')
        self.assertEqual(result['mode'], 'portable')
        names = [name for name, _ in events]
        self.assertEqual(names[:2], ['update', 'notice'])
        self.assertEqual(service.settings.values['lastUpdateCheck'], result['checkedAt'])
        self.assertEqual(service.settings.updates,
                         [{'lastUpdateCheck': result['checkedAt']}])

        service.settings = FakeSettings({'lastUpdateCheck': 0})
        events.clear()
        with patch('desktop_service.updates.fetch_latest_release',
                   AsyncMock(side_effect=httpx.ConnectError('offline'))), \
                patch('desktop_service.installation_mode', return_value='installed'):
            failed = await service.check_update(manual=True)
        self.assertEqual(failed['status'], 'error')
        self.assertEqual(failed['error'], '无法连接更新服务器，请检查网络后重试')
        self.assertEqual([name for name, _ in events], ['update', 'notice'])

    async def test_auto_check_update_honors_interval_and_quit(self):
        service = object.__new__(DesktopService)
        service.player = SimpleNamespace(quit=asyncio.Event())
        service.settings = FakeSettings({'lastUpdateCheck': 1000})
        service.check_update = AsyncMock()
        with patch('desktop_service.asyncio.sleep', AsyncMock()), \
                patch('desktop_service.time.time', return_value=1000 + updates.CHECK_INTERVAL - 1):
            await service.auto_check_update()
        service.check_update.assert_not_awaited()
        with patch('desktop_service.asyncio.sleep', AsyncMock()), \
                patch('desktop_service.time.time', return_value=1000 + updates.CHECK_INTERVAL):
            await service.auto_check_update()
        service.check_update.assert_awaited_once_with(manual=False)
        service.player.quit.set()
        with patch('desktop_service.asyncio.sleep', AsyncMock()):
            await service.auto_check_update()
        self.assertEqual(service.check_update.await_count, 1)


class DiagnosticsTests(unittest.TestCase):
    def test_diagnostics_archive_is_bounded_and_omits_settings_values(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            logs = root / 'logs'
            logs.mkdir()
            (logs / 'desktop.log').write_text('desktop log line', encoding='utf8')
            marker_tail = b'TAILMARK'
            payload = b'HEADMARK' + b'a' * 1_600_000 + marker_tail
            (logs / 'playlist.log').write_bytes(payload)
            (logs / 'other.log').write_text('must not be included', encoding='utf8')
            engine = SimpleNamespace(child=SimpleNamespace(poll=lambda: None), socket=object())
            service = object.__new__(DesktopService)
            service.player = SimpleNamespace(engine=engine)
            service.settings = FakeSettings({
                'version': 1,
                'autoFollow': True,
                'autoReplace': False,
                'searchRule': 'balanced',
                'preferredUploaders': [{'mid': '1', 'name': 'SecretUploader'}],
                'searchServices': [{'name': 'SecretService', 'base': 'https://secret.example'}],
                'musicFolder': r'C:\Secret\Music',
                'audioFolder': r'D:\Secret\Cache',
                'preferredSource': 'secret-source-key',
                'appearance': {'background': 'plain', 'mode': 'off', 'strength': 1, 'blur': 0},
            })
            with patch('desktop_service.DATA_DIR', data), \
                    patch('desktop_service.LOG_DIR', logs), \
                    patch('desktop_service.installation_mode', return_value='portable'):
                target = service.build_diagnostics()
            target = Path(target)
            self.assertTrue(target.is_file())
            self.assertEqual(target.parent, data / 'diagnostics')
            with zipfile.ZipFile(target) as archive:
                names = set(archive.namelist())
                self.assertEqual(names, {
                    'info.json', 'settings-summary.json',
                    'logs/desktop.log', 'logs/playlist.log.tail',
                })
                info = json.loads(archive.read('info.json'))
                summary = json.loads(archive.read('settings-summary.json'))
                tail = archive.read('logs/playlist.log.tail')
                self.assertEqual(archive.read('logs/desktop.log'), b'desktop log line')
            self.assertEqual(info['app'], 'Sumi')
            self.assertEqual(info['installMode'], 'portable')
            self.assertEqual(info['dataDir'], str(data))
            self.assertTrue(info['engineRunning'])
            self.assertTrue(info['engineConnected'])
            self.assertEqual(summary['version'], 1)
            self.assertTrue(summary['autoFollow'])
            self.assertFalse(summary['autoReplace'])
            self.assertEqual(summary['preferredUploaderCount'], 1)
            self.assertEqual(summary['customSearchServiceCount'], 1)
            self.assertTrue(summary['hasCustomMusicFolder'])
            self.assertTrue(summary['hasCustomAudioFolder'])
            self.assertTrue(summary['preferredSourceSet'])
            self.assertTrue(summary['hasAppearance'])
            combined = json.dumps([info, summary])
            for secret in ('SecretUploader', 'SecretService', 'secret.example', 'Secret\\Music',
                           'Secret\\Cache', 'secret-source-key'):
                self.assertNotIn(secret, combined)
            self.assertEqual(len(tail), 1_500_000)
            self.assertTrue(tail.endswith(marker_tail))
            self.assertNotIn(b'HEADMARK', tail)

    def test_diagnostics_handles_missing_engine_gracefully(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data'
            logs = root / 'logs'
            logs.mkdir()
            service = object.__new__(DesktopService)
            service.player = SimpleNamespace(engine=None)
            service.settings = FakeSettings({})
            with patch('desktop_service.DATA_DIR', data), \
                    patch('desktop_service.LOG_DIR', logs), \
                    patch('desktop_service.installation_mode', return_value='installed'):
                target = service.build_diagnostics()
            with zipfile.ZipFile(target) as archive:
                info = json.loads(archive.read('info.json'))
                summary = json.loads(archive.read('settings-summary.json'))
            self.assertFalse(info['engineRunning'])
            self.assertFalse(info['engineConnected'])
            self.assertEqual(summary['preferredUploaderCount'], 0)
