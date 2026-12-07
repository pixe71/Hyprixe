#!/usr/bin/env python3
"""Render the real GTK panel on Wayland with a simulated BlueZ service."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import traceback

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import Gio, GLib, Gtk, GtkLayerShell

from bluetooth_fixture import FixtureBlueZ, PHONE, PLAYER


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'common/locale'), str(ROOT / 'common/local/share/hyprixe/bluetooth'),
                str(ROOT / 'common/local/share/hyprixe/panels')]
from bt_backend import BlueZ
from bt_ui import Panel
from hyprixe_panel import application_id
from hyprixe_i18n import _


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='directory for screenshots')
    args = parser.parse_args()
    if not GtkLayerShell.is_supported():
        parser.error('run this test in a Wayland session with layer shell')
    args.output.mkdir(parents=True, exist_ok=True)

    display_env = {key: os.environ[key] for key in ('WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DISPLAY')
                   if key in os.environ}
    bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
    bus.up()
    os.environ.update(display_env)
    service = FixtureBlueZ(bus.get_bus_address())
    app = Gtk.Application(application_id=application_id(os.environ, 'BluetoothSmoke'))
    outcome = []

    def activate(application):
        panel = Panel(application, GtkLayerShell,
                      backend_factory=lambda *values: BlueZ(*values, address=bus.get_bus_address()))
        panel.present()
        phases = iter(('main', 'details', 'request', 'finish'))

        def capture(name, next_action):
            def do_capture():
                try:
                    width, height = panel.window.get_size()
                    assert 380 <= width <= 475 and height <= 640, (name, width, height)
                    for child in (panel.title, panel.status, panel.prompt_text, panel.code, panel.unavailable):
                        if child.is_visible() and child.get_mapped():
                            layout_width, _layout_height = child.get_layout().get_pixel_size()
                            assert layout_width <= child.get_allocated_width(), child.get_text()
                    subprocess.run(['grim', str(args.output / f'{name}.png')], check=True, timeout=5)
                    next_action()
                except Exception:
                    outcome.append(traceback.format_exc())
                    panel.window.destroy()
                return False
            GLib.timeout_add(260, do_capture)

        def advance():
            try:
                phase = next(phases)
                if phase == 'main':
                    assert panel.title.get_text() == _('Bluetooth')
                    assert panel.sections[0].rows[PLAYER].battery.get_text() == '84%'
                    capture(phase, advance)
                elif phase == 'details':
                    panel.open_device(PLAYER)
                    assert panel.title.get_text() == _('Device details')
                    capture(phase, advance)
                elif phase == 'request':
                    panel.open_device(PHONE)
                    panel.device_action()
                    GLib.timeout_add(300, capture_request)
                else:
                    panel.backend.agent.answer(True)
                    GLib.timeout_add(250, finish)
            except Exception:
                outcome.append(traceback.format_exc())
                panel.window.destroy()

        def capture_request():
            if not panel.prompt or panel.code.get_text() != '023107':
                outcome.append('Expected the numeric comparison prompt before accepting pairing.')
                panel.window.destroy()
            else:
                capture('request', advance)
            return False

        def finish():
            if not panel.selected_device() or not panel.selected_device().paired:
                outcome.append('Pairing state did not update after confirmation.')
            panel.window.destroy()
            return False

        def ready():
            if panel.state.status == 'ready':
                advance()
                return False
            return not panel.closed

        def expire():
            if not panel.closed:
                outcome.append('GTK Bluetooth smoke test timed out.')
                panel.window.destroy()
            return False

        GLib.timeout_add(50, ready)
        GLib.timeout_add_seconds(8, expire)

    app.connect('activate', activate)
    try:
        status = app.run([])
    finally:
        service.close()
        # Gtk.Application uses its own shared session connection. Tear down only
        # after its process exits, to avoid interrupting app deregistration.
        bus.stop()
    if outcome:
        print('\n'.join(outcome), file=sys.stderr)
        return 1
    print('GTK device lists, details and explicit numeric pairing rendered.')
    return status


if __name__ == '__main__':
    sys.exit(main())
