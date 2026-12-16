"""Exercise the GTK panel with a private power service and capture the widget."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk

from support import ROOT

for folder in ('panels', 'power'):
    sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe' / folder))
from hyprixe_panel import DEFAULT_COLOURS
from power_backend import PowerBackend
from power_dbus_fixture import BAT0, DISPLAY, Fixture, variant, wait
from power_thresholds import ATTRIBUTES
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
            sysfs = cache / 'power_supply'
            battery = sysfs / 'BAT0'
            battery.mkdir(parents=True)
            for name, value in zip(ATTRIBUTES, (70, 85)):
                (battery / name).write_text(str(value))
            with patch('power_backend.system_command', return_value='/usr/bin/pkexec'):
                panel = Panel(app, None, lambda update, report: PowerBackend(
                    update, report, bus=fixture.client, sysfs=sysfs))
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
                capture(panel, folder / 'power-overview.png')
                panel.details.set_expanded(True)
                wait(lambda: panel.values['Model'].get_mapped())
                capture(panel, folder / 'power-details.png')
                panel.details.set_expanded(False)
                commands = {'hyprixe-charge-thresholds': '/test/helper', 'pkexec': '/usr/bin/pkexec'}
                with patch('power_backend.system_command', side_effect=commands.get):
                    panel.backend.refresh()
                    wait(lambda: panel.state.charge_backend(BAT0) == 'native')
                    assert panel.start.get_value_as_int() == 70 and panel.end.get_value_as_int() == 85
                    assert panel.apply.get_visible() and panel.disable.get_visible() and panel.preset.get_visible()
                    for field in (panel.start, panel.end):
                        assert field.get_parent().get_visible()
                        foreground = Gdk.RGBA()
                        foreground.parse(variants['foreground'])
                        assert field.get_style_context().get_color(field.get_state_flags()).equal(foreground)
                    viewport = panel.protection.get_ancestor(Gtk.ScrolledWindow)
                    adjustment = viewport.get_vadjustment()
                    wait(lambda: adjustment.get_upper() > adjustment.get_page_size())
                    adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
                    capture(panel, folder / 'power-custom-thresholds.png')
                    panel.start.set_value(90)
                    panel.apply_limits()
                    assert panel.error.get_visible() and not panel.backend.busy
                    capture(panel, folder / 'power-invalid-thresholds.png', maximum_height=600)
                assert panel.key(panel.window, type('Escape', (), {'keyval': Gdk.KEY_Escape})())
                assert panel.closed
            finally:
                panel.window.destroy()
                fixture.close()
        finally:
            server.terminate()
            server.wait(timeout=5)


def capture(panel, path, *, maximum_height=540):
    redraw = []
    GLib.timeout_add(260, lambda: redraw.append(True) or GLib.SOURCE_REMOVE)
    wait(lambda: redraw)
    window = panel.window.get_window()
    display = window.get_display()
    display.sync()
    width, height = panel.window.get_size()
    assert width <= 410 and height <= maximum_height, (width, height)
    pixbuf = Gdk.pixbuf_get_from_window(window, 0, 0, width, height)
    assert pixbuf is not None
    pixbuf.savev(str(path), 'png', [], [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    main(args.folder)
