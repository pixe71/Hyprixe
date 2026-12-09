"""Event-driven libpulse connection owned by a single worker thread."""

from dataclasses import dataclass
import os
from queue import Empty, SimpleQueue
import select
from threading import Event, Lock, Thread

import pulsectl
from pulsectl import _pulsectl as pulse_c

from audio_model import State, balanced_volume, is_monitor, scaled_volume, snapshot, target_for
from audio_streams import PeakMeter, play_tone


AUDIO_ERRORS = (pulsectl.PulseError, pulsectl.PulseDisconnected, pulse_c.pa.CallError)


@dataclass(frozen=True)
class Request:
    epoch: int
    action: str
    targets: tuple
    value: object = None
    amplified: bool = False


def find_target(pulse, target):
    obj = getattr(pulse, f'{target.kind}_info')(target.index)
    if target_for(target.kind, obj) != target:
        raise pulsectl.PulseIndexError(target.index)
    return obj


def mutate(pulse, target, request):
    obj = find_target(pulse, target)
    value = request.value
    if request.action in ('volume', 'balance'):
        values = obj.volume.values
        values = (scaled_volume(values, value, request.amplified) if request.action == 'volume'
                  else balanced_volume(values, obj.channel_list, value, request.amplified))
        pulse.volume_set(obj, pulsectl.PulseVolumeInfo(values))
    elif request.action == 'mute':
        pulse.mute(obj, value)
    elif request.action == 'default':
        pulse.default_set(obj)
    elif request.action == 'port':
        port = next((p for p in obj.port_list if p.name == value and p.available != 'no'), None)
        if not port:
            raise pulsectl.PulseIndexError(value)
        pulse.port_set(obj, port)
    elif request.action == 'profile':
        profile = next((p for p in obj.profile_list if p.name == value and p.available), None)
        if not profile:
            raise pulsectl.PulseIndexError(value)
        pulse.card_profile_set(obj, profile)
    elif request.action == 'route':
        endpoint = find_target(pulse, value)
        if target.kind == 'sink_input' and value.kind == 'sink':
            pulse.sink_input_move(obj.index, endpoint.index)
        elif target.kind == 'source_output' and value.kind == 'source' and not is_monitor(endpoint):
            pulse.source_output_move(obj.index, endpoint.index)
        else:
            raise ValueError('route')
    elif request.action == 'test':
        if target.kind != 'sink' or value not in ('left', 'right'):
            raise ValueError('test')
        play_tone(obj.name, value)
    else:
        raise ValueError(request.action)


class AudioBackend:
    def __init__(self, dispatch, changed, reported, peak, pulse_factory=pulsectl.Pulse):
        self.dispatch, self.changed, self.reported, self.peak = dispatch, changed, reported, peak
        self.pulse_factory = pulse_factory
        self.queue = SimpleQueue()
        self.closed = Event()
        self.pipe_lock = Lock()
        self.read_end, self.write_end = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.epoch = 0
        self.waiting = self.dirty = False
        self.previous = None
        self.thread = Thread(target=self.run, name='hyprixe-audio', daemon=True)

    def start(self):
        self.thread.start()

    def wake(self):
        with self.pipe_lock:
            if self.write_end is not None:
                try:
                    os.write(self.write_end, b'\0')
                except BlockingIOError:
                    pass

    def submit(self, request):
        if not self.closed.is_set():
            self.queue.put(request)
            self.wake()

    def close(self):
        self.closed.set()
        self.wake()

    def publish(self, state):
        if state != self.previous:
            self.previous = state
            self.dispatch(self.changed, state)

    def event(self, _event):
        self.dirty = True
        if self.waiting:
            raise pulsectl.PulseLoopStop()

    def poll(self, pulse, fds, timeout):
        # Wake the blocking event listener for GTK requests without polling the graph.
        poller = select.poll()
        registered = {}
        for item in fds:
            if item.fd >= 0:
                registered[item.fd] = registered.get(item.fd, 0) | item.events
        for fd, flags in registered.items():
            poller.register(fd, flags)
        if self.waiting:
            poller.register(self.read_end, select.POLLIN)
        ready = dict(poller.poll(None if timeout < 0 else round(timeout * 1000)))
        if self.waiting and self.read_end in ready:
            while True:
                try:
                    if not os.read(self.read_end, 4096):
                        break
                except BlockingIOError:
                    break
            pulse.event_listen_stop()
        for item in fds:
            item.revents = ready.get(item.fd, 0) & (
                item.events | select.POLLERR | select.POLLHUP | select.POLLNVAL)
        return sum(bool(item.revents) for item in fds)

    def run(self):
        delay = .25
        try:
            while not self.closed.is_set():
                try:
                    with self.pulse_factory('Hyprixe Audio', connect=False) as pulse:
                        pulse.connect(autospawn=False, timeout=2)
                        self.epoch += 1
                        delay = .25
                        self.listen(pulse)
                except AUDIO_ERRORS:
                    self.publish(State('unavailable', self.epoch))
                if self.closed.wait(delay):
                    break
                delay = min(delay * 2, 4)
        finally:
            with self.pipe_lock:
                os.close(self.read_end)
                os.close(self.write_end)
                self.write_end = None

    def listen(self, pulse):
        pulse.set_poll_func(lambda fds, timeout: self.poll(pulse, fds, timeout))
        pulse.event_mask_set('sink', 'source', 'sink_input', 'source_output', 'card', 'server')
        pulse.event_callback_set(self.event)
        meter = PeakMeter(pulse, lambda value: self.dispatch(
            self.peak, self.epoch, target_for('source', meter.source), value) if meter.source else None)
        self.dirty = True
        try:
            while not self.closed.is_set():
                self.drain(pulse, meter)
                if self.dirty and not self.closed.is_set():
                    self.dirty = False
                    state = snapshot(pulse, self.epoch)
                    source = state.default('input')
                    if meter.source and (not source or source.target != target_for('source', meter.source)
                                         or source.muted):
                        meter.stop()
                    self.publish(state)
                if not self.closed.is_set():
                    self.waiting = True
                    try:
                        # A finite wait is needed only for changes seen during a snapshot.
                        pulse.event_listen(timeout=.05 if self.dirty else None)
                    finally:
                        self.waiting = False
        finally:
            meter.stop()

    def drain(self, pulse, meter):
        while not self.closed.is_set():
            try:
                request = self.queue.get_nowait()
            except Empty:
                return
            if request.epoch != self.epoch:
                self.dispatch(self.reported, request, 'stale')
                continue
            error = None
            if request.action == 'meter' and not request.targets:
                meter.stop()
            for target in request.targets:
                try:
                    if request.action == 'meter':
                        source = self.previous.default('input') if self.previous else None
                        obj = find_target(pulse, target)
                        if not source or source.target != target or obj.mute or is_monitor(obj):
                            raise pulsectl.PulseIndexError(target.index)
                        meter.start(obj)
                    else:
                        mutate(pulse, target, request)
                except pulsectl.PulseIndexError:
                    error = 'gone'
                except (*AUDIO_ERRORS, OSError, ValueError):
                    error = 'failed'
            self.dispatch(self.reported, request, error)
            self.dirty = True
