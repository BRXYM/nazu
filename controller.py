import asyncio
import logging
import time

import httpx

from audio_cache import play_stream
from fingerprint import Fingerprinter, MIN_FRAMES, compare
from library import Song
from providers import Bilibili
from netease import CloudMusic, NeteaseCatalog, normalized
from uploaders import matches_uploader, uploader_profile
from engine import Engine


LOG = logging.getLogger(__name__)

RANK_RULES = ('balanced', 'popular', 'match', 'duration')
CLOSE_MATCH = 0.04
CLOSE_RELEVANCE = 0.5


class Controller:
    def __init__(self, post, source_id=None, engine=None, cache=None, sources=None):
        self.sources = sources
        self.cache = cache
        self.song_id = None
        self.post = post
        self.cloud = CloudMusic(source_id)
        self.engine = engine if engine is not None else Engine()
        self.owns_engine = engine is None
        self.track = None
        self.owned = None
        self.last_attempt = None
        self.job = None
        self.candidates = []
        self.enabled = True
        self.quit = False
        self.current_status = ''
        self.handoff = asyncio.Lock()
        self.auto_replace = True
        self.automatic_handoff = False
        self.catalog_song = None
        self.elapsed = 0.0
        self.observed_at = None
        self.last_elapsed = -1
        self.rank_rule = 'balanced'
        self.preferred_uploaders = []

    def status(self, message):
        if self.current_status != message:
            self.current_status = message
            self.post('status', message)

    async def run(self):
        async with httpx.AsyncClient(timeout=8) as client:
            self.catalog = NeteaseCatalog(client)
            self.fingerprints = Fingerprinter(client)
            try:
                while not self.quit:
                    try:
                        await self.tick()
                    except (OSError, RuntimeError, TimeoutError) as error:
                        LOG.warning('Monitor: %s', error)
                        self.status('正在重新连接网易云或 Sumi…')
                    await asyncio.sleep(0.45)
            finally:
                await self.cancel_lookup()
                await self.release(resume=True)
                if self.owns_engine:
                    await self.engine.close()

    async def cancel_lookup(self):
        if self.job:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
            self.job = None

    async def tick(self):
        track = await self.cloud.current()
        if self.owned:
            await self.update_handoff(track)
        if (track.key if track else None) != (self.track.key if self.track else None):
            await self.cancel_lookup()
            self.song_id = None
            self.catalog_song = None
            self.post('membership', None)
            self.last_attempt = None
            self.candidates = []
            self.post('candidates', [])
            self.post('matches', [])
            self.elapsed = 0.0
            self.last_elapsed = -1
        previous = self.track
        now = time.monotonic()
        if (previous and track and previous.key == track.key and previous.state == 'playing'
                and self.observed_at is not None):
            self.elapsed += now - self.observed_at
        self.observed_at = now
        if track != previous or (track and track.position is None and int(self.elapsed) != self.last_elapsed):
            self.last_elapsed = int(self.elapsed)
            self.post('track', track)
            self.post('elapsed', self.last_elapsed)
        self.track = track
        if not self.enabled or self.owned or self.handoff.locked():
            return
        if not track:
            self.status('等待音乐播放器发布 Windows 媒体会话')
            return
        signal = (track.key, track.state, track.restricted, track.can_play)
        if self.last_attempt == signal:
            return
        self.last_attempt = signal
        await self.cancel_lookup()
        if track.state not in ('playing', 'paused', 'stopped'):
            return
        paused_by_user = track.state == 'paused' and (
            (track.can_play and not track.restricted) or
            (previous and previous.key == track.key and previous.state == 'playing'
             and previous.restricted == track.restricted))
        self.job = asyncio.create_task(self.check_restriction(track, paused_by_user))

    async def check_restriction(self, track, paused_by_user=False):
        try:
            if track.restricted:
                self.post('membership', {'kind': 'restricted'})
            elif CloudMusic.is_netease(track.source):
                if self.catalog_song is None:
                    self.post('membership', {'kind': 'checking'})
                    self.status('正在核对网易云曲目类型…')
                    self.catalog_song = await self.catalog.song(track)
                song = self.catalog_song
                if song is None:
                    self.post('membership', {'kind': 'unknown'})
                    self.status('未找到唯一的曲目类型，可重新识别或手动搜索')
                    return
                self.song_id = song.id
                self.post('membership', {'kind': 'vip' if song.vip else 'regular',
                                         'duration': song.duration})
                if not song.vip:
                    self.status('非会员歌曲，保留原播放器')
                    return
            else:
                self.post('membership', {'kind': 'unknown'})
                if not self.auto_replace:
                    self.status('播放器未提供会员限制信息，会员歌曲自动替换已关闭')
                    return
            if not self.auto_replace:
                self.status('会员歌曲自动替换已关闭，可手动搜索')
                return
            if paused_by_user:
                self.status('原播放器已暂停，继续播放后自动匹配')
                return
            if track.state != 'playing':
                if not track.restricted and (track.can_play or (track.position or 0) > 1):
                    self.status('原播放器已停止，可手动搜索')
                    return
                await asyncio.sleep(0.9)
            fresh = await self.cloud.current()
            if not fresh or fresh.key != track.key or fresh.state != track.state:
                return
            if (fresh.restricted, fresh.can_play) != (track.restricted, track.can_play):
                return
            if not self.auto_replace:
                return
            await self.lookup(fresh)
        except (OSError, RuntimeError, httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            LOG.warning('Membership check failed: %s: %s', type(error).__name__, error)
            self.post('membership', {'kind': 'unknown'})
            self.status('未能确认曲目类型，请重新识别或手动搜索')

    @staticmethod
    def same_recording(track, song):
        title, artist = normalized(track.title), normalized(track.artist)
        name = normalized(song.title)
        if not title or not artist or name not in {title, artist + title, title + artist}:
            return False
        if name == title and normalized(song.author) != artist:
            return False
        return not (track.duration and song.duration and abs(track.duration - song.duration) > 5)

    @staticmethod
    def compatible(track, song):
        """Loose metadata match for upload sites whose titles include extra text."""
        title, artist = normalized(track.title), normalized(track.artist)
        name = normalized(song.title)
        if not title or not name:
            return False
        text = normalized(song.title + ' ' + song.author)
        own = normalized(track.title + ' ' + track.artist)
        if any(tag in text and tag not in own for tag in
               ('翻唱', '伴奏', 'live', 'remix', '加速', 'dj', '纯音乐', 'cover')):
            return False
        if title not in text and name not in normalized(track.title):
            return False
        if artist and artist not in text and normalized(song.author) != artist:
            return False
        if track.duration and song.duration:
            if abs(track.duration - song.duration) > max(10, track.duration * 0.06):
                return False
        return True

    @staticmethod
    def relevance(track, song):
        title, artist = normalized(track.title), normalized(track.artist)
        text = normalized(song.title + ' ' + song.author)
        name = normalized(song.title)
        score = 0.0
        if name == title:
            score += 3
        elif title and title in name:
            score += 2
        elif title and title in text:
            score += 1
        if artist and (normalized(song.author) == artist or artist in text):
            score += 2
        if track.duration and song.duration:
            score -= min(1.0, abs(track.duration - song.duration) / max(track.duration, 1))
        return score

    def current_rule(self):
        return self.rank_rule if self.rank_rule in RANK_RULES else 'balanced'

    def is_preferred_uploader(self, song):
        if not self.preferred_uploaders:
            return False
        return matches_uploader(uploader_profile(self.preferred_uploaders),
                                song.author or '', getattr(song, 'author_mid', ''))

    @staticmethod
    def duration_gap(track, song, stream=None):
        duration = (stream or {}).get('duration') or song.duration or 0
        if track and track.duration and duration:
            return abs(track.duration - duration)
        return float('inf')

    def sort_by_rule(self, track, rows):
        rule = self.current_rule()
        if rule == 'popular':
            rows.sort(key=lambda row: (-row[1].play, -self.relevance(track, row[1]), row[0]))
        elif rule == 'duration':
            rows.sort(key=lambda row: (self.duration_gap(track, row[1]), -self.relevance(track, row[1]),
                                       -row[1].play, row[0]))
        elif rule == 'match':
            rows.sort(key=lambda row: (-self.relevance(track, row[1]), -row[1].play, row[0]))
        else:
            top = max(self.relevance(track, song) for _, song in rows)
            rows.sort(key=lambda row: (
                0 if self.relevance(track, row[1]) >= top - CLOSE_RELEVANCE else 1,
                -row[1].play, -self.relevance(track, row[1]), row[0]))
        return rows

    def shortlist(self, track, candidates, limit=5):
        scored = [(self.compatible(track, song), self.relevance(track, song), index)
                  for index, song in enumerate(candidates)]
        pool = [row for row in scored if row[0]] or scored
        rule = self.current_rule()
        if rule == 'popular':
            pool.sort(key=lambda row: (
                0 if self.is_preferred_uploader(candidates[row[2]]) else 1,
                -candidates[row[2]].play, -row[1], row[2]))
        elif rule == 'duration':
            pool.sort(key=lambda row: (
                0 if self.is_preferred_uploader(candidates[row[2]]) else 1,
                self.duration_gap(track, candidates[row[2]]), -row[1], -candidates[row[2]].play, row[2]))
        else:
            pool.sort(key=lambda row: (
                0 if self.is_preferred_uploader(candidates[row[2]]) else 1,
                -row[1], -candidates[row[2]].play, row[2]))
        chosen = [index for _, _, index in pool[:limit]]
        for ok, _, index in scored:
            if ok and candidates[index].source != 'bilibili' and index not in chosen:
                chosen.append(index)
        return chosen

    def ranked_candidates(self, track, songs):
        """Order metadata-compatible results by preferred uploaders and the search rule."""
        rule = self.current_rule()
        original = list(songs)
        if not track:
            if not self.preferred_uploaders and rule != 'popular':
                return original
            indexed = list(enumerate(original))
            if rule == 'popular':
                indexed.sort(key=lambda row: (
                    0 if self.is_preferred_uploader(row[1]) else 1, -row[1].play, row[0]))
            else:
                indexed.sort(key=lambda row: (0 if self.is_preferred_uploader(row[1]) else 1, row[0]))
            return [song for _, song in indexed]
        indexed = list(enumerate(original))
        compatible = [(index, song) for index, song in indexed if self.compatible(track, song)]
        if not compatible:
            return original
        rest = [song for index, song in indexed if not self.compatible(track, song)]
        preferred = [(index, song) for index, song in compatible if self.is_preferred_uploader(song)]
        if preferred:
            others = [(index, song) for index, song in compatible if not self.is_preferred_uploader(song)]
            ordered = self.sort_by_rule(track, preferred)
            if others:
                ordered += self.sort_by_rule(track, others)
        else:
            ordered = self.sort_by_rule(track, compatible)
        return [song for _, song in ordered] + rest

    def pick_compatible(self, track, options):
        """Select one available compatible result according to preference and search rule."""
        preferred = [row for row in options if self.is_preferred_uploader(row[1])]
        if preferred:
            options = preferred
        rule = self.current_rule()
        if rule == 'popular':
            return max(options, key=lambda row: (row[1].play, self.relevance(track, row[1]), -row[0]))
        if rule == 'duration':
            return min(options, key=lambda row: (self.duration_gap(track, row[1], row[2]),
                                                 -self.relevance(track, row[1]), -row[1].play, row[0]))
        if rule == 'match':
            return max(options, key=lambda row: (self.relevance(track, row[1]), row[1].play, -row[0]))
        top = max(self.relevance(track, row[1]) for row in options)
        close = [row for row in options if self.relevance(track, row[1]) >= top - CLOSE_RELEVANCE]
        return max(close, key=lambda row: (row[1].play, self.relevance(track, row[1]), -row[0]))

    def pick_fingerprint(self, track, matches):
        """Select one fingerprinted result, preferring configured uploaders."""
        preferred = [row for row in matches if self.is_preferred_uploader(row[1])]
        if preferred:
            matches = preferred
        rule = self.current_rule()
        if rule == 'popular':
            return max(matches, key=lambda row: (row[1].play, row[3].score, -row[0]))
        if rule == 'duration':
            return min(matches, key=lambda row: (self.duration_gap(track, row[1], row[2]),
                                                 -row[3].score, -row[1].play, row[0]))
        if rule == 'match':
            return max(matches, key=lambda row: (row[3].score, row[1].play, -row[0]))
        top = max(row[3].score for row in matches)
        close = [row for row in matches if row[3].score >= top - CLOSE_MATCH]
        return max(close, key=lambda row: (row[1].play, row[3].score, -row[0]))

    async def resolve_candidate(self, candidate):
        return await self.sources.get(candidate.source).resolve(candidate)

    async def lookup(self, track, suggest_only=False, relay=False):
        try:
            self.post('matches', [])
            saved = self.cache.mapping(track) if self.cache else None
            cached = self.cache.mapped(saved) if saved else None
            if cached and not suggest_only and not relay:
                self.song_id = saved.get('id')
                candidate = Song(**{key: cached[key] for key in Song.__dataclass_fields__ if key in cached})
                self.candidates = [candidate]
                self.post('candidates', self.candidates)
                await self.take_over(track, candidate, cached, saved.get('offset', 0), None, manual=False)
                return
            provider = self.sources.preferred
            self.status('正在搜索 · ' + (provider.name if hasattr(provider, 'name') else provider.capabilities.name))
            candidates, _ = await provider.search(f'{track.title} {track.artist}'.strip())
            if not candidates:
                candidates, _ = await provider.search(track.title)
            artist = normalized(track.artist)
            candidates.sort(key=lambda song: artist not in normalized(song.author + song.title))
            if isinstance(provider, Bilibili) and not suggest_only:
                local, _ = await self.sources.get('local').search(track.title)
                candidates.extend(item for item in local if self.same_recording(track, item))
            if isinstance(provider, Bilibili):
                candidates = self.ranked_candidates(track, candidates)
            self.candidates = candidates
            self.post('candidates', candidates)
            if not candidates:
                self.status('未找到对应音源，请在设置中选择媒体目录或配置搜索服务')
                return
            if relay:
                await self.play_related(track, candidates)
                return
            if suggest_only:
                self.status('请选择要播放的候选音源')
                return
            if isinstance(provider, Bilibili):
                await self.rank_candidates(track, candidates, self.shortlist(track, candidates))
            else:
                await self.rank_candidates(track, candidates)
        except (RuntimeError, TimeoutError, OSError, httpx.HTTPError, ValueError, KeyError) as error:
            LOG.warning('Lookup failed: %s: %s', type(error).__name__, error)
            self.status(str(error) if isinstance(error, RuntimeError) else '曲目查询失败，可以点重试')

    async def play_related(self, track, candidates, selected=False):
        """Play a prepared result while retaining ownership of the upstream queue."""
        if self.owned or not track or not self.enabled:
            return
        options = list(candidates) if selected else [
            song for song in self.ranked_candidates(track, candidates) if self.compatible(track, song)]
        if not options:
            self.status('没有匹配当前曲目的结果，请选择要接力播放的版本')
            return
        for item in options:
            try:
                stream = self.cache.cached(item) or await self.resolve_candidate(item)
                if 'cache_key' not in stream and not stream.get('direct'):
                    stream = await self.cache.prepare(item, stream)
            except (RuntimeError, ValueError, OSError, httpx.HTTPError, KeyError):
                continue
            await self.take_over(track, item, stream, 0, None, manual=True, relay=True)
            return
        self.status('没有可播放的对应音轨，保留原播放器')
        self.post('notice', self.current_status)

    async def relay_results(self, track, songs, selected=False):
        if not track or self.owned or not self.track or track.key != self.track.key:
            return
        if not selected and not any(self.compatible(track, song) for song in songs):
            return
        await self.cancel_lookup()
        self.status('正在准备接力播放…')
        try:
            await self.play_related(track, songs, selected)
        except (OSError, RuntimeError, ValueError, httpx.HTTPError) as error:
            self.status(str(error))
            self.post('notice', self.current_status)

    async def rank_candidates(self, track, candidates, indexes=None):
        # Keep indices stable for the UI even if a later result is a better match.
        labels = [''] * len(candidates)
        available = []
        reference = None
        matched = []
        fingerprint = CloudMusic.is_netease(track.source)
        order = list(range(len(candidates))) if indexes is None else list(indexes)
        for position, index in enumerate(order):
            candidate = candidates[index]
            if not self.auto_replace or self.quit:
                return
            try:
                stream = self.cache.cached(candidate) or await self.resolve_candidate(candidate)
                if 'path' not in stream and not stream.get('direct'):
                    stream = await self.cache.prepare(candidate, stream)
            except (RuntimeError, ValueError, OSError, httpx.HTTPError, KeyError, TypeError):
                labels[index] = '无可用音轨'
                continue
            available.append((index, candidate, stream))
            labels[index] = '可用'
            if track.state != 'playing' or not fingerprint:
                continue
            if reference is None:
                reference = await self.sample(track)
            self.status(f'正在比较音频指纹 · {position + 1}/{len(order)}')
            try:
                match = await self.align(reference, stream)
            except (RuntimeError, ValueError, OSError, httpx.HTTPError):
                labels[index] = '无法分析'
                continue
            if not match:
                labels[index] = '不匹配'
                continue
            labels[index] = f'{match.score:.1%}'
            matched.append((index, candidate, stream, match))
        self.post('matches', labels.copy())
        if not available:
            self.status(f'找到 {len(candidates)} 条结果，可用音轨 0 条。请连接授权媒体库或导入对应文件。')
            return
        if track.state != 'playing' or not fingerprint:
            if fingerprint:
                exact = [(item, stream) for _, item, stream in available if self.compatible(track, item)]
                if len(exact) != 1:
                    self.status(f'可用音轨 {len(available)} 条，无法唯一确认版本，请手动选择')
                    return
                candidate, stream = exact[0]
                await self.take_over(track, candidate, stream, 0, None, manual=False)
                return
            options = [(index, item, stream) for index, item, stream in available if self.compatible(track, item)]
            if not options:
                self.status(f'可用音轨 {len(available)} 条，没有元数据匹配的版本，保留原播放')
                return
            index, candidate, stream = self.pick_compatible(track, options)
            labels[index] = '最佳 匹配'
            self.post('matches', labels)
            await self.take_over(track, candidate, stream, 0, None, manual=False)
            return
        if not matched:
            self.status(f'已检查 {len(available)} 条可用音轨，没有可靠的指纹匹配，保留原播放')
            return
        index, candidate, stream, match = self.pick_fingerprint(track, matched)
        labels[index] = '最佳 ' + labels[index]
        self.post('matches', labels)
        offset, anchor = self.timing(match)
        await self.take_over(track, candidate, stream, offset, match.score, manual=False, anchor=anchor)

    async def sample(self, track):
        if not CloudMusic.is_netease(track.source):
            raise RuntimeError('当前播放器没有可用的进度或采样支持')
        self.status('正在采集网易云播放片段以定位进度（约 14 秒）…')
        reference = await self.fingerprints.rendered(self.cloud, track)
        if len(reference) < MIN_FRAMES:
            raise RuntimeError('无法获取足够的播放片段，请保持网易云播放后重试')
        return reference

    async def align(self, reference, stream):
        # fpcalc -length 0 scans the entire recording, including late seeks.
        if 'path' not in stream and stream.get('direct') and stream.get('audioUrl'):
            frames = await self.fingerprints.remote_audio(stream['audioUrl'])
        else:
            frames = await self.fingerprints.file(stream['path'], 0)
        return await asyncio.to_thread(compare, reference, frames)

    def timing(self, match):
        start = self.fingerprints.sample_position
        offset = match.candidate_start - start if start is not None else 0
        return offset, (match.candidate_start, self.fingerprints.sample_start, start)

    async def take_over(self, track, candidate, stream, offset, score, manual, anchor=None, relay=False):
        if not manual and not self.auto_replace:
            return
        if self.cache and not stream.get('direct') and 'cache_key' not in stream and (
                'audioUrl' in stream or 'path' in stream):
            stream = await self.cache.prepare(candidate, stream)
        if (not relay and anchor is None and track.position is None and track.state == 'playing'
                and CloudMusic.is_netease(track.source)):
            match = await self.align(await self.sample(track), stream)
            if not match:
                raise RuntimeError('无法定位当前播放进度，已保留网易云播放')
            offset, anchor = self.timing(match)
        async with self.handoff:
            fresh = await self.cloud.current()
            if self.owned or not self.enabled or (not manual and not self.auto_replace) or not fresh or fresh.key != track.key:
                return
            if fresh.state != track.state or fresh.state not in ('playing', 'paused', 'stopped') or (
                    not manual and (fresh.restricted, fresh.can_play) != (track.restricted, track.can_play)):
                self.status('原播放器状态已变化，取消接管')
                return
            position = fresh.position
            pause_time = time.monotonic()
            paused_by_bridge = False
            committed = False
            try:
                if fresh.state == 'playing':
                    paused_by_bridge = await self.cloud.control(track, 'pause', {'playing'})
                    if not paused_by_bridge:
                        raise RuntimeError('原播放器没有接受暂停指令')
                    for _ in range(8):
                        fresh = await self.cloud.current()
                        if not fresh or fresh.key != track.key:
                            return
                        if fresh.state == 'paused':
                            break
                        await asyncio.sleep(0.12)
                    else:
                        raise RuntimeError('原播放器暂停未确认，已取消接管')
                if fresh.position is not None:
                    position = fresh.position
                if relay:
                    target = position if position is not None and self.compatible(track, candidate) else 0
                elif anchor and (position is None or anchor[2] is None):
                    target = anchor[0] + pause_time - anchor[1]
                elif position is not None:
                    target = position + offset
                elif not paused_by_bridge:
                    target = offset
                elif not CloudMusic.is_netease(track.source):
                    target = offset
                else:
                    raise RuntimeError('没有可靠的播放进度，已取消接管')
                if stream.get('duration') and target >= stream['duration']:
                    raise RuntimeError('定位位置超出音源时长')
                state = await play_stream(self.engine, stream, max(0, target))
                if state != 'playing':
                    raise RuntimeError('Sumi 播放未启动')
                expected = fresh.state
                fresh = await self.cloud.current()
                if not fresh or fresh.key != track.key or fresh.state != expected:
                    self.owned = None
                    return
                self.automatic_handoff = not manual
                self.owned = (fresh, paused_by_bridge)
                self.last_attempt = (fresh.key, fresh.state, fresh.restricted, fresh.can_play)
                committed = True
                self.post("cover", stream.get("cover", ""))
                self.post('song', candidate)
                if self.cache and not relay:
                    self.cache.save(stream, track, self.song_id, offset)
                label = '手动选择' if manual else '已保存的对应关系'
                if score is not None:
                    label = f'指纹匹配 {score:.1%}'
                elif 'path' in stream:
                    label = '本地音频'
                elif stream.get('direct'):
                    label = 'B 站音源'
                if relay:
                    self.status(f'Sumi 正在播放 · {candidate.title}，播完后通知原播放器切歌')
                else:
                    self.status(f'Sumi 正在播放（{label}） · {candidate.title}')
                self.post('owned', True)
            finally:
                if not committed:
                    self.owned = None
                    await self.stop_engine()
                    if paused_by_bridge:
                        await self.cloud.control(track, 'play', {'paused'})

    async def stop_engine(self):
        if self.engine.child and self.engine.child.poll() is None:
            try:
                await self.engine.call('stop', timeout=3)
            except (OSError, RuntimeError):
                if self.owns_engine:
                    await self.engine.close()
                else:
                    self.status('播放窗口连接已中断')

    async def release(self, resume):
        async with self.handoff:
            if not self.owned:
                return None
            track, paused_by_bridge = self.owned
            self.owned = None
            self.post('owned', False)
            self.post('song', None)
            try:
                await self.stop_engine()
            finally:
                if resume and paused_by_bridge:
                    await self.cloud.control(track, 'play', {'paused'})
            return track

    async def update_handoff(self, fresh):
        track, _ = self.owned
        if not fresh or fresh.key != track.key or fresh.state != track.state:
            await self.release(resume=False)
            self.status('播放已交回原播放器')
            return
        try:
            child = self.engine.child
            status = await self.engine.call('status', timeout=2) if child and child.poll() is None else {'state': 'error'}
            state = status['state']
            self.post('progress', status)
        except (OSError, RuntimeError):
            state = 'error'
        if state in ('idle', 'error'):
            await self.release(resume=True)
            self.status('Sumi 播放已中断，播放已交回原播放器')
        elif state == 'ended':
            await self.advance()

    async def advance(self):
        # Only the caller that actually released this handoff may advance the queue.
        track = await self.release(resume=False)
        if track is None:
            return
        if await self.cloud.control(track, 'next', {track.state}):
            self.status('已向原播放器发送下一首指令')
        else:
            self.status('Sumi 已播完，原播放器未接受下一首指令')

    async def action(self, name, arg=None):
        try:
            if name == 'enable':
                self.enabled = arg
                if not arg:
                    await self.cancel_lookup()
                    await self.release(resume=True)
                self.last_attempt = None
            elif name == 'auto-replace':
                self.auto_replace = arg
                await self.cancel_lookup()
                if not arg and self.owned and self.automatic_handoff:
                    await self.release(resume=True)
                self.last_attempt = None
                await self.tick()
            elif name == 'retry':
                self.catalog_song = None
                await self.cancel_lookup()
                self.last_attempt = None
            elif name == 'search' and self.track and not self.owned:
                await self.cancel_lookup()
                self.job = asyncio.create_task(self.lookup(self.track, relay=True))
            elif name == 'select' and self.enabled and self.track and not self.owned and arg in self.candidates:
                await self.relay_results(self.track, [arg], selected=True)
            elif name == 'toggle' and self.owned:
                await self.engine.call('toggle')
            elif name == 'next' and self.owned:
                await self.advance()
            elif name == 'seek' and self.owned:
                await self.engine.call('seek', position=arg, timeout=4)
            elif name in ('toggle', 'previous', 'next', 'seek') and self.track and not self.owned:
                async with self.handoff:
                    if self.owned:
                        return
                    track = self.track
                    command = ('pause' if track.state == 'playing' else 'play') if name == 'toggle' else name
                    if not await self.cloud.control(track, command, {track.state}, position=arg):
                        self.post('notice', '原播放器未接受此操作')
            elif name == 'return':
                await self.release(resume=True)
                fresh = await self.cloud.current()
                if fresh:
                    self.last_attempt = (fresh.key, fresh.state, fresh.restricted, fresh.can_play)
                self.status('播放已交回原播放器')
            elif name == 'quit':
                self.enabled = False
                self.quit = True
        except (OSError, RuntimeError, httpx.HTTPError, ValueError) as error:
            self.status(str(error))
