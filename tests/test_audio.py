"""Audio model, request identity and mutation tests with simulated objects."""

import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'common/local/share/hyprixe/audio'), str(ROOT / 'common/locale')]
from audio_model import (balanced_volume, card_entry, Choice, Endpoint, INTERNAL_METER, scaled_volume,
                         snapshot, State, stereo_balance, stream, target_for, volume_percent)

try:
    import pulsectl
except ImportError:
    pulsectl = None


def audio_object(index, name, **values):
    kwargs = dict(index=index, name=name, description=name, volume=SimpleNamespace(values=[.6, .3]),
                  channel_list=['front-left', 'front-right'], state='running', card=4,
                  mute=False, monitor_of_sink=2**32 - 1, sample_spec=SimpleNamespace(rate=48000),
                  port_active=None, port_list=(), proplist={'object.serial': str(index + 123)})
    kwargs.update(values)
    return SimpleNamespace(**kwargs)


class ModelTests(unittest.TestCase):
    def test_scaling_preserves_balance_and_caps_each_channel(self):
        self.assertEqual(scaled_volume((.6, .3), 165, False), [1, .5])
        self.assertEqual(scaled_volume((.6, .3), 165, True), [1.5, .75])
        self.assertEqual(scaled_volume((0, 0), 35, False), [.35, .35])
        self.assertEqual(scaled_volume((.4,), -5, True), [0])
        for value in (float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                scaled_volume((.4,), value, False)
        self.assertEqual(volume_percent((.5, 1.25)), 125)

    def test_balance_is_bound_to_the_channel_map(self):
        channels = ('front-right', 'front-left')
        self.assertEqual(stereo_balance((.8, .4), channels), .5)
        self.assertEqual(balanced_volume((.8, .4), channels, -.5, False), [.4, .8])
        self.assertIsNone(stereo_balance((.5,), ('mono',)))
        with self.assertRaises(ValueError):
            balanced_volume((.5,), ('mono',), .2, False)

    def test_devices_monitors_and_streams(self):
        sink, mic = audio_object(1, 'Studio speakers'), audio_object(2, 'USB mic')
        monitor = audio_object(3, 'Studio monitor', monitor_of_sink=1)
        common = dict(
            client=54, sink=1, corked=False,
            proplist={'application.id': 'example.Demo', 'application.name': 'Demo & Tools',
                      'application.icon_name': 'example.Demo'})
        playback = [audio_object(4, 'Music', **common), audio_object(5, 'Notifications', **common)]
        recording = [audio_object(6, 'Voice', client=11, source=2, corked=False, proplist={'application.name': 'Calls'}),
                     audio_object(7, 'peak detect', client=12, source=2, corked=False,
                                  proplist={'application.id': INTERNAL_METER})]
        pulse = Mock()
        pulse.server_info.return_value = SimpleNamespace(default_sink_name=sink.name, default_source_name=mic.name)
        pulse.sink_list.return_value, pulse.source_list.return_value = [sink], [mic, monitor]
        pulse.sink_input_list.return_value, pulse.source_output_list.return_value = playback, recording
        pulse.card_list.return_value = []
        state = snapshot(pulse, 7)
        self.assertEqual(state.epoch, 7)
        self.assertEqual(state.default('output').name, sink.name)
        self.assertEqual(state.default('input').name, mic.name)
        self.assertEqual([device.name for device in state.inputs], ['USB mic'])
        self.assertEqual(len(state.streams), 3)
        self.assertEqual(len({item.group for item in state.streams if item.direction == 'output'}), 1)
        self.assertIsNone(stream('source_output', recording[-1]))
        self.assertIsNone(State('unavailable').default('output'))

    def test_hardware_profiles_are_server_supplied(self):
        active = SimpleNamespace(name='a2dp-sink-ldac', description='A2DP LDAC', available=1)
        unavailable = SimpleNamespace(name='headset-head-unit-msbc', description='HFP mSBC', available=0)
        server = audio_object(4, 'bluez_card.example', profile_list=(active, unavailable), profile_active=active)
        card = card_entry(server)
        self.assertTrue(card.bluetooth)
        self.assertEqual(card.profile, active.name)
        self.assertEqual(card.profiles, (Choice(active.name, active.description),
                                         Choice(unavailable.name, unavailable.description, False)))

    @unittest.skipUnless(getattr(os, 'geteuid', lambda: -1)() == 0, 'root guard needs root')
    def test_graphical_and_media_root_guard(self):
        command = ROOT / 'common/local/bin/hyprixe-audio'
        for options in ([], ['--media-action', 'raise']):
            result = subprocess.run([sys.executable, command, *options], env=dict(os.environ, LC_ALL='C'),
                                    capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'must be run by the session user', result.stderr)

    def test_keyboard_actions_keep_existing_wpctl_commands(self):
        from runpy import run_path
        keys = run_path(str(ROOT / 'common/local/bin/hyprixe-audio'))['MEDIA_KEYS']
        self.assertEqual(keys['raise'], ('set-volume', '-l', '1', '@DEFAULT_AUDIO_SINK@', '5%+'))
        self.assertEqual(keys['lower'], ('set-volume', '@DEFAULT_AUDIO_SINK@', '5%-'))
        self.assertEqual(keys['mute'], ('set-mute', '@DEFAULT_AUDIO_SINK@', 'toggle'))
        self.assertEqual(keys['mic-mute'], ('set-mute', '@DEFAULT_AUDIO_SOURCE@', 'toggle'))


@unittest.skipUnless(pulsectl, 'libpulse and pulsectl required')
class MutationTests(unittest.TestCase):
    def setUp(self):
        from audio_backend import Request, mutate
        self.Request, self.mutate = Request, mutate
        self.sink, self.mic = audio_object(1, 'Speakers'), audio_object(2, 'Microphone')
        self.playback = audio_object(3, 'Playback', client=99, sink=1)
        self.capture = audio_object(4, 'Capture', client=90, source=2)
        self.pulse = Mock()
        self.pulse.sink_info.return_value = self.sink
        self.pulse.source_info.return_value = self.mic
        self.pulse.sink_input_info.return_value = self.playback
        self.pulse.source_output_info.return_value = self.capture

    def change(self, kind, obj, action, value=None, amplified=False):
        target = target_for(kind, obj)
        self.mutate(self.pulse, target, self.Request(1, action, (target,), value, amplified))

    def test_device_mutations_and_playback_and_capture_routing(self):
        self.change('sink', self.sink, 'volume', 150, True)
        self.assertEqual(self.pulse.volume_set.call_args.args[1].values, [1.5, .75])
        self.change('source', self.mic, 'mute', True)
        self.pulse.mute.assert_called_once_with(self.mic, True)
        self.change('source', self.mic, 'default')
        self.pulse.default_set.assert_called_once_with(self.mic)
        self.change('sink_input', self.playback, 'route', target_for('sink', self.sink))
        self.pulse.sink_input_move.assert_called_once_with(3, 1)
        self.change('source_output', self.capture, 'route', target_for('source', self.mic))
        self.pulse.source_output_move.assert_called_once_with(4, 2)

    def test_port_and_bluetooth_profile_require_current_availability(self):
        inactive = SimpleNamespace(name='headphones', available='no')
        connected = SimpleNamespace(name='speaker', available='unknown')
        self.sink.port_list = (inactive, connected)
        with self.assertRaises(pulsectl.PulseIndexError):
            self.change('sink', self.sink, 'port', inactive.name)
        self.change('sink', self.sink, 'port', connected.name)
        self.pulse.port_set.assert_called_once_with(self.sink, connected)
        profile = SimpleNamespace(name='server-supplied-hfp', available=True)
        device = audio_object(5, 'bluez_card.testing', profile_list=(profile,))
        self.pulse.card_info.return_value = device
        self.change('card', device, 'profile', profile.name)
        self.pulse.card_profile_set.assert_called_once_with(device, profile)

    def test_reused_stream_index_and_wrong_direction_are_safe(self):
        target = target_for('sink_input', self.playback)
        self.pulse.sink_input_info.return_value = audio_object(3, 'Replacement', proplist={'object.serial': 'shared-new'})
        with self.assertRaises(pulsectl.PulseIndexError):
            self.mutate(self.pulse, target, self.Request(1, 'mute', (target,), True))
        self.pulse.mute.assert_not_called()
        with self.assertRaises(ValueError):
            self.change('source_output', self.capture, 'route', target_for('sink', self.sink))

    def test_speaker_tone_uses_only_the_requested_channel(self):
        from audio_streams import test_tone
        for side, slot in (('left', 0), ('right', 1)):
            data = list(struct.iter_unpack('<hh', test_tone(side)))
            self.assertGreater(max(abs(frame[slot]) for frame in data), 0)
            self.assertEqual({frame[1-slot] for frame in data}, {0})
