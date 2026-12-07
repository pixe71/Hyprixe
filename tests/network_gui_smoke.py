#!/usr/bin/env python3
"""Exercise the actual GTK network panel on Wayland using simulated networks."""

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
sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe/network'))
sys.path.insert(0, str(ROOT / 'common/locale'))
from hyprixe_i18n import _, ngettext
from ip_config import EditableProfile, Family, IPProfile
from ip_transaction import boot_time
from model import (AccessPoint, Interface, Profile, State, OPEN, WPA2, WPA3, TRANSITION,
                   DEFAULT_COLOURS, group_networks)
from ui import Panel


ACCESS_POINTS = [
    AccessPoint('/ap/home', 'Maison Fibre'.encode(), TRANSITION, 94, 5180, active=True, profile='home'),
    AccessPoint('/ap/cafe', 'Café <Place & Jardin>'.encode(), WPA3, 83, 5955),
    AccessPoint('/ap/cafe2', 'Café <Place & Jardin>'.encode(), WPA3, 59, 5180),
    AccessPoint('/ap/studio', b'Atelier 5 GHz', WPA2, 70, 5200),
    AccessPoint('/ap/invites', 'Invités'.encode(), OPEN, 50, 2437),
]
WIFI = Interface('/wifi', 'wlan0', True, True, 'activated', '02:FF:3A:7E:05:1A',
                 ('192.0.2.14/24',), ('2001:db8:20::14/64',), profile='home',
                 access_point=ACCESS_POINTS[0])
ETHERNET = Interface('/ethernet', 'enp3s0', False, True, 'disconnected', '02:FF:3A:7E:05:1B')
SAVED = Profile('home', 'Maison Fibre', ACCESS_POINTS[0].ssid, WPA2, False, True, (WIFI.path,), True)


class FixtureTransaction:
    confirming = False

    def __init__(self, ready, finished):
        self.ready, self.finished = ready, finished

    def start(self):
        self.ready(boot_time() + 30)

    def keep(self):
        self.confirming = True
        self.finished(None)

    def abort(self, error=None):
        self.finished(error)


class FixtureBackend:
    def __init__(self):
        self.state = State('running', True, True, (WIFI, ETHERNET), WIFI.path,
                           group_networks(ACCESS_POINTS), (SAVED,))
        self.requests = []
        self.edits = []

    def start(self):
        self.changed(self.state)

    def close(self):
        pass

    def update(self, **changes):
        self.state = replace(self.state, **changes)
        self.changed(self.state)

    def scan(self, _path, done):
        done(None)

    def connect(self, path, ssid, security, *, hidden, password, remember, done, **_kwargs):
        self.requests.append((path, ssid, security, hidden, bool(password), remember))
        done('L’authentification Wi-Fi a échoué.', True)

    def delete(self, uuid, done):
        self.update(profiles=tuple(profile for profile in self.state.profiles if profile.uuid != uuid))
        done(None)

    def editable_profiles(self, path):
        return (EditableProfile('home', 'Maison Fibre', path, 12,
                                IPProfile(Family('auto'), Family('auto'), True)),)

    def ip_transaction(self, profile, settings, ready, finished):
        self.edits.append((profile, settings))
        return FixtureTransaction(ready, finished)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Save three captures using grim on a single 1280×720 output')
    args = parser.parse_args()
    fixture = FixtureBackend()
    app = Gtk.Application(application_id='org.hyprixe.TestNetwork')
    failed = []
    with tempfile.TemporaryDirectory() as work:
        os.environ['XDG_CACHE_HOME'] = work
        path = Path(work) / 'hyprixe/theme/current/palette.json'
        path.parent.mkdir(parents=True)

        def capture(panel, name):
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                width, height = panel.window.get_size()
                geometry = f'{1280 - width - 18},0 {width + 18}x{height + 16}'
                subprocess.run(['grim', '-g', geometry, str(args.output / name)], check=True)

        def verify_confirmation(panel):
            try:
                assert panel.title.get_text() == _('Confirm IP settings')
                assert ngettext('Automatic rollback in {seconds} second',
                                'Automatic rollback in {seconds} seconds', 30).format(seconds=30) == (
                                    panel.form_body.get_children()[1].get_text())
                capture(panel, 'ip-confirmation.png')
                panel.form_body.get_children()[-1].get_children()[1].emit('clicked')
                assert not panel.busy and panel.stack.get_visible_child_name() == 'details'
                panel.close()
            except Exception:
                failed.append(traceback.format_exc())
                app.quit()
            return False

        def verify_editor(panel):
            try:
                capture(panel, 'ip-editor.png')
                panel.apply_ip()
                assert fixture.edits[0][1].ipv4 == Family(
                    'manual', (('192.0.2.45', 24),), '192.0.2.1', ('192.0.2.53',))
                assert fixture.edits[0][1].ipv6 == Family('auto')
                GLib.timeout_add(200, verify_confirmation, panel)
            except Exception:
                failed.append(traceback.format_exc())
                app.quit()
            return False

        def verify(panel):
            try:
                assert panel.active_name.get_text() == 'Maison Fibre'
                assert len(panel.networks.rows) == 3
                assert panel.toggle.get_sensitive() and panel.toggle.get_active()
                row = panel.networks.rows[(ACCESS_POINTS[1].ssid, WPA3)]
                assert row.title.get_text() == 'Café <Place & Jardin>'
                capture(panel, 'preview.png')
                colours = dict(DEFAULT_COLOURS, accent='#f3bde5', selection='#655782')
                path.write_text(json.dumps(colours))
                panel.paint()
                assert panel.colours == colours
                assert panel.networks.rows[(ACCESS_POINTS[1].ssid, WPA3)] is row
                panel.hidden()
                assert not panel.password.get_visibility()
                assert not panel.password_row.get_visible()
                panel.ssid.set_text('Maison <&> masquée')
                panel.security.set_active_id(WPA3)
                panel.password.set_text('fixture-password')
                panel.reveal_password()
                assert panel.password.get_visibility()
                panel.reveal_password()
                assert not panel.password.get_visibility()
                panel.submit()
                assert fixture.requests == [(WIFI.path, 'Maison <&> masquée'.encode(), WPA3, True, True, True)]
                assert panel.password.get_text() == '' and panel.retry_button.get_visible()
                panel.back()
                panel.choose_profile('home')
                panel.confirm_forget('home')
                assert len(fixture.state.profiles) == 1
                panel.forget('home')
                assert fixture.state.profiles == ()
                assert panel.stack.get_visible_child_name() == 'saved'
                panel.back()
                fixture.update(wifi=False, interfaces=(replace(WIFI, state='disconnected', access_point=None), ETHERNET))
                assert not panel.toggle.get_active() and not panel.hidden_button.get_sensitive()
                fixture.update(service='missing', interfaces=(), networks=(), selected='')
                assert 'NetworkManager' in panel.active_status.get_text()
                fixture.update(service='running', wifi=True, interfaces=(WIFI, ETHERNET), selected=WIFI.path)
                panel.show_details()
                panel.choose_ip_profile(WIFI.path)
                editor = panel.ip_editor
                assert not editor.ipv4.address[1].get_visible()
                assert editor.ipv4.dns[1].get_visible()
                editor.ipv4.mode.set_active_id('manual')
                editor.ipv4.address[1].set_text('999.0.2.45')
                editor.ipv4.prefix[1].set_text('255.255.255.0')
                panel.apply_ip()
                assert panel.alert.get_visible() and not fixture.edits
                editor.ipv4.normalize_prefix()
                assert editor.ipv4.prefix[1].get_text() == '/24'
                editor.ipv4.address[1].set_text('192.0.2.45')
                editor.ipv4.gateway[1].set_text('192.0.2.1')
                editor.ipv4.dns[1].set_text('192.0.2.53')
                panel.notice()
                GLib.timeout_add(250, verify_editor, panel)
            except Exception:
                failed.append(traceback.format_exc())
                app.quit()
            return False

        def activate(application):
            panel = Panel(application, GtkLayerShell if GtkLayerShell.is_supported() else None, fixture)
            panel.present()
            GLib.timeout_add(850, verify, panel)

        app.connect('activate', activate)
        app.run([sys.argv[0]])
    if failed:
        print(failed[0], file=sys.stderr)
        return 1
    print('GTK network panel passed with simulated NetworkManager state.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
