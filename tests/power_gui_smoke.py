"""Exercise the GTK panel with a private power service and capture the widget."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk

from support import ROOT

for folder in ('panels', 'power'):
    sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe' / folder))
from hyprixe_panel import DEFAULT_COLOURS
from hyprixe_i18n import _
from power_backend import PowerBackend
from power_dbus_fixture import BAT0, DISPLAY, Fixture, variant, wait
from power_ui import Panel


def main(folder):
    with tempfile.TemporaryDirectory() as temporary:
        cache = Path(temporary)
        os.environ['XDG_CACHE_HOME'] = str(cache)
        palette = cache / 'hyprixe/theme/current/palette.json'
        palette.parent.mkdir(parents=True)
        variants = dict(DEFAULT_COLOURS, background='#172e30', surface='#25494b', surface_alt='#315756',
                        accent='#79e2be', border='#4b786f', selection='#397e6b')
        palette.write_text(json.dumps(variants))
        app = Gtk.Application(application_id='org.hyprixe.PowerSmoke', flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register(None)
        server = subprocess.Popen(['dbus-daemon', '--session', '--print-address=1', '--nofork'],
                                  stdout=subprocess.PIPE, text=True)
        try:
            fixture = Fixture(server.stdout.readline().strip())
            fixture.start()
            panel = Panel(app, None, lambda update, report: PowerBackend(update, report, bus=fixture.client))
            try:
                wait(lambda: panel.state.upower and panel.state.profiles and panel.state.batteries)
                assert panel.colours == variants
                assert panel.profile.get_active_id() == 'balanced'
                assert panel.meter.get_fraction() == .64
                panel.profile.set_active_id('power-saver')
                wait(lambda: panel.state.profiles.get('ActiveProfile') == 'power-saver')
                fixture.set(BAT0, {'TimeToEmpty': variant('x', 4800), 'Percentage': variant('d', 61.0)})
                wait(lambda: panel.meter.get_fraction() == .61)
                assert '20' in panel.estimate.get_text()
                fixture.set(BAT0, {'TimeToEmpty': variant('x', 15980), 'Percentage': variant('d', 64.0)})
                panel.profile.set_active_id('balanced')
                wait(lambda: panel.meter.get_fraction() == .64 and panel.profile.get_active_id() == 'balanced')
                assert panel.preset.get_visible() and panel.preset.get_label() == _('Limit to 80%')
                assert not panel.disable.get_visible()
                capture(panel, folder / 'power-overview.png')
                panel.details.set_expanded(True)
                wait(lambda: panel.values['Model'].get_mapped())
                capture(panel, folder / 'power-details.png')
                panel.details.set_expanded(False)
                panel.preset.clicked()
                wait(lambda: panel.disable.get_visible())
                assert not panel.preset.get_visible()
                assert panel.disable.get_label() == _('Disable charge limit')
                capture(panel, folder / 'power-limit-enabled.png')
                panel.disable.clicked()
                wait(lambda: panel.preset.get_visible())
                fixture.set(BAT0, {'ChargeEndThreshold': variant('u', 85)})
                wait(lambda: panel.preset.get_label() == _('Enable charge limit'))
                fixture.set(BAT0, {'ChargeThresholdSupported': variant('b', False)})
                wait(lambda: not panel.preset.get_visible())
                assert not panel.disable.get_visible()
                assert panel.key(panel.window, type('Escape', (), {'keyval': Gdk.KEY_Escape})())
                assert panel.closed
            finally:
                panel.window.destroy()
                fixture.close()
        finally:
            server.terminate()
            server.wait(timeout=5)


def capture(panel, path):
    redraw = []
    GLib.timeout_add(260, lambda: redraw.append(True) or GLib.SOURCE_REMOVE)
    wait(lambda: redraw)
    window = panel.window.get_window()
    display = window.get_display()
    display.sync()
    width, height = panel.window.get_size()
    assert width <= 410 and height <= 540, (width, height)
    pixbuf = Gdk.pixbuf_get_from_window(window, 0, 0, width, height)
    assert pixbuf is not None
    pixbuf.savev(str(path), 'png', [], [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    main(args.folder)
