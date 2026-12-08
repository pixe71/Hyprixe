#!/usr/bin/env python3
"""Render the real GTK audio panel with a simulated audio graph on Wayland."""

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import GLib, Gtk, GtkLayerShell


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'common/locale'), str(ROOT / 'common/local/share/hyprixe/audio'),
                str(ROOT / 'common/local/share/hyprixe/panels')]
from audio_model import Card, Choice, Endpoint, State, Stream, Target
from audio_ui import Panel
from hyprixe_panel import application_id


def demo_state():
    stereo = ('front-left', 'front-right')
    speakers = Endpoint(Target('sink', 1, 'speakers'), 'alsa_output.internal', 'Built-in Audio',
                        'audio-speakers-symbolic', (.64, .64), stereo, False, True,
                        (Choice('speaker', 'Speakers'), Choice('hdmi', 'HDMI', False)), 'speaker', 8, 48000)
    headphones = Endpoint(Target('sink', 2, 'headphones'), 'bluez_output.studio', 'Studio Headphones',
                          'audio-headphones-symbolic', (.42, .42), stereo, False, False, (), '', 9, 48000)
    mic = Endpoint(Target('source', 3, 'mic'), 'alsa_input.usb', 'USB Microphone',
                   'audio-input-microphone-symbolic', (.78,), ('mono',), False, True, (), '', 8, 48000)
    streams = (Stream(Target('sink_input', 11, 'music'), 'Music Player', 'music', 'Evening mix',
                      'multimedia-player-symbolic', 1, (.75, .75), False, True),
               Stream(Target('sink_input', 12, 'music-notify'), 'Music Player', 'music', 'Notifications',
                      'multimedia-player-symbolic', 1, (.45, .45), True, False),
               Stream(Target('source_output', 13, 'call'), 'Video Call', 'call', 'Voice',
                      'camera-web-symbolic', 3, (.83,), False, True))
    hardware = Card(Target('card', 9, 'bt'), 'Studio Headphones',
                    (Choice('a2dp', 'A2DP — AAC'), Choice('hfp', 'HFP — mSBC')), 'a2dp', True)
    return State('ready', 1, (speakers, headphones), (mic,), streams, (hardware,), speakers.name, mic.name)


class FixtureBackend:
    def __init__(self, dispatch, changed, reported, peak):
        self.dispatch, self.changed, self.reported, self.peak = dispatch, changed, reported, peak
        self.state = demo_state()
        self.requests = []
        self.closed = False

    def start(self):
        self.dispatch(self.changed, self.state)

    def submit(self, request):
        self.requests.append(request)
        if request.action == 'mute':
            self.state = replace(self.state, outputs=tuple(
                replace(item, muted=request.value) if item.target in request.targets else item
                for item in self.state.outputs))
            self.dispatch(self.changed, self.state)
        elif request.action == 'meter' and request.targets:
            self.dispatch(self.peak, self.state.epoch, request.targets[0], .57)
        self.dispatch(self.reported, request, None)

    def close(self):
        self.closed = True


def run(output, language):
    expected = {
        'en': ('Output', 'Input', 'Applications', 'Devices'),
        'fr': ('Sortie', 'Entrée', 'Applications', 'Périphériques'),
        'es': ('Salida', 'Entrada', 'Aplicaciones', 'Dispositivos'),
        'de': ('Ausgabe', 'Eingabe', 'Anwendungen', 'Geräte'),
    }[language]
    app = Gtk.Application(application_id=application_id(os.environ, 'AudioSmoke'))
    errors = []

    with tempfile.TemporaryDirectory() as temporary:
        original_cache = os.environ.get('XDG_CACHE_HOME')
        os.environ['XDG_CACHE_HOME'] = temporary
        try:
            def activate(application):
                panel = Panel(application, GtkLayerShell, FixtureBackend)
                panel.present()
                steps = iter(('output', 'input', 'apps', 'devices', 'done'))

                def advance():
                    try:
                        section = next(steps)
                        if section == 'done':
                            panel.window.destroy()
                            assert panel.backend.closed
                            return False
                        assert tuple(widget.get_label() for widget in panel.nav.values()) == expected
                        if section == 'input':
                            assert panel.quick_volume['output'].pct.get_text() == '64%'
                            panel.quick_volume['output'].toggle_mute()
                        if section == 'apps':
                            assert panel.meter.get_fraction() > .5
                        panel.select(section)
                        if section == 'input':
                            panel.meter_switch.set_active(True)
                        if section == 'devices':
                            assert len(panel.groups) == 2
                            assert panel.meter.get_fraction() == 0
                            group = panel.groups[('music', 'output')]
                            assert len(group.children) == 2
                            panel.select_endpoint('sink:2')
                        GLib.timeout_add(260, capture, section)
                    except Exception:
                        fail()
                    return False

                def capture(section):
                    try:
                        width, height = panel.window.get_size()
                        area = panel.window.get_display().get_monitor(0).get_geometry()
                        assert 300 <= width <= min(475, area.width - 16), (section, width, height)
                        assert height <= min(620, area.height - 16), (section, width, height)
                        for item in panel.nav.values():
                            title = item.get_child()
                            natural_width, natural_height = title.get_layout().get_pixel_size()
                            assert natural_width <= title.get_allocated_width()
                            assert natural_height <= title.get_allocated_height()
                        subprocess.run(['grim', str(output / f'{section}.png')], check=True, timeout=5)
                        if section == 'devices':
                            selected = dict(panel.colours, background='#391c48')
                            palette = Path(temporary) / 'hyprixe/theme/current/palette.json'
                            palette.parent.mkdir(parents=True)
                            palette.write_text(json.dumps(selected))
                            GLib.timeout_add(1700, capture_palette, selected)
                        else:
                            GLib.idle_add(advance)
                    except Exception:
                        fail()
                    return False

                def capture_palette(expected_palette):
                    try:
                        assert panel.colours == expected_palette
                        subprocess.run(['grim', str(output / 'palette.png')], check=True, timeout=5)
                        GLib.idle_add(advance)
                    except Exception:
                        fail()
                    return False

                def fail():
                    errors.append(traceback.format_exc())
                    panel.window.destroy()

                GLib.timeout_add(150, advance)

            app.connect('activate', activate)
            status = app.run([])
        finally:
            if original_cache is None:
                os.environ.pop('XDG_CACHE_HOME', None)
            else:
                os.environ['XDG_CACHE_HOME'] = original_cache
    if errors:
        raise SystemExit('\n'.join(errors))
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('language', choices=('en', 'fr', 'es', 'de'))
    args = parser.parse_args()
    if not GtkLayerShell.is_supported():
        parser.error('run this test in a Wayland session with layer shell')
    args.output.mkdir(parents=True, exist_ok=True)
    return run(args.output, args.language)


if __name__ == '__main__':
    sys.exit(main())
