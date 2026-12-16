"""Shared GTK widgets and placement for desktop panels."""

import json
import os

from gi.repository import Gio, GLib, Gtk, Pango

from hyprixe_panel import placement


def init_layer(window, shell, identity):
    window.get_style_context().add_class(identity)
    if not shell:
        return
    window.set_decorated(False)
    shell.init_for_window(window)
    shell.set_namespace(window, identity)
    shell.set_layer(window, shell.Layer.TOP)
    for edge in (shell.Edge.TOP, shell.Edge.RIGHT):
        shell.set_anchor(window, edge, True)
    shell.set_margin(window, shell.Edge.TOP, 8)
    shell.set_margin(window, shell.Edge.RIGHT, 10)
    keyboard = shell.KeyboardMode.ON_DEMAND if shell.get_protocol_version() >= 4 else shell.KeyboardMode.EXCLUSIVE
    shell.set_keyboard_mode(window, keyboard)


class PanelPosition:
    def __init__(self, window, shell, width, *, fit=None):
        self.window, self.shell, self.width = window, shell, width
        self.fit = fit
        self.request = None
        self.closed = False

    def close(self):
        self.closed = True
        if self.request:
            self.request.cancel()

    def present(self):
        if self.request:
            return
        if self.shell is None or not os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):
            self.window.present()
            return
        try:
            process = Gio.Subprocess.new(['hyprctl', '-j', 'cursorpos'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self.window.present()
            return
        cancel = Gio.Cancellable()
        self.request = cancel

        def expire():
            process.force_exit()
            cancel.cancel()
            return False

        def located(_process, result):
            if not cancel.is_cancelled():
                GLib.source_remove(timeout)
            self.request = None
            if self.closed:
                return
            try:
                _, output, _error = process.communicate_utf8_finish(result)
                point = json.loads(output)
                display = self.window.get_display()
                monitors = (display.get_monitor(index) for index in range(display.get_n_monitors()))
                bounds = tuple((item, item.get_geometry()) for item in monitors)
                monitor, margin = placement(bounds, point['x'], point['y'], self.width)
                if monitor and self.fit:
                    self.width = self.fit(monitor)
                    _, margin = placement(bounds, point['x'], point['y'], self.width)
                if monitor and monitor != self.shell.get_monitor(self.window):
                    self.shell.set_monitor(self.window, monitor)
                self.shell.set_margin(self.window, self.shell.Edge.RIGHT, margin)
            except (GLib.Error, ValueError, TypeError, KeyError):
                pass
            self.window.present()

        timeout = GLib.timeout_add(450, expire)
        process.communicate_utf8_async(None, cancel, located)


def label(text='', style=None, wrap=False):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.get_style_context().add_class(style)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(40)
    else:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
    return widget


def icon(name, accent=False):
    image = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.MENU)
    if accent:
        image.get_style_context().add_class('accent')
    return image


def button(text, action, *, glyph=None, style=None):
    widget = Gtk.Button(label=text) if glyph is None else Gtk.Button(image=icon(glyph))
    if glyph:
        widget.set_tooltip_text(text)
        widget.get_accessible().set_name(text)
    if style:
        widget.get_style_context().add_class(style)
    widget.connect('clicked', lambda *_: action())
    return widget


def vertical(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def scroll(child, minimum=44, maximum=218):
    view = Gtk.ScrolledWindow()
    view.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    view.set_propagate_natural_height(True)
    view.set_min_content_height(minimum)
    view.set_max_content_height(maximum)
    view.add(child)
    return view

