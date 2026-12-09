#!/usr/bin/env python3
"""Exercise the audio client against disposable PipeWire and WirePlumber processes."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe/audio'))
TEST_MICROPHONE = 'hyprixe_test_mic'


def wait(predicate, description, timeout=7):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.025)
    raise AssertionError(description)


class PipeWireLab:
    def __init__(self):
        self.stack = ExitStack()
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='hyprixe-audio-')))
        for directory in ('run', 'conf', 'data', 'cache', 'state'):
            (self.root / directory).mkdir(mode=0o700)
        self.env = dict(os.environ, XDG_RUNTIME_DIR=str(self.root / 'run'),
                        PIPEWIRE_RUNTIME_DIR=str(self.root / 'run'),
                        PULSE_RUNTIME_PATH=str(self.root / 'run/pulse'),
                        PULSE_SERVER=f'unix:{self.root}/run/pulse/native',
                        XDG_CONFIG_HOME=str(self.root / 'conf'), XDG_DATA_HOME=str(self.root / 'data'),
                        XDG_CACHE_HOME=str(self.root / 'cache'), XDG_STATE_HOME=str(self.root / 'state'),
                        HOME=str(self.root))
        self.env.pop('PIPEWIRE_REMOTE', None)
        self.processes = {}

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        if kind:
            for path in self.root.glob('*.log'):
                print(f'{path.name}\n{path.read_text(errors="replace")[-2000:]}', file=sys.stderr)
        self.stack.close()

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)

    def launch(self, argv, **kwargs):
        process = subprocess.Popen(argv, env=self.env, **kwargs)
        self.stack.callback(self.stop, process)
        return process

    def daemon(self, name):
        log = self.stack.enter_context((self.root / f'{name}.log').open('ab'))
        self.processes[name] = self.launch([name], stdout=log, stderr=log)
        return self.processes[name]

    def start(self):
        self.daemon('pipewire')
        wait(lambda: (self.root / 'run/pipewire-0').is_socket(), 'PipeWire socket did not appear')
        self.daemon('wireplumber')
        self.start_pulse()

    def start_pulse(self):
        self.daemon('pipewire-pulse')
        wait(lambda: self.command('info', check=False).returncode == 0, 'pipewire-pulse did not answer')

    def start_test_microphone(self):
        config = Path(self.env['XDG_CONFIG_HOME']) / 'pipewire/pipewire.conf.d'
        if configured := self.env.get('PIPEWIRE_CONFIG_DIR'):
            shutil.copytree(configured, config.parent)
            self.env['PIPEWIRE_CONFIG_DIR'] = str(config.parent)
        config.mkdir(parents=True, exist_ok=True)
        (config / '10-test-microphone.conf').write_text(f'''
context.spa-libs = {{ audiotestsrc = audiotestsrc/libspa-audiotestsrc }}
context.objects = [
    {{ factory = adapter args = {{
        factory.name = audiotestsrc
        node.name = {TEST_MICROPHONE}
        media.class = Audio/Source
        audio.position = [ MONO ]
    }} }}
]
''')
        self.start()

    def command(self, *args, check=True):
        return subprocess.run(['pactl', *args], env=self.env, capture_output=True, text=True,
                              check=check, timeout=5)

    def sink(self, name):
        return self.command('load-module', 'module-null-sink', f'sink_name={name}',
                            f'sink_properties=device.description={name}').stdout.strip()

    def source(self, name, monitor):
        return self.command('load-module', 'module-remap-source', f'source_name={name}',
                            f'master={monitor}').stdout.strip()


def exercise(lab):
    from audio_backend import AudioBackend, Request

    states, reports = [], []
    backend = AudioBackend(lambda callback, *args: callback(*args), states.append,
                           lambda request, error: reports.append((request, error)), lambda *_: None)
    with patch.dict(os.environ, PULSE_SERVER=lab.env['PULSE_SERVER']):
        backend.start()
        try:
            wait(lambda: states and states[-1].status == 'unavailable', 'Missing server was not reported')
            lab.start()
            wait(lambda: states[-1].status == 'ready', 'Audio service did not reconnect')
            lab.sink('hyprixe_first')
            second = lab.sink('hyprixe_second')
            lab.source('hyprixe_mic_one', 'hyprixe_first.monitor')
            lab.source('hyprixe_mic_two', 'hyprixe_second.monitor')
            wait(lambda: len(states[-1].outputs) == len(states[-1].inputs) == 2, 'Virtual devices did not appear')

            def device(name, direction='output'):
                items = states[-1].outputs if direction == 'output' else states[-1].inputs
                return next(item for item in items if item.name == name)

            def send(kind, targets, value=None, amplified=False, error=None):
                request = Request(states[-1].epoch, kind, targets, value, amplified)
                start = len(reports)
                backend.submit(request)
                wait(lambda: len(reports) > start, f'{kind} did not complete')
                assert reports[-1] == (request, error), reports[-1]

            def change(kind, item, value=None, amplified=False, error=None):
                send(kind, (item.target,), value, amplified, error)

            sink = device('hyprixe_first')
            mic = device('hyprixe_mic_one', 'input')
            # A null node can defer control changes until its first stream runs.
            with open('/dev/zero', 'rb') as silence:
                lab.launch(['pacat', '--playback', '--raw', f'--device={sink.name}', '--stream-name=Keepalive'],
                           stdin=silence, stderr=subprocess.DEVNULL)
            lab.launch(['pacat', '--record', '--raw', f'--device={mic.name}'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wait(lambda: any(item.name == 'Keepalive' and item.device == sink.target.index and item.active
                             for item in states[-1].streams), 'Virtual playback did not start')
            other_sink = device('hyprixe_second')
            other_mic = device('hyprixe_mic_two', 'input')
            change('default', other_sink)
            change('default', other_mic)
            wait(lambda: states[-1].default_output == other_sink.name and states[-1].default_input == other_mic.name,
                 'Defaults did not change to the second device')
            change('default', sink)
            change('default', mic)
            wait(lambda: states[-1].default_output == sink.name and states[-1].default_input == mic.name,
                 'Defaults did not change')
            change('volume', sink, 135, True)
            wait(lambda: max(device(sink.name).volumes) > 1.3, 'Amplified volume did not apply')
            change('volume', sink, 160, True)
            wait(lambda: abs(max(device(sink.name).volumes) - 1.5) < .02, 'Amplified volume cap not respected')
            change('volume', sink, 135)
            wait(lambda: abs(max(device(sink.name).volumes) - 1) < .02, 'Normal volume cap not respected')
            lab.command('set-sink-volume', sink.name, '67%')
            wait(lambda: abs(max(device(sink.name).volumes) - .67) < .02, 'External volume change did not arrive')
            change('balance', sink, .25)
            wait(lambda: device(sink.name).volumes[0] < device(sink.name).volumes[1], 'Stereo balance did not apply')
            for flag in (True, False):
                change('mute', sink, flag)
                wait(lambda: device(sink.name).muted == flag, 'Output mute did not apply')
            change('volume', mic, 71)
            wait(lambda: abs(max(device(mic.name, 'input').volumes) - .71) < .02, 'Microphone gain did not apply')
            for flag in (True, False):
                change('mute', mic, flag)
                wait(lambda: device(mic.name, 'input').muted == flag, 'Microphone mute did not apply')
            change('test', sink, 'left')
            change('test', sink, 'right')

            with open('/dev/zero', 'rb') as silence:
                playback = lab.launch(['pacat', '--playback', '--raw', f'--device={sink.name}',
                                       '--client-name=Hyprixe smoke', '--stream-name=Music'],
                                      stdin=silence, stderr=subprocess.DEVNULL)
            capture = lab.launch(['pacat', '--record', '--raw', f'--device={mic.name}',
                                  '--client-name=Hyprixe smoke', '--stream-name=Recording'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wait(lambda: {item.name for item in states[-1].streams} >= {'Music', 'Recording'},
                 'Playback and capture streams did not appear')
            playing = next(item for item in states[-1].streams if item.name == 'Music')
            recording = next(item for item in states[-1].streams if item.name == 'Recording')
            target_output = device('hyprixe_second').target
            target_input = device('hyprixe_mic_two', 'input').target
            for item, target in ((playing, target_output), (recording, target_input)):
                change('route', item, target)
                wait(lambda: any(s.target == item.target and s.device == target.index for s in states[-1].streams),
                     'Stream route did not apply')
                change('mute', item, True)
                wait(lambda: any(s.target == item.target and s.muted for s in states[-1].streams),
                     'Stream mute did not apply')
            change('volume', playing, 39)
            wait(lambda: any(s.target == playing.target and abs(max(s.volumes) - .39) < .02
                             for s in states[-1].streams), 'Application volume did not apply')

            lab.stop(playback)
            lab.stop(capture)
            wait(lambda: all(item.target != playing.target for item in states[-1].streams), 'Stream removal did not arrive')
            change('mute', playing, False, error='gone')
            lab.command('unload-module', second)
            wait(lambda: all(item.name != 'hyprixe_second' for item in states[-1].outputs), 'Output removal did not arrive')

            lab.stop(lab.processes['wireplumber'])
            lab.daemon('wireplumber')
            device_after_restart = lab.sink('hyprixe_after_wireplumber')
            wait(lambda: any(item.name == 'hyprixe_after_wireplumber' for item in states[-1].outputs),
                 'Graph events did not resume after WirePlumber restart')
            lab.command('unload-module', device_after_restart)
            epoch = states[-1].epoch
            lab.stop(lab.processes['pipewire-pulse'])
            lab.stop(lab.processes['wireplumber'])
            lab.stop(lab.processes['pipewire'])
            wait(lambda: states[-1].status == 'unavailable', 'PipeWire disconnect did not arrive')
            lab.start()
            wait(lambda: states[-1].status == 'ready' and states[-1].epoch > epoch, 'PipeWire reconnect did not arrive')
            backend.submit(Request(epoch, 'mute', (sink.target,), True))
            wait(lambda: reports[-1][1] == 'stale', 'Old request was replayed after reconnect')
            lab.sink('hyprixe_after_restart')
            wait(lambda: any(item.name == 'hyprixe_after_restart' for item in states[-1].outputs),
                 'New devices were not detected after PipeWire restart')
        finally:
            backend.close()
            backend.thread.join(3)
            assert not backend.thread.is_alive(), 'Audio backend did not close'


def exercise_idle_meter(lab):
    import pulsectl

    from audio_backend import AudioBackend, Request
    from audio_model import INTERNAL_METER

    lab.start_test_microphone()
    states, reports, peaks = [], [], []
    with patch.dict(os.environ, PULSE_SERVER=lab.env['PULSE_SERVER']), pulsectl.Pulse('Meter observer') as observer:
        source = wait(lambda: next((s for s in observer.source_list() if s.name == TEST_MICROPHONE), None),
                      'Test microphone was not advertised')
        observer.default_set(source)
        wait(lambda: observer.source_info(source.index).state == 'suspended', 'Test microphone did not suspend')
        assert not observer.source_output_list(), 'Another stream is already recording'

        backend = AudioBackend(lambda callback, *args: callback(*args), states.append,
                               lambda request, error: reports.append((request, error)),
                               lambda *sample: peaks.append(sample))
        backend.start()
        try:
            mic = wait(lambda: states and states[-1].default('input'), 'No default microphone')
            assert mic.name == TEST_MICROPHONE and mic.target.index == source.index
            start = Request(states[-1].epoch, 'meter', (mic.target,))
            backend.submit(start)
            wait(lambda: reports, 'Meter request did not complete')
            assert reports[-1] == (start, None)
            wait(lambda: sum(level > .01 for _, _, level in peaks) >= 3,
                 'The microphone was still silent with the meter as its only recording stream')
            assert all(epoch == start.epoch and target == mic.target and 0 <= level <= 1
                       for epoch, target, level in peaks)
            capture = observer.source_output_list()
            assert len(capture) == 1
            assert capture[0].source == source.index and capture[0].proplist.get('application.id') == INTERNAL_METER

            stop = Request(start.epoch, 'meter', ())
            backend.submit(stop)
            wait(lambda: not observer.source_output_list(), 'Disabling the meter left a recording stream')
            backend.submit(start)
            wait(observer.source_output_list, 'Re-enabling the meter did not open a stream')
        finally:
            backend.close()
            backend.thread.join(3)
            assert not backend.thread.is_alive(), 'Audio backend did not close'
            wait(lambda: not observer.source_output_list(), 'Closing the backend left a recording stream')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if os.geteuid() == 0 or not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        parser.error('run as a regular user inside dbus-run-session')
    for command in ('pipewire', 'pipewire-pulse', 'wireplumber', 'pactl', 'pacat'):
        if not shutil.which(command):
            parser.error(f'{command} is required')
    with PipeWireLab() as lab:
        exercise(lab)
    with PipeWireLab() as lab:
        exercise_idle_meter(lab)
    print('PipeWire: defaults, volumes, mute, balance, routing, idle microphone peaks, cleanup, hotplug and reconnect passed.')


if __name__ == '__main__':
    main()
