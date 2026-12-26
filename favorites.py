from urllib.parse import parse_qs, urlsplit
import re

from library import Song
from sources import USER_AGENT


def collection_id(source, value):
    value = value.strip()
    if re.fullmatch(r'[1-9][0-9]{0,17}', value):
        return value
    url = urlsplit(value.replace('/#/', '/'))
    params = parse_qs(url.query)
    if source == 'netease' and url.hostname in {'music.163.com', 'y.music.163.com'} and 'playlist' in url.path:
        number = params.get('id', [''])[0]
    else:
        number = ''
    if not re.fullmatch(r'[1-9][0-9]{0,17}', number):
        raise ValueError('请粘贴完整歌单地址，或直接输入数字编号')
    return number


async def netease(client, endpoint, **params):
    response = await client.get('https://music.163.com/api/' + endpoint, params=params,
                                headers={'Referer': 'https://music.163.com/', 'User-Agent': USER_AGENT})
    response.raise_for_status()
    result = response.json()
    if result.get('code') != 200:
        raise ValueError('无法读取网易云数据，请检查编号和公开权限')
    return result


async def folders(player, source, uid):
    if not re.fullmatch('[1-9][0-9]{0,17}', uid):
        raise ValueError('请输入网易云用户 UID')
    items = []
    while True:
        data = await netease(player.client, 'user/playlist', uid=uid, offset=len(items), limit=50)
        rows = data.get('playlist') or []
        if not rows or str(rows[0]['id']) in {item['id'] for item in items}:
            break
        items.extend({'id': str(row['id']), 'title': row['name']} for row in rows)
        if not data.get('more'):
            break
    return items


async def collection(player, source, value):
    number = collection_id(source, value)
    if source == 'netease':
        result = await netease(player.client, 'v6/playlist/detail', id=number, n=1000, s=0)
        playlist = result.get('playlist')
        if not playlist:
            raise ValueError('歌单不存在或未公开')
        tracks = {row['id']: row for row in playlist.get('tracks') or []}
        order = [row['id'] for row in playlist.get('trackIds') or []] or list(tracks)
        missing = [sid for sid in order if sid not in tracks]
        for i in range(0, len(missing), 50):
            ids = ','.join('{"id":%d}' % sid for sid in missing[i:i + 50])
            details = await netease(player.client, 'v3/song/detail', c='[' + ids + ']')
            tracks.update({row['id']: row for row in details.get('songs') or []})
        songs = []
        for sid in order:
            if sid in tracks:
                item = tracks[sid]
                artist = ' / '.join(ar['name'] for ar in item.get('ar') or [])
                songs.append(Song('', item['name'], artist, round(item.get('dt', 0) / 1000),
                                  source='netease', source_id=str(sid)))
        return playlist['name'], songs
    raise ValueError('仅支持网易云歌单')
