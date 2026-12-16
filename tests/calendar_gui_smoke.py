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
    if bounds.width >= 368 and bounds.height >= 494:
        adjustment = panel.view.get_vadjustment()
        assert adjustment.get_upper() <= adjustment.get_page_size()
    assert not panel.month.get_layout().is_ellipsized(), (width, height, panel.month.get_allocated_width(),
                                                        panel.month.get_text())
    boxes = [cell.get_allocation() for cell in panel.grid.buttons]
    sizes = {(box.width, box.height) for box in boxes}
    assert len(sizes) == 1 and boxes[0].width == boxes[0].height, sizes
    assert len({boxes[i + 1].x - boxes[i].x for i in range(41) if i % 7 != 6}) == 1
    assert len({boxes[i + 7].y - boxes[i].y for i in range(35)}) == 1


def cell_pixels(panel, cell):
    x, y = cell.translate_coordinates(panel.window, 0, 0)
    window = panel.window.get_window()
    size = cell.get_allocated_width()
    pixbuf = Gdk.pixbuf_get_from_window(window, x, y, size, size)
    assert pixbuf is not None
    step = pixbuf.get_n_channels()
    stride = pixbuf.get_rowstride()
    pixels = pixbuf.get_pixels()

    def at(x, y):
        start = y * stride + x * step
        return tuple(pixels[start:start + 3])

    return at, pixbuf.get_width()


def check_day_states(panel, screenshot):
    grid = panel.grid
    today = grid.buttons[grid.dates.index(panel.today)]
    index = grid.dates.index(panel.today + timedelta(days=1))
    other = grid.buttons[index]
    assert today.get_style_context().has_class('today')
    adjustment = panel.view.get_vadjustment()
    check_pixels = adjustment.get_upper() <= adjustment.get_page_size()

    def label_box(cell):
        bounds = cell.get_child().get_allocation()
        return bounds.x, bounds.y, bounds.width, bounds.height

    if check_pixels:
        accent = tuple(bytes.fromhex(panel.colours['accent'][1:]))
        before, size = cell_pixels(panel, other)
        fill, _size = cell_pixels(panel, today)
        assert fill(size // 2, size // 4) == accent
        assert fill(0, 0) != accent
        before_label = label_box(other)
        other.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
        drain()
        hovered, _size = cell_pixels(panel, other)
        assert hovered(size // 2, size // 4) != before(size // 2, size // 4)
        assert hovered(0, 0) == before(0, 0)
        assert label_box(other) == before_label
        other.unset_state_flags(Gtk.StateFlags.PRELIGHT)

    other.clicked()
    assert grid.selected == grid.dates[index]
    assert other.get_style_context().has_class('selected')
    assert today.get_style_context().has_class('today')
    assert not today.get_style_context().has_class('selected')
    assert panel.window.get_focus() == other
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = Gdk.KEY_Right
    other.emit('key-press-event', event)
    assert panel.window.get_focus() == grid.buttons[index + 1]
    assert grid.selected == grid.dates[index]
    if check_pixels:
        drain()
        selected, size = cell_pixels(panel, other)
        focused, _size = cell_pixels(panel, grid.buttons[index + 1])
        top = [selected(size // 2, y) for y in range(size // 4)]
        assert accent in top, (top, accent)
        assert selected(0, 0) != accent
        assert any(focused(size // 2, y) != focused(0, 0) for y in range(size // 4))
        if screenshot:
            capture(panel, screenshot.with_stem(screenshot.stem + '-states'))

    month = grid.month
    event.state = Gdk.ModifierType.CONTROL_MASK
    grid.buttons[index + 1].emit('key-press-event', event)
    assert grid.month == date(2027, 1, 1)
    scroll = Gdk.Event.new(Gdk.EventType.SCROLL)
    scroll.direction = Gdk.ScrollDirection.UP
    assert grid.emit('scroll-event', scroll)
    assert grid.month == month
    adjacent = grid.dates[0]
    grid.buttons[0].clicked()
    assert grid.month == adjacent.replace(day=1) and grid.selected == adjacent
    panel.today_button.clicked()
    assert grid.select_dropped_day(date(2024, 2, 20).strftime('%x'))
    assert grid.selected == date(2026, 12, 20)
    assert not grid.select_dropped_day('not a date')
    panel.today_button.clicked()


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
        panel.position.present()
        try:
            drain()
            if screenshot:
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                capture(panel, screenshot)
            check_layout(panel)
            assert panel.colours == colours
            assert panel.grid.dates[0] == first_day, panel.grid.dates[:7]
            assert panel.today_button.get_label() == _('Today')
            assert panel.clock.get_text() == current[0].strftime('%X')
            check_day_states(panel, screenshot)
            current[0] += timedelta(seconds=1)
            drain(1050)
            assert panel.clock.get_text() == current[0].strftime('%X')

            panel.next_month.clicked()
            assert panel.grid.month == date(2027, 1, 1)
            assert not any(cell.get_style_context().has_class('today') for cell in panel.grid.buttons)
            panel.previous_month.clicked()
            assert panel.grid.month == date(2026, 12, 1)
            panel.grid.set_month(date(2024, 2, 1))
            assert date(2024, 2, 29) in panel.grid.dates
            panel.next_year.clicked()
            assert panel.grid.month == date(2025, 2, 1)
            assert sum(day.month == 2 for day in panel.grid.dates) == 28
            panel.previous_year.clicked()
            assert panel.grid.month == date(2024, 2, 1)
            panel.today_button.clicked()
            assert panel.grid.selected == date(2026, 12, 16)

            current[0] = datetime(2026, 12, 31, 23, 59, 59)
            panel.refresh()
            assert panel.grid.today == date(2026, 12, 31)
            current[0] += timedelta(seconds=1)
            panel.refresh()
            assert panel.grid.month == date(2027, 1, 1)
            assert panel.grid.selected == panel.grid.today == date(2027, 1, 1)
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
