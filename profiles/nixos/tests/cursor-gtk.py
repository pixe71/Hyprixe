"""GTK cursor shapes for the graphical NixOS test on Wayland and XWayland."""

import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

shape = sys.argv[1]
window = Gtk.Window(title="Hyprixe GTK cursor probe " + shape)
window.connect("destroy", Gtk.main_quit)
window.add(Gtk.Label(label=shape))
window.connect(
    "realize", lambda item: item.get_window().set_cursor(
        Gdk.Cursor.new_from_name(item.get_display(), shape)
    )
)
window.show_all()
Gtk.main()
