import re

from netease import normalized


MAX_UPLOADERS = 100
MAX_NAME = 60
MID_PATTERN = re.compile(r'^\d{1,20}$')


def clean_name(value):
    return re.sub(r'[\t\r\n]+', ' ', str(value or '')).strip()


def parse_mid(value):
    if value is None or isinstance(value, bool):
        return ''
    text = str(value).strip()
    if not text:
        return ''
    if not MID_PATTERN.fullmatch(text):
        raise ValueError('UP 主 UID 格式无效')
    return text


def _raw_entries(value):
    if value is None:
        return
    if isinstance(value, str):
        for line in value.splitlines():
            if not line.strip():
                continue
            if '\t' in line:
                mid, name = line.split('\t', 1)
                yield {'mid': mid, 'name': name}
            else:
                for part in re.split(r'[,，]', line):
                    yield {'mid': '', 'name': part}
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                mid = item.get('mid')
                if mid is None or mid == '':
                    mid = item.get('uid', '')
                yield {'mid': mid, 'name': item.get('name', '')}
            elif isinstance(item, str):
                if '\t' in item:
                    mid, name = item.split('\t', 1)
                    yield {'mid': mid, 'name': name}
                else:
                    yield {'mid': '', 'name': item}
            # Ignore unrelated values rather than turning e.g. True into a UID.
        return
    raise ValueError('优先 UP 主格式无效')


def normalize_uploaders(value):
    """Return normalized ``{mid, name}`` uploader entries.

    Legacy plain-name text and lists remain supported. Names are converted to
    name-only entries so they can still be matched and later upgraded with a UID.
    Bilibili allows different accounts to share a display name, so different
    UIDs are kept separate even when their names normalize to the same text.
    """
    result = []
    by_mid = {}
    name_only = {}
    names = set()
    for raw in _raw_entries(value):
        mid = parse_mid(raw['mid'])
        name = clean_name(raw['name'])
        if len(name) > MAX_NAME:
            raise ValueError(f'UP 主名称不能超过 {MAX_NAME} 个字符')
        if not mid and not name:
            continue
        key = normalized(name)
        if not mid and not key:
            continue
        if mid:
            existing = by_mid.get(mid)
            if existing is not None:
                if name:
                    result[existing]['name'] = name
                continue
            candidates = name_only.get(key, [])
            if candidates:
                index = candidates.pop(0)
                result[index]['mid'] = mid
                result[index]['name'] = name or result[index]['name']
                by_mid[mid] = index
                continue
            if len(result) >= MAX_UPLOADERS:
                raise ValueError(f'优先 UP 主最多设置 {MAX_UPLOADERS} 个')
            index = len(result)
            result.append({'mid': mid, 'name': name})
            by_mid[mid] = index
            if key:
                names.add(key)
        else:
            if key in names:
                continue
            if len(result) >= MAX_UPLOADERS:
                raise ValueError(f'优先 UP 主最多设置 {MAX_UPLOADERS} 个')
            index = len(result)
            result.append({'mid': '', 'name': name})
            names.add(key)
            name_only.setdefault(key, []).append(index)
    return result


def format_uploaders(entries):
    lines = []
    for item in normalize_uploaders(entries):
        if item['mid']:
            lines.append(item['mid'] + '\t' + item['name'])
        else:
            lines.append(item['name'])
    return '\n'.join(lines)


def _entry(item):
    if isinstance(item, dict):
        mid = item.get('mid')
        if mid is None or mid == '':
            mid = item.get('uid', '')
        return parse_mid(mid), clean_name(item.get('name', ''))
    if isinstance(item, str):
        if '\t' in item:
            mid, name = item.split('\t', 1)
            return parse_mid(mid), clean_name(name)
        return '', clean_name(item)
    return '', ''


def uploader_profile(entries):
    """Build fast lookup sets for preferred uploader matching."""
    mids = set()
    names = set()
    name_only = set()
    for item in entries or ():
        try:
            mid, name = _entry(item)
        except ValueError:
            continue
        key = normalized(name)
        if mid:
            mids.add(mid)
        if key:
            names.add(key)
            if not mid:
                name_only.add(key)
    return mids, names, name_only


def matches_uploader(profile, author='', mid=''):
    """Match by stable UID when available, otherwise fall back to display name."""
    mids, names, name_only = profile
    uploader_mid = str(mid or '').strip()
    key = normalized(author or '')
    if uploader_mid:
        if uploader_mid in mids:
            return True
        # A legacy name-only entry has no UID to compare, so keep it working
        # even when the song now carries a UID.
        return bool(key) and key in name_only
    return bool(key) and key in names
