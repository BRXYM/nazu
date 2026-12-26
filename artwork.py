from urllib.parse import urlsplit
import mutagen


def video_cover(url):
    if not url:
        return ''
    parsed = urlsplit(url)
    if parsed.scheme in ('http', 'https') and parsed.hostname and parsed.username is None:
        return parsed._replace(scheme='https').geturl()
    return ''


def embedded_cover(path):
    if not path:
        return None
    try:
        media = mutagen.File(path)
        if not media:
            return None
        pictures = getattr(media, 'pictures', None)
        if pictures:
            return pictures[0].data
        tags = media.tags
        if tags:
            if 'covr' in tags:
                return bytes(tags['covr'][0])
            if hasattr(tags, 'getall'):
                images = tags.getall('APIC')
                if images:
                    return images[0].data
    except (mutagen.MutagenError, OSError, ValueError, IndexError, TypeError):
        pass
    return None
