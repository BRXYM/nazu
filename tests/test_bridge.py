from dataclasses import replace
import asyncio
import random
import unittest
from unittest.mock import AsyncMock, patch, Mock

from controller import Controller
from fingerprint import FRAME_SECONDS, compare
from library import Song
from netease import Track


class FingerprintTests(unittest.TestCase):
    def test_aligns_shifted_recording_and_rejects_unrelated_audio(self):
        random_bits = random.Random(23)
        track = [random_bits.getrandbits(32) for _ in range(400)]
        unrelated = [random_bits.getrandbits(32) for _ in track]
        reference = [frame ^ 3 for frame in track[24:120]]
        match = compare(reference, track)
        self.assertIsNotNone(match)
        self.assertAlmostEqual(match.candidate_start, 24 * FRAME_SECONDS)
        self.assertIsNone(compare(reference, unrelated))
        self.assertIsNone(compare([0] * 150, track))
        self.assertIsNone(compare(track[:45], track))


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bridge = Controller(lambda *args: None)
        self.track = Track('cloudmusic.exe', 'Title', 'Artist', '', 'playing', 180, 42.5)
        self.current = self.track
        self.ops = []
        self.bridge.cloud.current = AsyncMock(side_effect=lambda: self.current)
        self.bridge.cloud.control = AsyncMock(side_effect=self.control)
        self.bridge.engine.address = 'http://127.0.0.1'
        self.bridge.engine.call = AsyncMock(side_effect=self.engine_play)
        self.bridge.stop_engine = AsyncMock()
        self.candidate = Song('BV1xx411c7mD', 'Title', 'Uploader', 180)

    async def control(self, track, action, states):
        self.ops.append(action)
        if action == 'pause':
            self.current = replace(track, state='paused')
        elif action == 'play':
            self.current = replace(track, state='playing')
        elif action == 'next':
            self.current = replace(track, title='Next', state='playing')
        return True

    async def engine_play(self, command, **kwargs):
        self.assertEqual(self.current.state, 'paused')
        self.ops.append('engine:' + command)
        return 'playing'

    async def take_over(self):
        await self.bridge.take_over(self.track, self.candidate, {'id': 'test'}, 0, 0.95, manual=False)

    async def test_confirmed_pause_precedes_engine_and_advance_returns_to_queue(self):
        await self.take_over()
        self.assertEqual(self.ops, ['pause', 'engine:play'])
        self.assertIsNotNone(self.bridge.owned)
        self.assertEqual(self.bridge.engine.call.await_args.kwargs['offset'], 42.5)
        await self.bridge.advance()
        self.assertEqual(self.ops[-1], 'next')
        self.assertEqual(self.current.title, 'Next')
        self.assertIsNone(self.bridge.owned)
        self.bridge.stop_engine.assert_awaited_once()

    async def test_playback_failure_restores_netease(self):
        self.bridge.engine.call.side_effect = RuntimeError('Sumi unavailable')
        with self.assertRaisesRegex(RuntimeError, 'unavailable'):
            await self.take_over()
        self.assertEqual(self.ops, ['pause', 'play'])
        self.assertIsNone(self.bridge.owned)

    async def test_stale_track_produces_no_playback_actions(self):
        self.current = replace(self.track, title='Other')
        await self.take_over()
        self.assertEqual(self.ops, [])
        self.bridge.engine.call.assert_not_called()

    async def test_structured_engine_end_event_returns_to_netease(self):
        await self.take_over()
        self.bridge.engine.child = type('Running', (), {'poll': lambda _: None})()
        self.bridge.engine.call = AsyncMock(return_value={'state': 'ended', 'duration': 180, 'position': 180})
        await self.bridge.update_handoff(self.current)
        self.assertEqual(self.ops[-1], 'next')
        self.assertIsNone(self.bridge.owned)

    async def test_signed_offset_uses_latest_paused_position(self):
        self.current = replace(self.track, position=96)
        async def pause(*args):
            self.current = replace(self.current, state='paused', position=96.25)
            return True
        self.bridge.cloud.control.side_effect = pause
        await self.bridge.take_over(self.track, self.candidate, {}, -2, None, manual=False)
        self.assertEqual(self.bridge.engine.call.await_args.kwargs['offset'], 94.25)

    async def test_unknown_timeline_locates_late_segment_and_includes_processing_time(self):
        self.track = self.current = replace(self.track, duration=0, position=None)
        rng = random.Random(42)
        frames = [rng.getrandbits(32) for _ in range(1900)]
        self.bridge.fingerprints = Mock(sample_start=100, sample_position=None)
        self.bridge.fingerprints.rendered = AsyncMock(return_value=frames[1100:1190])
        self.bridge.fingerprints.file = AsyncMock(return_value=frames)
        with patch('controller.time') as clock:
            clock.monotonic.return_value = 116
            await self.bridge.take_over(self.track, self.candidate, {'path': 'sample'}, 3, None, manual=False)
        self.bridge.fingerprints.file.assert_awaited_once_with('sample', 0)
        self.assertAlmostEqual(self.bridge.engine.call.await_args.kwargs['offset'], 1100 * FRAME_SECONDS + 16)

    async def test_unavailable_position_never_restarts_song(self):
        self.track = self.current = replace(self.track, duration=0, position=None)
        self.bridge.fingerprints = AsyncMock()
        self.bridge.fingerprints.rendered.return_value = []
        with self.assertRaises(RuntimeError):
            await self.take_over()
        self.assertEqual(self.ops, [])

    async def test_relay_without_timeline_and_one_next_even_if_called_twice(self):
        self.track = self.current = self.bridge.track = replace(self.track, position=None)
        self.bridge.cache = Mock()
        self.bridge.cache.cached.return_value = {'cache_key':'prepared', 'duration':180}
        self.bridge.auto_replace = False
        song = replace(self.candidate,author='Artist')
        await self.bridge.relay_results(self.track, [song])
        self.assertEqual(self.ops,['pause','engine:play'])
        self.assertEqual(self.bridge.engine.call.await_args.kwargs['offset'],0)
        self.bridge.cache.save.assert_not_called()
        await asyncio.gather(self.bridge.advance(),self.bridge.advance())
        self.assertEqual(self.ops,['pause','engine:play','next'])

    async def test_relay_unrelated_and_missing_results_leave_source_alone(self):
        self.bridge.track = self.track
        self.bridge.cache = Mock()
        self.bridge.cache.cached.return_value = None
        self.bridge.resolve_candidate = AsyncMock(side_effect=RuntimeError('no media'))
        await self.bridge.relay_results(self.track, [self.candidate])
        self.bridge.resolve_candidate.assert_not_called()
        await self.bridge.relay_results(self.track, [replace(self.candidate,author='Artist')])
        self.bridge.resolve_candidate.assert_awaited_once()
        self.assertEqual(self.ops,[])

    async def test_relay_preserves_real_position_and_recovers_on_failure(self):
        self.bridge.track = self.track
        self.bridge.cache = Mock()
        self.bridge.cache.cached.return_value = {'cache_key':'ready', 'duration':180}
        self.bridge.engine.call.side_effect = RuntimeError('failed')
        await self.bridge.relay_results(self.track, [replace(self.candidate,author='Artist')])
        self.assertEqual(self.bridge.engine.call.await_args.kwargs['offset'],42.5)
        self.assertEqual(self.ops,['pause','play'])
        self.assertIsNone(self.bridge.owned)
