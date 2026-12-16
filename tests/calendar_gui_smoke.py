"""Run the GTK calendar under a graphical session with an installed locale."""

import argparse
from datetime import date, datetime, timedelta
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

for folder in ('panels', 'calendar'):
    sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe' / folder))
from calendar_ui import Panel
from hyprixe_i18n import _
from hyprixe_panel import DEFAULT_COLOURS, application_id


def drain(delay=180):
    loop = GLib.MainLoop()
    GLib.timeout_add(delay, lambda: loop.quit() or GLib.SOURCE_REMOVE)
    loop.run()
    Gdk.Display.get_default().sync()


def capture(panel, path):
    window = panel.window.get_window()
    width, height = panel.window.get_size()
    image = Gdk.pixbuf_get_from_window(window, 0, 0, width, height)
    assert image is not None
    image.savev(str(path), 'png', [], [])


def check_layout(panel):
    window = panel.window.get_window()
    bounds = panel.window.get_display().get_monitor_at_window(window).get_geometry()
    width, height = panel.window.get_size()
    assert width <= bounds.width and height <= bounds.height, (width, height, bounds)
    assert width <= 360
    assert not panel.month.get_layout().is_ellipsized(), (width, height, panel.month.get_allocated_width(),
                                                        panel.month.get_text())


def smoke(first_day, screenshot):
    with tempfile.TemporaryDirectory() as temporary:
        cache = Path(temporary)
        os.environ['XDG_CACHE_HOME'] = str(cache)
        palette = cache / 'hyprixe/theme/current/palette.json'
        palette.parent.mkdir(parents=True)
        colours = dict(DEFAULT_COLOURS, background='#222a3c', surface='#34435a',
                       surface_alt='#445470', accent='#b3d2ff', border='#657d9f', selection='#455e83')
        palette.write_text(json.dumps(colours))
        app = Gtk.Application(application_id='org.hyprixe.CalendarSmoke', flags=Gio.ApplicationFlags.NON_UNIQUE)
        assert app.register(None)
        current = [datetime(2026, 12, 16, 10, 42, 57)]
        panel = Panel(app, None, now=lambda: current[0])
        cells = []

        def remember(_grid, year, month, day, *_):
            cells.append(date(year, month + 1, day))
            return None

        panel.grid.set_detail_func(remember)
        panel.position.present()
        try:
            drain()
            if screenshot:
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                capture(panel, screenshot)
            check_layout(panel)
            if not cells:
                adjustment = panel.view.get_vadjustment()
                adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
                drain()
            assert panel.colours == colours
            assert panel.grid.get_day_is_marked(16)
            first_column = [first_day + timedelta(days=7 * row) for row in range(6)]
            assert any(cells[index:index + 6] == first_column for index in range(len(cells))), cells[:8]
            assert panel.today_button.get_label() == _('Today')
            assert panel.clock.get_text() == current[0].strftime('%X')
            current[0] += timedelta(seconds=1)
            drain(1050)
            assert panel.clock.get_text() == current[0].strftime('%X')

            panel.next_month.clicked()
            assert panel.grid.get_date()[:2] == (2027, 0)
            assert not panel.grid.get_day_is_marked(16)
            panel.previous_month.clicked()
            assert panel.grid.get_date()[:2] == (2026, 11)
            assert panel.grid.get_day_is_marked(16)
            panel.grid.select_month(1, 2024)
            cells.clear()
            drain()
            assert date(2024, 2, 29) in cells
            panel.next_year.clicked()
            cells.clear()
            drain()
            assert panel.grid.get_date()[:2] == (2025, 1)
            assert sum(cell.month == 2 for cell in set(cells)) == 28
            panel.previous_year.clicked()
            assert panel.grid.get_date()[:2] == (2024, 1)
            panel.today_button.clicked()
            assert tuple(panel.grid.get_date()) == (2026, 11, 16)

            current[0] = datetime(2026, 12, 31, 23, 59, 59)
            panel.refresh()
            assert panel.grid.get_day_is_marked(31) and not panel.grid.get_day_is_marked(16)
            current[0] += timedelta(seconds=1)
            panel.refresh()
            assert panel.grid.get_date()[:2] == (2027, 0) and panel.grid.get_day_is_marked(1)
            palette.unlink()
            panel.refresh()
            assert panel.colours == DEFAULT_COLOURS
            assert panel.key(panel.window, type('Escape', (), {'keyval': Gdk.KEY_Escape})())
            assert not app.get_windows()
        finally:
            if app.get_windows():
                panel.window.destroy()


def singleton():
    command = [sys.executable, '-B', str(ROOT / 'common/local/bin/hyprixe-calendar')]
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    name = GLib.Variant('(s)', (application_id(os.environ, 'Calendar'),))

    def owner_pid():
        try:
            result = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                                   'GetConnectionUnixProcessID', name, None, Gio.DBusCallFlags.NONE, 500)
            return result.unpack()[0]
        except GLib.Error:
            return None

    with subprocess.Popen(command) as process:
        try:
            for _attempt in range(25):
                drain(100)
                if owner_pid() == process.pid:
                    break
                assert process.poll() is None
            assert owner_pid() == process.pid
            subprocess.run(command, check=True, timeout=5)
            assert owner_pid() == process.pid and process.poll() is None
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--first-day', required=True, type=date.fromisoformat)
    parser.add_argument('--screenshot', type=Path)
    parser.add_argument('--singleton', action='store_true')
    args = parser.parse_args()
    smoke(args.first_day, args.screenshot)
    if args.singleton:
        singleton()
