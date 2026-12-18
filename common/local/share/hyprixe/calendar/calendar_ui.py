"""A live clock and month grid for the Hyprixe calendar."""

from datetime import datetime
import os
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk

from calendar_dates import full_date, panel_size, shift_month
from calendar_grid import MonthGrid
from hyprixe_gtk import PanelPosition, button, init_layer, label, scroll, vertical
from hyprixe_i18n import _
from hyprixe_panel import css, palette


IDENTITY = 'hyprixe-calendar'
PANEL_ID = 'calendar-panel'


class Panel:
    def __init__(self, app, shell, *, now=datetime.now):
        self.now = now
        self.today = self.colours = None
        self.window = Gtk.ApplicationWindow(application=app, title=_('Calendar'), resizable=False)
        self.window.set_decorated(False)
        if shell is None:
            self.window.set_position(Gtk.WindowPosition.MOUSE)
        init_layer(self.window, shell, IDENTITY)
        self.position = PanelPosition(self.window, shell, 348, fit=self.fit)
        self.window.connect('key-press-event', self.key)
        self.window.connect('destroy', self.destroy)

        self.screen = self.window.get_screen()
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(self.screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        frame = vertical(0)
        frame.set_name(PANEL_ID)
        self.window.add(frame)
        body = vertical(12)
        self.view = scroll(body)
        # A very narrow logical output can scroll the grid without clipping the window.
        self.view.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        frame.add(self.view)

        header = Gtk.Box(spacing=8)
        clock = vertical(1)
        self.clock = label(style='clock', wrap=True)
        self.date = label(style='muted', wrap=True)
        clock.pack_start(self.clock, False, False, 0)
        clock.pack_start(self.date, False, False, 0)
        header.pack_start(clock, True, True, 0)
        close = button(_('Close'), self.window.destroy, glyph='window-close-symbolic')
        close.set_valign(Gtk.Align.START)
        header.pack_end(close, False, False, 0)
        body.pack_start(header, False, False, 0)

        card = vertical(7)
        card.get_style_context().add_class('card')
        body.pack_start(card, False, False, 0)
        nav = Gtk.Box(spacing=4)
        nav.get_style_context().add_class('navigation')
        self.month = label(style='section', wrap=True)
        self.month.set_xalign(.5)
        self.month.set_justify(Gtk.Justification.CENTER)
        self.previous_year = button(_('Previous year'), lambda: self.move(-12), glyph='go-first-symbolic')
        self.previous_month = button(_('Previous month'), lambda: self.move(-1), glyph='go-previous-symbolic')
        self.next_month = button(_('Next month'), lambda: self.move(1), glyph='go-next-symbolic')
        self.next_year = button(_('Next year'), lambda: self.move(12), glyph='go-last-symbolic')
        for control in (self.previous_year, self.previous_month, self.month, self.next_month, self.next_year):
            expand = control is self.month
            nav.pack_start(control, expand, expand, 0)
        card.pack_start(nav, False, False, 0)
        self.grid = MonthGrid(self.now().date(), self.show_month)
        self.grid.get_accessible().set_name(_('Calendar'))
        self.show_month()
        card.pack_start(self.grid, False, False, 0)

        footer = Gtk.Box()
        self.today_button = button(_('Today'), self.go_today)
        footer.pack_end(self.today_button, False, False, 0)
        body.pack_start(footer, False, False, 0)

        self.refresh()
        self.go_today()
        frame.show_all()
        self.fit()
        self.monitor_signal = self.screen.connect('monitors-changed', self.monitors_changed)
        self.timer = GLib.timeout_add(1000, self.refresh)

    def monitors_changed(self, *_):
        if self.position.shell and self.window.get_mapped():
            self.position.present()
        else:
            self.fit()

    def fit(self, monitor=None):
        if monitor is None:
            display = self.window.get_display()
            areas = [display.get_monitor(index).get_geometry() for index in range(display.get_n_monitors())]
        else:
            areas = [monitor.get_geometry()]
        width, height = panel_size(min((area.width for area in areas), default=368),
                                   min((area.height for area in areas), default=494))
        self.view.set_min_content_height(min(44, height))
        self.view.set_max_content_height(height)
        self.position.width = width
        frame = self.window.get_child()
        if width < 315:
            frame.get_style_context().add_class('compact')
        else:
            frame.get_style_context().remove_class('compact')
        self.grid.set_column_spacing(4 if width < 315 else 10)
        _minimum, natural = frame.get_preferred_height_for_width(width)
        self.window.set_size_request(width, -1)
        self.window.set_default_size(width, natural)
        self.window.resize(width, natural)
        return width

    def refresh(self):
        stamp = self.now()
        self.clock.set_text(stamp.strftime('%X'))
        day = stamp.date()
        if day != self.today:
            following = self.today and self.grid.month == self.today.replace(day=1)
            self.today = day
            self.grid.today = day
            self.date.set_text(full_date(day))
            if following:
                self.go_today()
            else:
                self.grid.restyle()
        self.paint()
        return GLib.SOURCE_CONTINUE

    def paint(self):
        colours = palette(os.environ, Path.home())
        if colours == self.colours:
            return
        self.colours = colours
        style = f'''
        #{PANEL_ID} .clock {{ font-size: 2.45em; font-weight: bold; font-feature-settings: "tnum"; }}
        #{PANEL_ID}.compact .clock {{ font-size: 1.75em; }}
        #{PANEL_ID} .section {{ font-size: 1.05em; }}
        #{PANEL_ID} .navigation button {{ padding: 3px 4px; min-width: 20px; }}
        #{PANEL_ID} .calendar-weekday {{ color: {colours['foreground_muted']}; padding: 5px 0; }}
        #{PANEL_ID} button.calendar-day {{
          background: transparent; background-image: none; box-shadow: none; outline-style: none; transition: none;
          border: 2px solid transparent; border-radius: 999px;
          min-width: 24px; min-height: 24px; padding: 0;
          font-size: 1.12em; font-feature-settings: "tnum";
        }}
        #{PANEL_ID}.compact button.calendar-day {{ min-width: 22px; min-height: 22px; }}
        #{PANEL_ID} button.calendar-day:hover {{ background-color: rgba(144, 144, 144, 0.24); }}
        #{PANEL_ID} button.calendar-day.adjacent label {{ color: alpha({colours['foreground_muted']}, 0.60); }}
        #{PANEL_ID} button.calendar-day.today {{ background-color: {colours['accent']}; }}
        #{PANEL_ID} button.calendar-day.today label {{ color: {colours['background']}; }}
        #{PANEL_ID} button.calendar-day.selected {{ border-color: {colours['accent']}; }}
        #{PANEL_ID} button.calendar-day.today.selected {{
          box-shadow: inset 0 0 0 1px alpha({colours['background']}, 0.6);
        }}
        #{PANEL_ID} button.calendar-day:focus {{
          box-shadow: inset 0 0 0 2px {colours['foreground']};
        }}
        #{PANEL_ID} button.calendar-day.today:focus {{
          box-shadow: inset 0 0 0 2px {colours['background']};
        }}
        '''.encode()
        self.provider.load_from_data(css(colours, IDENTITY, PANEL_ID) + style)

    def show_month(self):
        title = self.grid.month.strftime('%OB %Y')
        self.month.set_text(title[:1].upper() + title[1:])

    def move(self, offset):
        month = self.grid.month
        self.grid.set_month(shift_month(month.year, month.month, offset))

    def go_today(self):
        self.today = self.now().date()
        self.grid.today = self.today
        self.date.set_text(full_date(self.today))
        self.grid.set_month(self.today.replace(day=1), self.today)

    def key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.window.destroy()
            return True
        return False

    def destroy(self, _window):
        self.position.close()
        self.screen.disconnect(self.monitor_signal)
        GLib.source_remove(self.timer)
        Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)
