"""Short speaker test tones and an on-demand, peak-only microphone stream."""

import ctypes
import ctypes.util
import math
import os
import struct
import time

from pulsectl import _pulsectl as pulse_c

from audio_model import INTERNAL_METER


def peak_reader():
    # pulsectl 24.12.0 declares the byte count as int*. libpulse writes size_t.
    library = ctypes.CDLL(ctypes.util.find_library('pulse') or 'libpulse.so.0')
    peek = library.pa_stream_peek
    peek.argtypes = [ctypes.POINTER(pulse_c.PA_STREAM), ctypes.POINTER(ctypes.c_void_p),
                     ctypes.POINTER(ctypes.c_size_t)]
    peek.restype = ctypes.c_int
    return peek


class PeakMeter:
    """Keep one server-side peak stream open for the selected microphone."""

    def __init__(self, pulse, report):
        self.pulse, self.report = pulse, report
        self.stream = self.callback = None
        self.source = None
        self.last = 0.0
        self.peek = None

    def start(self, source):
        self.stop()
        if self.peek is None:
            self.peek = peak_reader()
        lib = pulse_c.pa
        properties = lib.proplist_from_string(f'application.id={INTERNAL_METER}')
        spec = pulse_c.PA_SAMPLE_SPEC(format=pulse_c.PA_SAMPLE_FLOAT32NE, rate=25, channels=1)
        try:
            handle = lib.stream_new_with_proplist(
                self.pulse._ctx, 'peak detect', pulse_c.byref(spec), None, properties)
        finally:
            lib.proplist_free(properties)
        self.stream = handle
        self.callback = pulse_c.PA_STREAM_REQUEST_CB_T(self.read)
        try:
            lib.stream_set_read_callback(handle, self.callback, None)
            # An explicitly enabled meter must wake an idle microphone. PipeWire
            # 1.6 makes recordings with DONT_INHIBIT_AUTO_SUSPEND passive.
            flags = pulse_c.PA_STREAM_PEAK_DETECT | pulse_c.PA_STREAM_DONT_MOVE | pulse_c.PA_STREAM_ADJUST_LATENCY
            attrs = pulse_c.PA_BUFFER_ATTR(fragsize=4, maxlength=2**32 - 1)
            lib.stream_connect_record(handle, source.name.encode(), attrs, flags)
        except lib.CallError:
            self.stop()
            raise
        self.source = source

    def read(self, handle, _available, _data):
        lib = pulse_c.pa
        data, length = ctypes.c_void_p(), ctypes.c_size_t()
        try:
            if self.peek(handle, ctypes.byref(data), ctypes.byref(length)) < 0 or not length.value:
                return
            try:
                now = time.monotonic()
                if data and length.value >= 4 and now - self.last >= .06:
                    # The server returns float peak magnitudes for this stream.
                    samples = ctypes.cast(data, ctypes.POINTER(ctypes.c_float))
                    value = max(samples[i] for i in range(length.value // 4))
                    self.last = now
                    self.report(min(1.0, max(0.0, value)))
            finally:
                lib.stream_drop(handle)
        except lib.CallError:
            return

    def stop(self):
        self.source = None
        self.last = 0.0
        if self.stream:
            try:
                pulse_c.pa.stream_set_read_callback(self.stream, pulse_c.PA_STREAM_REQUEST_CB_T(), None)
                pulse_c.pa.stream_disconnect(self.stream)
            except pulse_c.pa.CallError:
                pass
            finally:
                pulse_c.pa.stream_unref(self.stream)
                self.stream = self.callback = None


def test_tone(channel, rate=24000):
    frames = rate // 4
    data = bytearray(frames * 4)
    for frame in range(frames):
        fade = min(1.0, frame / (rate * .025), (frames - frame) / (rate * .025))
        value = int(3000 * fade * math.sin(2 * math.pi * 660 * frame / rate))
        struct.pack_into('<hh', data, frame * 4, value if channel == 'left' else 0,
                         value if channel == 'right' else 0)
    return bytes(data)


def play_tone(sink, channel):
    """Play a generated stereo tone without adding samples to the server cache."""
    location = os.environ.get('HYPRIXE_PULSE_SIMPLE') or ctypes.util.find_library('pulse-simple')
    if not location:
        raise OSError('libpulse-simple')
    lib = ctypes.CDLL(location)
    error = ctypes.c_int()
    pointer = ctypes.c_void_p
    string = ctypes.c_char_p
    integer = ctypes.POINTER(ctypes.c_int)
    lib.pa_simple_new.argtypes = [string, string, ctypes.c_int, string, string,
                                  ctypes.POINTER(pulse_c.PA_SAMPLE_SPEC), pointer, pointer, integer]
    lib.pa_simple_new.restype = pointer
    lib.pa_simple_write.argtypes = [pointer, pointer, ctypes.c_size_t, integer]
    lib.pa_simple_drain.argtypes = [pointer, integer]
    lib.pa_simple_free.argtypes, lib.pa_simple_free.restype = [pointer], None
    spec = pulse_c.PA_SAMPLE_SPEC(format=3, rate=24000, channels=2)  # PA_SAMPLE_S16LE
    stream = lib.pa_simple_new(None, b'Hyprixe Audio', 1, sink.encode(), b'Hyprixe speaker test',
                               ctypes.byref(spec), None, None, ctypes.byref(error))  # PA_STREAM_PLAYBACK
    if not stream:
        raise OSError(error.value, 'pa_simple_new')
    try:
        data = test_tone(channel)
        if (lib.pa_simple_write(stream, data, len(data), ctypes.byref(error)) < 0
                or lib.pa_simple_drain(stream, ctypes.byref(error)) < 0):
            raise OSError(error.value, 'speaker test')
    finally:
        lib.pa_simple_free(stream)
