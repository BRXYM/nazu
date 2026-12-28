"""Versioned application settings with migration from Sumi's legacy files.

``settings.json`` is the source of truth once it has been written. Old
``*.txt``/``appearance.json`` files are still read when no settings file exists
so existing installations keep their choices, and callers may keep writing
them for downgrade compatibility.
"""
from copy import deepcopy
import json
from pathlib import Path

from storage import atomic_write
from uploaders import normalize_uploaders


CURRENT_VERSION = 1
RANK_RULES = ('balanced', 'popular', 'match', 'duration')
APPEARANCE_BACKGROUNDS = ('auto', 'video', 'audio', 'plain')
APPEARANCE_MODES = ('bars', 'line', 'off')

DEFAULTS = {
    'version': CURRENT_VERSION,
    'quitOnClose': False,
    'autoFollow': True,
    'autoReplace': True,
    'searchRule': 'balanced',
    'preferredUploaders': [],
    'appearance': None,
    'musicFolder': '',
    'audioFolder': '',
    'videoLibrary': '',
    'preferredSource': None,
    'searchServices': [],
    'lastUpdateCheck': 0,
}

_LEGACY_ALIASES = {
    'auto_follow': 'autoFollow',
    'auto_replace': 'autoReplace',
    'search_rule': 'searchRule',
    'preferred_uploaders': 'preferredUploaders',
    'music_folder': 'musicFolder',
    'audio_folder': 'audioFolder',
    'video_library': 'videoLibrary',
    'preferred_source': 'preferredSource',
    'search_services': 'searchServices',
    'last_update_check': 'lastUpdateCheck',
}


def normalize_appearance(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('无效的播放设置')
    background = value.get('background')
    mode = value.get('mode')
    strength = value.get('strength')
    blur = value.get('blur')
    if (background not in APPEARANCE_BACKGROUNDS or mode not in APPEARANCE_MODES
            or isinstance(strength, bool) or not isinstance(strength, (int, float))
            or not 1 <= strength <= 100
            or isinstance(blur, bool) or not isinstance(blur, (int, float))
            or not 0 <= blur <= 60):
        raise ValueError('无效的播放设置')
    return {
        'background': background,
        'mode': mode,
        'strength': int(strength) if float(strength).is_integer() else strength,
        'blur': int(blur) if float(blur).is_integer() else blur,
    }


def _normalize_services(value):
    if not isinstance(value, (list, tuple)):
        raise ValueError('搜索服务配置无效')
    services = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError('搜索服务配置无效')
        name = item.get('name')
        base = item.get('base')
        if not isinstance(name, str) or not isinstance(base, str):
            raise ValueError('搜索服务配置无效')
        name, base = name.strip(), base.strip()
        if not 1 <= len(name) <= 32 or not base or len(base) > 2048:
            raise ValueError('搜索服务配置无效')
        services.append({'name': name, 'base': base})
    return services[:32]


def normalize_setting(key, value):
    if key in ('autoFollow', 'autoReplace', 'quitOnClose'):
        if type(value) is not bool:
            raise ValueError('开关设置需要布尔值')
        return value
    if key == 'searchRule':
        if value not in RANK_RULES:
            raise ValueError('未知搜索排序规则')
        return value
    if key == 'preferredUploaders':
        return normalize_uploaders(value)
    if key == 'appearance':
        return normalize_appearance(value)
    if key in ('musicFolder', 'audioFolder', 'videoLibrary'):
        if not isinstance(value, str):
            raise ValueError('文件夹设置需要文本')
        return value.strip()
    if key == 'preferredSource':
        if value is not None and not isinstance(value, str):
            raise ValueError('优先搜索设置无效')
        return None if value is None else value.strip()
    if key == 'searchServices':
        return _normalize_services(value)
    if key == 'lastUpdateCheck':
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError('更新时间无效')
        return float(value)
    raise KeyError(key)


class SettingsStore:
    def __init__(self, path):
        self.path = Path(path)
        self.values = self._load()

    def _legacy_text(self, name):
        path = self.path.parent / name
        try:
            return path.read_text(encoding='utf-8-sig')
        except (OSError, UnicodeError):
            return None

    def _legacy(self):
        values = deepcopy(DEFAULTS)
        for key, name in (('autoFollow', 'auto-follow.txt'), ('autoReplace', 'auto-replace-vip.txt')):
            text = self._legacy_text(name)
            if text is not None:
                values[key] = text.strip() != '0'
        rule = self._legacy_text('search-rule.txt')
        if rule is not None:
            values['searchRule'] = rule.strip() if rule.strip() in RANK_RULES else 'balanced'
        uploaders = self._legacy_text('preferred-uploaders.txt')
        if uploaders is not None:
            try:
                values['preferredUploaders'] = normalize_uploaders(uploaders)
            except ValueError:
                values['preferredUploaders'] = []
        appearance = self._legacy_text('appearance.json')
        if appearance is not None:
            try:
                values['appearance'] = normalize_appearance(json.loads(appearance))
            except (ValueError, TypeError):
                values['appearance'] = None
        for key, name in (('musicFolder', 'music-folder.txt'), ('audioFolder', 'audio-folder.txt')):
            text = self._legacy_text(name)
            if text is not None:
                candidate = Path(text.strip())
                if candidate.is_absolute():
                    values[key] = str(candidate)
        library = self._legacy_text('video-library.txt')
        if library is not None:
            values['videoLibrary'] = library.strip()
        preferred = self._legacy_text('preferred-search.txt')
        if preferred is not None:
            values['preferredSource'] = preferred.strip()
        services = self._legacy_text('search-services.json')
        if services is not None:
            try:
                values['searchServices'] = _normalize_services(json.loads(services))
            except (ValueError, TypeError, json.JSONDecodeError):
                values['searchServices'] = []
        return values

    @staticmethod
    def _migrate(data):
        version = data.get('version', 0)
        if isinstance(version, bool) or not isinstance(version, (int, float)):
            version = 0
        migrated = dict(data)
        if version < 1:
            for old, new in _LEGACY_ALIASES.items():
                if old in migrated and new not in migrated:
                    migrated[new] = migrated[old]
            migrated['version'] = 1
        return migrated

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding='utf8'))
        except FileNotFoundError:
            return self._legacy()
        except (OSError, ValueError, UnicodeError):
            return self._legacy()
        if not isinstance(raw, dict):
            return self._legacy()
        raw = self._migrate(raw)
        values = deepcopy(DEFAULTS)
        for key in DEFAULTS:
            if key == 'version' or key not in raw:
                continue
            try:
                values[key] = normalize_setting(key, raw[key])
            except (ValueError, TypeError, KeyError):
                pass
        values['version'] = CURRENT_VERSION
        return values

    def get(self, key, default=None):
        if key not in DEFAULTS:
            return default
        return self.values.get(key, default)

    def update(self, **changes):
        normalized = {}
        for key, value in changes.items():
            if key not in DEFAULTS or key == 'version':
                raise KeyError(key)
            normalized[key] = normalize_setting(key, value)
        previous = self.values
        self.values = {**self.values, **normalized}
        try:
            self.save()
        except Exception:
            self.values = previous
            raise
        return deepcopy(normalized)

    def set(self, key, value):
        return self.update(**{key: value})

    def save(self):
        data = deepcopy(self.values)
        data['version'] = CURRENT_VERSION
        atomic_write(self.path, json.dumps(data, ensure_ascii=False, indent=2))
