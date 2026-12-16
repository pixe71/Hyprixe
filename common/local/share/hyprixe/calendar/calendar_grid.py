"""Square day cells and keyboard navigation for the GTK month grid."""

from calendar import day_abbr, monthrange

from gi.repository import Gdk, GLib, Gtk

from calendar_dates import first_weekday, full_date, month_cells, shift_month


ARROWS = {
    Gdk.KEY_Left: -1, Gdk.KEY_KP_Left: -1, Gdk.KEY_Right: 1, Gdk.KEY_KP_Right: 1,
    Gdk.KEY_Up: -7, Gdk.KEY_KP_Up: -7, Gdk.KEY_Down: 7, Gdk.KEY_KP_Down: 7,
}


class MonthGrid(Gtk.Grid):
    def __init__(self, today, month_changed):
        super().__init__(column_homogeneous=True, column_spacing=10, row_spacing=3, halign=Gtk.Align.CENTER)
        self.week_start = first_weekday()
        self.month_changed = month_changed
        self.today = today
        self.month = today.replace(day=1)
        self.selected = today
        self.focus_cell = None
        self.buttons = []
        for column in range(7):
            weekday = Gtk.Label(label=day_abbr[(self.week_start + column) % 7])
            weekday.get_style_context().add_class('calendar-weekday')
            self.attach(weekday, column, 0, 1, 1)
        for index in range(42):
            cell = Gtk.Button(can_focus=False, focus_on_click=False, halign=Gtk.Align.CENTER,
                              valign=Gtk.Align.CENTER)
            cell.get_style_context().add_class('calendar-day')
            cell.connect('clicked', self.activate_day, index)
            cell.connect('key-press-event', self.arrow_key, index)
            cell.add_events(Gdk.EventMask.SCROLL_MASK)
            cell.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [], Gdk.DragAction.COPY)
            cell.drag_source_add_text_targets()
            cell.connect('drag-data-get', self.export_day, index)
            self.buttons.append(cell)
            self.attach(cell, index % 7, index // 7 + 1, 1, 1)
        self.connect('scroll-event', self.scroll_month)
        self.drag_dest_set(Gtk.DestDefaults.MOTION, [], Gdk.DragAction.COPY)
        self.drag_dest_add_text_targets()
        self.connect('drag-drop', self.request_day)
        self.connect('drag-data-received', self.receive_day)
        self.populate()

    def populate(self, *, take_focus=False):
        self.dates = month_cells(self.month, self.week_start)
        for day, cell in zip(self.dates, self.buttons):
            cell.set_label(str(day.day) if day else '')
            cell.get_accessible().set_name(full_date(day) if day else '')
            cell.set_sensitive(day is not None)
            set_class(cell, 'adjacent', day is None or day.month != self.month.month)
        self.restyle()
        self.focus_day(self.dates.index(self.selected or self.month), take_focus)

    def restyle(self):
        for day, cell in zip(self.dates, self.buttons):
            set_class(cell, 'today', day == self.today)
            set_class(cell, 'selected', day is not None and day == self.selected)

    def set_month(self, month, selected=None):
        window = self.get_toplevel()
        take_focus = isinstance(window, Gtk.Window) and window.get_focus() in self.buttons
        self.selected = selected
        if month == self.month:
            self.restyle()
            self.focus_day(self.dates.index(selected or month), take_focus)
            return
        self.month = month
        self.populate(take_focus=take_focus)
        self.month_changed()

    def focus_day(self, index, take_focus):
        cell = self.buttons[index]
        previous = self.focus_cell
        cell.set_can_focus(True)
        if take_focus:
            cell.grab_focus()
        if previous is not None and previous != cell:
            previous.set_can_focus(False)
        self.focus_cell = cell

    def activate_day(self, _cell, index):
        day = self.dates[index]
        if day is None:
            return
        self.set_month(day.replace(day=1), day)
        self.focus_day(self.dates.index(day), True)

    def browse(self, offset):
        month = shift_month(self.month.year, self.month.month, offset)
        day = None
        if self.selected:
            day = month.replace(day=min(self.selected.day, monthrange(month.year, month.month)[1]))
        self.set_month(month, day)

    def arrow_key(self, _cell, event, index):
        offset = ARROWS.get(event.keyval)
        if offset is None:
            return False
        horizontal = abs(offset) == 1
        if horizontal and self.get_direction() == Gtk.TextDirection.RTL:
            offset = -offset
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            self.browse(offset if horizontal else offset // 7 * 12)
        elif horizontal or 0 <= index + offset < len(self.dates):
            target = max(0, min(index + offset, len(self.dates) - 1))
            if self.dates[target] is not None:
                self.focus_day(target, True)
        return True

    def scroll_month(self, _grid, event):
        if event.direction not in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            return False
        self.browse(-1 if event.direction == Gdk.ScrollDirection.UP else 1)
        return True

    def export_day(self, _cell, _context, data, _info, _time, index):
        if day := self.dates[index]:
            data.set_text(day.strftime('%x'), -1)

    def request_day(self, _grid, context, _x, _y, stamp):
        target = self.drag_dest_find_target(context, None)
        if target is None:
            return False
        self.drag_get_data(context, target, stamp)
        return True

    def receive_day(self, _grid, context, _x, _y, data, _info, stamp):
        Gtk.drag_finish(context, self.select_dropped_day(data.get_text()), False, stamp)

    def select_dropped_day(self, text):
        parsed = GLib.Date.new()
        if text:
            parsed.set_parse(text)
        if not parsed.valid():
            return False
        # With Gtk.Calendar's header hidden, a drop selected only the day.
        day = parsed.get_day()
        selected = self.month.replace(day=day) if day <= monthrange(self.month.year, self.month.month)[1] else None
        self.set_month(self.month, selected)
        return True


def set_class(widget, name, enabled):
    style = widget.get_style_context()
    if enabled:
        style.add_class(name)
    else:
        style.remove_class(name)
