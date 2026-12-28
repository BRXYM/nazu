import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch

from controller import Controller
from library import Song
from netease import Track, CloudMusic


class RestrictionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.current = Track('cloudmusic.exe','测试曲','作者','','stopped',180,None,False,False)
        self.c = Controller(lambda *_: None)
        self.c.cloud.current = AsyncMock(side_effect=lambda: self.current)
        self.c.cloud.control = AsyncMock()
        self.c.catalog = AsyncMock()
        self.c.catalog.song.return_value = Mock(vip=True,id=11,duration=180)
        self.c.cache = Mock()
        self.c.cache.mapping.return_value = None
        self.c.cache.cached.return_value = {'cache_key':'test','duration':180,'path':'test'}
        self.c.sources = Mock()
        self.c.sources.preferred.name = '测试库'
        self.song = Song('', '测试曲','作者',180,source='local',source_id='1')
        self.search = self.c.sources.preferred.search = AsyncMock(return_value=([self.song],0))
        self.c.engine.call = AsyncMock(return_value='playing')

    async def tick(self):
        with patch('controller.asyncio.sleep',new=AsyncMock()):
            await self.c.tick()
            if self.c.job:
                await self.c.job

    async def test_unplayable_vip_starts_once_without_pause(self):
        await self.tick()
        self.assertTrue(self.c.owned)
        self.assertEqual(self.c.engine.call.await_args.kwargs['offset'],0)
        self.c.cloud.control.assert_not_called()
        self.c.engine.child = Mock()
        self.c.engine.child.poll.return_value = None
        self.c.engine.call.return_value = {'state':'playing'}
        await self.tick()
        self.assertTrue(self.c.owned)
        self.search.assert_awaited_once()

    async def test_explicit_paused_block_keeps_progress(self):
        self.current = replace(self.current,source='QQMusic.exe',state='paused',restricted=True,position=37)
        await self.tick()
        self.c.catalog.song.assert_not_called()
        self.assertEqual(self.c.engine.call.await_args.kwargs['offset'],37)

    async def test_regular_play_and_pause_classify_once_without_replacement(self):
        self.c.catalog.song.return_value = Mock(vip=False,id=12,duration=180)
        self.current = replace(self.current,state='playing')
        await self.tick()
        self.current = replace(self.current,state='paused',can_play=True)
        await self.tick()
        self.search.assert_not_called()
        self.c.catalog.song.assert_awaited_once()
        self.c.engine.call.assert_not_called()

    async def test_non_vip_stop(self):
        self.c.catalog.song.return_value = Mock(vip=False)
        await self.tick()
        self.search.assert_not_called()

    async def test_ambiguous_versions_do_not_start(self):
        self.search.return_value = ([self.song,replace(self.song,source_id='2')],0)
        await self.tick()
        self.c.engine.call.assert_not_called()

    async def test_changed_track_during_search(self):
        async def change(query):
            self.current = replace(self.current,title='下一首')
            return [self.song],0
        self.search.side_effect = change
        await self.tick()
        self.c.engine.call.assert_not_called()

    def test_player_selection(self):
        for app in ['QQMusic.exe','cloudmusic.exe','KuGou.exe','Spotify.exe']:
            self.assertTrue(CloudMusic().matches(app))
        self.assertFalse(CloudMusic().matches('chrome.exe'))

    async def test_same_song_progress_seek_pause_and_disconnect(self):
        self.c.catalog.song.return_value = Mock(vip=False,id=12,duration=180)
        self.c.post = Mock()
        self.current = replace(self.current, state='playing', position=31, can_seek=True)
        await self.tick()
        self.current = replace(self.current, position=94)
        await self.tick()
        self.c.post.assert_any_call('track', self.current)
        await self.c.action('seek', 88)
        self.c.cloud.control.assert_awaited_once_with(self.current, 'seek', {'playing'}, position=88)
        self.current = replace(self.current, state='paused',can_play=True)
        await self.tick()
        self.c.post.assert_any_call('track', self.current)
        self.current = None
        await self.tick()
        self.c.post.assert_any_call('track', None)
        self.search.assert_not_called()

    async def test_elapsed_excludes_pauses_and_resets_for_new_track(self):
        self.c.catalog.song.return_value = Mock(vip=False,id=12,duration=180)
        self.current = replace(self.current, state='playing')
        self.c.post = Mock()
        with patch('controller.time') as timer:
            timer.monotonic.side_effect = [100,105,118,123,127]
            await self.tick()
            self.current = replace(self.current, state='paused',can_play=True)
            await self.tick()
            self.assertEqual(self.c.elapsed,5)
            self.current = replace(self.current, state='playing')
            await self.tick()
            self.assertEqual(self.c.elapsed,5)
            await self.tick()
            self.assertEqual(self.c.elapsed,10)
            self.current = replace(self.current,title='换歌')
            await self.tick()
            self.assertEqual(self.c.elapsed,0)
            self.assertIsNone(self.c.track.position)

    async def test_vip_paused_then_resumed_matches_even_without_explicit_marker(self):
        self.c.post = Mock()
        self.current = replace(self.current, state='paused',can_play=True)
        await self.tick()
        self.c.post.assert_any_call('membership', {'kind':'vip','duration':180})
        self.search.assert_not_called()
        self.current = replace(self.current, state='playing',can_play=False,position=27)
        self.c.sample = AsyncMock(return_value=[1])
        self.c.align = AsyncMock(return_value=Mock(candidate_start=29,score=0.99))
        self.c.fingerprints = Mock(sample_start=100,sample_position=27)
        self.c.cache.cached.return_value = {'cache_key':'test','path':'test','duration':180}
        async def pause(*args):
            self.current = replace(self.current,state='paused',position=41)
            return True
        self.c.cloud.control.side_effect = pause
        await self.tick()
        self.c.catalog.song.assert_awaited_once()
        self.search.assert_awaited_once()
        self.assertTrue(self.c.owned)
        self.assertEqual(self.c.engine.call.await_args.kwargs['offset'],43)

    async def test_disabled_still_classifies_and_reenable_rechecks_current_track(self):
        self.c.post = Mock()
        self.c.auto_replace = False
        await self.tick()
        self.c.post.assert_any_call('membership', {'kind':'vip','duration':180})
        self.search.assert_not_called()
        with patch('controller.asyncio.sleep',new=AsyncMock()):
            await self.c.action('auto-replace',True)
            await self.c.job
        self.assertTrue(self.c.owned)
        await self.c.action('auto-replace',False)
        await self.c.job
        self.assertIsNone(self.c.owned)
        self.search.assert_awaited_once()

    async def test_unknown_membership_does_not_search(self):
        self.c.catalog.song.return_value = None
        self.c.post = Mock()
        self.current = replace(self.current,state='playing')
        await self.tick()
        self.c.post.assert_any_call('membership', {'kind':'unknown'})
        self.search.assert_not_called()

    async def test_best_fingerprint_is_after_sixth_result(self):
        self.current = replace(self.current,state='playing')
        self.c.post = Mock()
        candidates = [replace(self.song,source_id=str(n)) for n in range(9)]
        self.c.cache.cached.side_effect = lambda song: {'path':song.source_id,'cache_key':'ok'}
        self.c.sample = AsyncMock(return_value=[1])
        self.c.fingerprints = Mock(sample_position=12,sample_start=100)
        self.c.align = AsyncMock(side_effect=lambda ref,stream: Mock(
            score=0.99 if stream['path']=='7' else 0.89,candidate_start=17))
        self.c.take_over = AsyncMock()
        await self.c.rank_candidates(self.current,candidates)
        self.assertEqual(self.c.align.await_count,9)
        self.c.sample.assert_awaited_once()
        self.c.take_over.assert_awaited_once()
        self.assertEqual(self.c.take_over.await_args.args[1],candidates[7])
        self.assertEqual(self.c.take_over.await_args.args[3:5],(5,0.99))

    async def test_only_search_metadata_keeps_original_playing(self):
        self.current = replace(self.current,state='playing')
        self.c.cache.cached.return_value = None
        self.c.resolve_candidate = AsyncMock(side_effect=RuntimeError('no source'))
        self.c.sample = AsyncMock()
        await self.c.rank_candidates(self.current,[self.song]*30)
        self.assertIn('可用音轨 0 条', self.c.current_status)
        self.c.sample.assert_not_called()
        self.c.cloud.control.assert_not_called()
        self.c.engine.call.assert_not_called()

    async def test_other_player_auto_replaces_with_direct_bilibili_audio(self):
        self.current = Track('QQMusic.exe', '测试曲', '作者', '专辑', 'playing', 180, 37,
                             False, True, True, True, True, True)
        self.c.post = Mock()
        self.c.cache.cached.return_value = None
        self.c.catalog.song.reset_mock()
        candidate = Song('BV1xx411c7mD', '在录音棚听 测试曲 作者', '音乐UP主', 181)
        self.search.return_value = ([candidate], 0)
        direct = {'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True,
                  'duration': 181, 'title': candidate.title, 'author': candidate.author}
        self.c.resolve_candidate = AsyncMock(return_value=direct)
        async def pause(*args):
            self.current = replace(self.current, state='paused', position=37, can_play=True)
            return True
        track = self.current
        self.c.cloud.control.side_effect = pause
        await self.tick()
        self.c.catalog.song.assert_not_called()
        self.c.cloud.control.assert_awaited_once_with(track, 'pause', {'playing'})
        self.assertEqual(self.c.engine.call.await_args.kwargs['url'], direct['audioUrl'])
        self.assertEqual(self.c.engine.call.await_args.kwargs['offset'], 37)
        self.assertTrue(self.c.owned)
        self.assertTrue(self.c.current_status.startswith('Sumi 正在播放'))
        self.c.cache.prepare.assert_not_called()

    async def test_other_player_without_position_starts_at_zero(self):
        self.current = Track('QQMusic.exe', '测试曲', '作者', '专辑', 'playing', 180, None,
                             False, True, True, True, True, True)
        self.c.post = Mock()
        self.c.cache.cached.return_value = None
        candidate = Song('BV1xx411c7mD', '测试曲 作者', '作者', 180)
        self.search.return_value = ([candidate], 0)
        self.c.resolve_candidate = AsyncMock(return_value={
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True, 'duration': 180})
        async def pause(*args):
            self.current = replace(self.current, state='paused', position=None)
            return True
        self.c.cloud.control.side_effect = pause
        await self.tick()
        self.assertEqual(self.c.engine.call.await_args.kwargs['offset'], 0)
        self.assertTrue(self.c.owned)

    async def test_other_player_rejects_unrelated_metadata(self):
        self.current = Track('QQMusic.exe', '测试曲', '作者', '专辑', 'playing', 180, 37,
                             False, True, True, True, True, True)
        self.c.post = Mock()
        self.c.cache.cached.return_value = None
        self.search.return_value = ([Song('BV1xx411c7mD', '完全不同的歌', '别人', 180)], 0)
        self.c.resolve_candidate = AsyncMock(return_value={
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True, 'duration': 180})
        await self.tick()
        self.assertIsNone(self.c.owned)
        self.c.cloud.control.assert_not_called()
        self.c.engine.call.assert_not_called()
        self.assertIn('没有元数据匹配', self.c.current_status)

    async def test_bilibili_shortlist_limits_lookup_and_keeps_ui_labels(self):
        from providers import Bilibili
        from unittest.mock import PropertyMock
        self.current = replace(self.current, state='playing')
        self.c.post = Mock()
        self.c.cache.cached.return_value = None
        songs = [Song(f'BV1xx411c7m{chr(48 + n)}', f'测试曲 作者 版本{n} 花絮', f'UP{n}', 180 + n)
                 for n in range(8)]
        provider = Bilibili(Mock())
        provider.search = AsyncMock(return_value=(songs, 0))
        self.c.sources = Mock()
        self.c.sources.preferred = provider
        local = Mock()
        local.search = AsyncMock(return_value=([], 0))
        self.c.sources.get.return_value = local
        self.c.resolve_candidate = AsyncMock(side_effect=lambda song: {
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True,
            'duration': int(song.duration), 'title': song.title})
        self.c.sample = AsyncMock(return_value=[1])
        self.c.fingerprints = Mock(sample_start=100, sample_position=12)
        async def align(ref, stream):
            return Mock(score=0.95 if stream['title'] == songs[3].title else 0.5,
                        candidate_start=17)
        self.c.align = align
        self.c.take_over = AsyncMock()
        await self.c.lookup(self.current)
        self.assertEqual(self.c.resolve_candidate.await_count, 5)
        self.assertEqual(len(self.c.candidates), 8)
        self.assertEqual(self.c.take_over.await_args.args[1], songs[3])
        self.assertEqual(len(self.c.post.call_args_list[-2].args[1]), 8)

    async def test_rank_rule_picks_highest_play_among_close_fingerprint_matches(self):
        self.current = replace(self.current, state='playing')
        self.c.post = Mock()
        candidates = [
            Song(f'BV1xx411c7m{chr(65 + index)}', '测试曲 作者', f'UP{index}', 180, play=play)
            for index, play in enumerate((120, 90000, 8000000))
        ]
        self.c.cache.cached.return_value = None
        self.c.resolve_candidate = AsyncMock(side_effect=lambda song: {
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True,
            'duration': 180, 'title': song.title, 'play': song.play})
        self.c.sample = AsyncMock(return_value=[1])
        self.c.fingerprints = Mock(sample_start=100, sample_position=12)

        async def align(ref, stream):
            score = {120: 0.995, 90000: 0.97, 8000000: 0.90}[stream['play']]
            return Mock(score=score, candidate_start=17)

        self.c.align = align
        self.c.take_over = AsyncMock()
        expected = {'balanced': candidates[1], 'match': candidates[0], 'popular': candidates[2]}
        for rule, candidate in expected.items():
            self.c.rank_rule = rule
            self.c.take_over.reset_mock()
            await self.c.rank_candidates(self.current, candidates)
            self.assertEqual(self.c.take_over.await_args.args[1], candidate, rule)

    async def test_duration_rule_prefers_closest_duration(self):
        self.current = replace(self.current, state='playing')
        self.c.post = Mock()
        low = Song('BV1xx411c7mD', '测试曲 作者', 'UP1', 180, play=10)
        high = Song('BV1xx411c7mE', '测试曲 作者', 'UP2', 181, play=5000000)
        self.c.cache.cached.return_value = None
        self.c.resolve_candidate = AsyncMock(side_effect=lambda song: {
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True, 'duration': song.duration})
        self.c.sample = AsyncMock(return_value=[1])
        self.c.fingerprints = Mock(sample_start=100, sample_position=12)
        self.c.align = AsyncMock(side_effect=lambda ref, stream: Mock(
            score=0.99 if stream['duration'] == 180 else 0.98, candidate_start=17))
        self.c.take_over = AsyncMock()
        self.c.rank_rule = 'balanced'
        await self.c.rank_candidates(self.current, [low, high])
        self.assertEqual(self.c.take_over.await_args.args[1], high)
        self.c.take_over.reset_mock()
        self.c.rank_rule = 'duration'
        await self.c.rank_candidates(self.current, [low, high])
        self.assertEqual(self.c.take_over.await_args.args[1], low)

    async def test_other_player_uses_selected_rule_without_fingerprint(self):
        self.current = Track('QQMusic.exe', '测试曲', '作者', '专辑', 'playing', 180, 37,
                             False, True, True, True, True, True)
        self.c.post = Mock()
        low = Song('BV1xx411c7mD', '测试曲 作者', 'UP1', 180, play=10)
        high = Song('BV1xx411c7mE', '测试曲 作者', 'UP2', 181, play=5000000)
        self.c.cache.cached.side_effect = lambda song: {
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True,
            'duration': song.duration, 'cache_key': 'ready'}
        self.c.take_over = AsyncMock()
        await self.c.rank_candidates(self.current, [low, high])
        self.assertEqual(self.c.take_over.await_args.args[1], high)
        self.c.take_over.reset_mock()
        self.c.rank_rule = 'match'
        await self.c.rank_candidates(self.current, [low, high])
        self.assertEqual(self.c.take_over.await_args.args[1], low)

    async def test_popular_rule_shortlists_and_relays_highest_play_match(self):
        track = replace(self.current, state='playing', position=12)
        candidates = [
            Song(f'BV1xx411c7m{chr(65 + index)}', f'测试曲 作者 版本{index}', f'UP{index}',
                 180 + index, play=play)
            for index, play in enumerate((10, 20, 30, 40, 50, 999999))
        ]
        self.c.rank_rule = 'popular'
        self.assertIn(5, self.c.shortlist(track, candidates))
        matched = [candidates[0], candidates[5]]
        self.c.take_over = AsyncMock()
        self.c.cache.cached.side_effect = lambda song: {'cache_key': 'ready', 'duration': song.duration}
        await self.c.play_related(track, matched)
        self.assertEqual(self.c.take_over.await_args.args[1], candidates[5])

    async def test_related_search_results_follow_selected_rule(self):
        track = replace(self.current, state='playing', position=12)
        low = Song('BV1xx411c7mD', '测试曲 作者', 'UP1', 180, play=10)
        high = Song('BV1xx411c7mE', '测试曲 作者', 'UP2', 181, play=5000000)
        unrelated = Song('BV1xx411c7mF', '别的歌', 'UP3', 180, play=9000000)
        self.assertEqual(self.c.ranked_candidates(track, [low, high, unrelated]),
                         [high, low, unrelated])
        self.c.rank_rule = 'match'
        self.assertEqual(self.c.ranked_candidates(track, [low, high]),
                         [low, high])
        self.c.rank_rule = 'popular'
        self.assertEqual(self.c.ranked_candidates(None, [low, high, unrelated]),
                         [unrelated, high, low])

    async def test_preferred_uploader_is_prioritized_for_fingerprint_and_falls_back(self):
        self.current = replace(self.current, state='playing')
        self.c.post = Mock()
        preferred = Song('BV1xx411c7mD', '测试曲 作者', '优先UP', 180, play=100)
        popular = Song('BV1xx411c7mE', '测试曲 作者', '其他UP', 180, play=5000000)
        self.c.preferred_uploaders = ['优先UP']
        self.c.cache.cached.return_value = None
        self.c.resolve_candidate = AsyncMock(side_effect=lambda song: {
            'audioUrl': 'https://cn-ls.bilivideo.com/a.m4s', 'direct': True, 'duration': 180,
            'title': song.title, 'author': song.author, 'play': song.play})
        self.c.sample = AsyncMock(return_value=[1])
        self.c.fingerprints = Mock(sample_start=100, sample_position=12)
        self.prefer_fails = False

        async def align(ref, stream):
            if stream['author'] == '优先UP' and self.prefer_fails:
                return None
            return Mock(score=0.80 if stream['author'] == '优先UP' else 0.999, candidate_start=17)

        self.c.align = align
        self.c.take_over = AsyncMock()
        await self.c.rank_candidates(self.current, [popular, preferred])
        self.assertEqual(self.c.take_over.await_args.args[1], preferred)
        self.c.take_over.reset_mock()
        self.prefer_fails = True
        await self.c.rank_candidates(self.current, [popular, preferred])
        self.assertEqual(self.c.take_over.await_args.args[1], popular)

    def test_search_results_always_prioritize_preferred_uploaders(self):
        from desktop_service import order_search_results
        popular = Song('BV1xx411c7mD', '测试曲 作者', '其他UP', 180, play=5000000)
        preferred_low = Song('BV1xx411c7mE', '测试曲 作者', '优先UP', 180, play=10)
        other = Song('BV1xx411c7mF', '另一首', '其他UP2', 180, play=100)
        self.assertEqual(order_search_results([popular, preferred_low, other], ['优先UP']),
                         [preferred_low, popular, other])

        class Follow:
            def ranked_candidates(self, upstream, songs):
                return [songs[2], songs[0], songs[1]]

        self.assertEqual(order_search_results([popular, preferred_low, other], ['优先UP'],
                                              follow=Follow(), upstream=None),
                         [preferred_low, other, popular])
        self.assertEqual(order_search_results([popular, preferred_low, other], [], 'popular',
                                              follow=Follow(), upstream=None),
                         [other, popular, preferred_low])
        preferred_high = Song('BV1xx411c7mG', '测试曲 作者', '优先UP', 180, play=30)
        self.assertEqual(order_search_results([popular, preferred_low, preferred_high, other],
                                              ['优先UP'], 'popular'),
                         [preferred_high, preferred_low, popular, other])

    def test_preferred_uploader_shortlist_and_result_ordering(self):
        track = replace(self.current, state='playing', position=12)
        others = [Song(f'BV1xx411c7m{chr(48 + index)}', f'测试曲 作者 版本{index}', f'其他UP{index}',
                       180 + index, play=1000 + index) for index in range(6)]
        preferred = Song('BV1xx411c7mZ', '测试曲 作者', '优先 UP 主', 186, play=0)
        self.c.preferred_uploaders = ['优先_UP主']
        candidates = others + [preferred]
        self.assertEqual(self.c.shortlist(track, candidates)[0], len(candidates) - 1)
        self.assertIs(self.c.ranked_candidates(track, candidates)[0], preferred)
        self.c.rank_rule = 'popular'
        self.assertIs(self.c.ranked_candidates(None, candidates)[0], preferred)

    def test_preferred_uploader_wins_compatible_selection(self):
        track = replace(self.current, state='playing', position=12)
        preferred = Song('BV1xx411c7mD', '测试曲 作者', '优先UP', 190, play=0)
        popular = Song('BV1xx411c7mE', '测试曲 作者', '其他UP', 180, play=5000000)
        options = [(0, popular, {'duration': 180}), (1, preferred, {'duration': 190})]
        self.c.preferred_uploaders = ['优先UP']
        self.assertIs(self.c.pick_compatible(track, options)[1], preferred)
        self.c.preferred_uploaders = []
        self.assertIs(self.c.pick_compatible(track, options)[1], popular)

    async def test_preferred_uploader_setting_persists_and_retries(self):
        import pathlib
        import tempfile
        from desktop_service import DesktopService, normalize_uploaders
        legacy = [{'mid': '', 'name': 'UP甲'}, {'mid': '', 'name': 'up乙'}]
        self.assertEqual(normalize_uploaders('UP甲, up乙\nUP甲，UP丙'),
                         [*legacy, {'mid': '', 'name': 'UP丙'}])
        self.assertEqual(normalize_uploaders(['UP甲', 'up甲', ' UP乙 ']),
                         [{'mid': '', 'name': 'UP甲'}, {'mid': '', 'name': 'UP乙'}])
        self.assertEqual(normalize_uploaders(''), [])
        service = object.__new__(DesktopService)
        service.library = Mock()
        service.player = Mock()
        service.player.preferred_uploaders = []
        service.player.follow = Mock()
        service.player.follow.owned = False
        service.player.follow.action = AsyncMock()
        service.event = Mock()
        with tempfile.TemporaryDirectory() as folder:
            service.uploader_setting = pathlib.Path(folder) / 'preferred-uploaders.txt'
            await service.dispatch({'action': 'preferredUploaders', 'value': 'UP甲\nup乙，UP甲'})
            self.assertEqual(service.uploader_setting.read_text(encoding='utf8'), 'UP甲\nup乙')
        self.assertEqual(service.player.preferred_uploaders, legacy)
        self.assertEqual(service.player.follow.preferred_uploaders, legacy)
        service.event.assert_called_once_with('preferredUploaders', legacy)
        service.player.follow.action.assert_awaited_once_with('retry')

    async def test_direct_stream_alignment_uses_remote_audio(self):
        self.c.fingerprints = Mock()
        self.c.fingerprints.remote_audio = AsyncMock(return_value=[1, 2, 3])
        with patch('controller.asyncio.to_thread', new=AsyncMock(return_value='match')) as compare:
            result = await self.c.align([1], {'direct': True, 'audioUrl': 'https://cn.bilivideo.com/a.m4s'})
        self.assertEqual(result, 'match')
        self.c.fingerprints.remote_audio.assert_awaited_once_with('https://cn.bilivideo.com/a.m4s')
        compare.assert_awaited_once()

