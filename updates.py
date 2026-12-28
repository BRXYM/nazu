"""Lightweight GitHub release checks.

Sumi ships both a per-user NSIS installer and a portable archive, so nothing
here downloads or executes an update automatically. It only reports whether a
newer release exists and where the user can read the notes and download it.
"""
import re
import time
from urllib.parse import urlsplit

import httpx

from sources import installation_mode
from version import APP_VERSION


REPOSITORY = 'BRXYM/sumi'
RELEASES_URL = f'https://github.com/{REPOSITORY}/releases'
LATEST_API_URL = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
CHECK_INTERVAL = 24 * 60 * 60
_VERSION = re.compile(r'^[vV]?(\d+)\.(\d+)\.(\d+)$')


def parse_version(value):
    match = _VERSION.fullmatch(str(value or '').strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def is_newer(latest, current):
    newer, older = parse_version(latest), parse_version(current)
    return bool(newer and older and newer > older)


def release_url(value):
    text = str(value or '').strip()
    try:
        parsed = urlsplit(text)
        port = parsed.port
    except ValueError:
        return RELEASES_URL
    prefix = f'/{REPOSITORY}/releases'
    if (parsed.scheme == 'https' and parsed.hostname == 'github.com'
            and not parsed.username and not parsed.password
            and port in (None, 443)
            and (parsed.path == prefix or parsed.path.startswith(prefix + '/'))):
        return text
    return RELEASES_URL


def summarize_release(payload, current_version=APP_VERSION, mode=None, checked_at=None):
    if not isinstance(payload, dict):
        raise ValueError('发布信息格式无效')
    tag = str(payload.get('tag_name') or '').strip()
    if parse_version(tag) is None:
        raise ValueError('发布版本号无效')
    latest = tag.lstrip('vV')
    notes = payload.get('body')
    notes = notes[:4000] if isinstance(notes, str) else ''
    return {
        'status': 'available' if is_newer(latest, current_version) else 'latest',
        'currentVersion': current_version,
        'latestVersion': latest,
        'url': release_url(payload.get('html_url')),
        'notes': notes,
        'publishedAt': str(payload.get('published_at') or ''),
        'mode': mode or installation_mode(),
        'checkedAt': int(time.time() if checked_at is None else checked_at),
        'error': None,
    }


def error_result(message, current_version=APP_VERSION, mode=None, checked_at=None):
    return {
        'status': 'error',
        'currentVersion': current_version,
        'latestVersion': None,
        'url': RELEASES_URL,
        'notes': '',
        'publishedAt': '',
        'mode': mode or installation_mode(),
        'checkedAt': int(time.time() if checked_at is None else checked_at),
        'error': str(message or '检查更新失败，请稍后重试'),
    }


async def fetch_latest_release(client):
    response = await client.get(LATEST_API_URL, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': f'Sumi/{APP_VERSION}',
    }, timeout=10)
    if response.status_code == 404:
        raise RuntimeError('尚未发布可用版本')
    if response.status_code == 403:
        raise RuntimeError('暂时无法检查更新，请稍后再试')
    if response.status_code >= 400:
        raise RuntimeError(f'检查更新失败（{response.status_code}）')
    return response.json()
