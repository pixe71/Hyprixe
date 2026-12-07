import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from dataclasses import replace


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / 'common/local/share/hyprixe/network'
sys.path.insert(0, str(RESOURCES))
sys.path.insert(0, str(ROOT / 'common/locale'))
from backend import NMBackend, describe_failure, new_connection
from ip_config import (EditableProfile, Family, IPProfile, family_from_form, parse_dns,
                       parse_prefix, patch_connection, read_profile)
from ip_transaction import IPTransaction
from hyprixe_i18n import _
from model import (AccessPoint, DEFAULT_COLOURS, OPEN, WPA2, WPA3, TRANSITION, OWE, ENTERPRISE, WEP,
                   State, application_id, group_networks, palette, placement, security_kind, ssid_bytes,
                   ssid_label, valid_password)


class NetworkModelTests(unittest.TestCase):
    def test_strongest_ap_per_ssid_and_security_prefers_compatible_saved_route(self):
        first = AccessPoint('/a', b'Cafe', WPA2, 78, 5180)
        saved = AccessPoint('/b', b'Cafe', WPA2, 45, 2412, profile='known')
        unrelated = AccessPoint('/c', b'Cafe', OPEN, 95, 2432)
        active = AccessPoint('/d', b'Home', TRANSITION, 21, 2412, active=True)
        hidden = AccessPoint('/e', b'', WPA3, 100, 5955)
        networks = group_networks([first, saved, active, unrelated, hidden])
        self.assertEqual([(network.strongest, network.target) for network in networks],
                         [(active, active), (unrelated, unrelated), (first, saved)])

    def test_active_ap_does_not_get_replaced_by_a_stronger_one(self):
        active = AccessPoint('/a', b'Cafe', OPEN, 23, 2412, active=True)
        candidate = AccessPoint('/b', b'Cafe', OPEN, 96, 5180)
        self.assertEqual(group_networks([candidate, active])[0].strongest, active)

    def test_special_ssids_are_data_and_identity_is_raw(self):
        name = 'Café <&> : "Routeur" \\'
        self.assertEqual(ssid_label(ssid_bytes(name)), name)
        for value in ('', 'é' * 17, 'abc\0'):
            with self.assertRaises(ValueError):
                ssid_bytes(value)
        different = group_networks([AccessPoint('/1', b'a\xff', WPA2, 75, 5180),
                                    AccessPoint('/2', b'a\xfe', WPA2, 68, 5180)])
        self.assertEqual(len(different), 2)
        self.assertEqual(ssid_label(b'a\nX'), 'a�X')

    def test_security_and_password_variants(self):
        cases = [
            ((False, False, False, False, False, False), OPEN),
            ((True, False, False, False, False, False), WEP),
            ((True, True, False, False, False, True), WPA2),
            ((True, False, True, False, False, True), WPA3),
            ((True, True, True, False, False, True), TRANSITION),
            ((True, False, False, True, False, True), OWE),
            ((True, False, False, False, True, True), ENTERPRISE),
        ]
        for flags, kind in cases:
            with self.subTest(kind=kind):
                self.assertEqual(security_kind(*flags), kind)
        self.assertTrue(valid_password(WPA2, 'ab' * 32))
        self.assertTrue(valid_password(WPA2, 'secret-789'))
        self.assertFalse(valid_password(WPA2, 'short'))
        self.assertTrue(valid_password(WPA3, 'correct-123'))
        self.assertFalse(valid_password(OPEN, 'ignoreme'))

    def test_every_session_has_one_stable_identity(self):
        reference = {'XDG_RUNTIME_DIR': '/var/run/user/1010', 'WAYLAND_DISPLAY': 'wayland-7'}
        self.assertEqual(application_id(reference), application_id(dict(reference, DISPLAY='')))
        self.assertEqual(application_id(reference), application_id(dict(reference, DISPLAY=':1',
            WAYLAND_DISPLAY='/var/run/user/1010/wayland-7')))
        self.assertNotEqual(application_id(reference), application_id(dict(reference, WAYLAND_DISPLAY='wayland-8')))

    def test_placement_targets_pointer_output_even_with_negative_coordinates(self):
        laptop = SimpleNamespace(x=0, y=0, width=1280, height=800)
        external = SimpleNamespace(x=-1920, y=-160, width=1920, height=1080)
        screens = [('laptop', laptop), ('external', external)]
        self.assertEqual(placement(screens, -420, -140), ('external', 220))
        self.assertEqual(placement(screens, 300, 450), ('laptop', 85))
        self.assertEqual(placement(screens, 1278, 24), ('laptop', 10))
        self.assertEqual(placement(screens, 2000, 0), (None, 10))

    def test_wallust_palette_switch_and_invalid_palette_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            cache = home / 'custom'
            environ = {'XDG_CACHE_HOME': str(cache)}
            dynamic = cache / 'hyprixe/theme/current/palette.json'
            dynamic.parent.mkdir(parents=True)
            dynamic.write_text('{')
            self.assertEqual(palette(environ, home), DEFAULT_COLOURS)
            new = dict(DEFAULT_COLOURS, accent='#cc44ee')
            dynamic.write_text(json.dumps(new))
            self.assertEqual(palette(environ, home), new)
            dynamic.unlink()
            self.assertEqual(palette(environ, home), DEFAULT_COLOURS)


class StubCancellable:
    def is_cancelled(self):
        return False


class BackendTests(unittest.TestCase):
    def backend(self):
        nm = Mock()
        nm.ActiveConnectionState = SimpleNamespace(ACTIVATED=2, DEACTIVATING=3, DEACTIVATED=4)
        gio = SimpleNamespace(Cancellable=StubCancellable)
        glib = Mock()
        glib.Error = RuntimeError
        backend = NMBackend(nm, gio, glib, Mock())
        backend.client = Mock()
        backend.client.get_nm_running.return_value = True
        backend.refresh = Mock()
        return backend

    def test_missing_service_and_missing_adapter(self):
        backend = self.backend()
        backend.client.get_nm_running.return_value = False
        self.assertEqual(backend.snapshot(), State(service='missing'))
        backend.client.get_nm_running.return_value = True
        backend.client.wireless_get_enabled.return_value = False
        backend.client.wireless_hardware_get_enabled.return_value = True
        backend.client.get_devices.return_value = []
        backend.client.get_connections.return_value = []
        self.assertEqual(backend.snapshot(), State(service='running', hardware=True))

    def test_radio_passes_boolean_over_async_dbus(self):
        backend = self.backend()
        for enabled in (False, True):
            done = Mock()
            backend.set_wifi(enabled, done)
            backend.glib.Variant.assert_called_with('b', enabled)
            args = backend.client.dbus_set_property.call_args.args
            self.assertEqual(args[2], 'WirelessEnabled')
            args[-1](None, 'reply')
            backend.client.dbus_set_property_finish.assert_called_with('reply')
            done.assert_called_once_with(None)

    def test_open_wpa2_wpa3_and_hidden_use_volatile_new_profiles(self):
        for security, password, hidden in ((OPEN, '', False), (WPA2, 'private-123', False),
                                            (WPA3, 'private-abc', False), (WPA3, 'private-hidden', True)):
            with self.subTest(security=security, hidden=hidden):
                backend = self.backend()
                device = backend.client.get_device_by_path.return_value
                done = Mock()
                with patch('backend.new_connection') as build:
                    backend.connect('/wlan', b'Test', security, password=password, remember=True,
                                    hidden=hidden, done=done)
                build.assert_called_once_with(backend.nm, backend.glib, b'Test', security, password, hidden, True)
                backend.glib.Variant.assert_any_call('s', 'volatile')
                args = backend.client.add_and_activate_connection2.call_args.args
                self.assertEqual(args[:3], (build.return_value, device, None))
                active = Mock()
                active.get_state.return_value = backend.nm.ActiveConnectionState.ACTIVATED
                backend.client.add_and_activate_connection2_finish.return_value = (active, None)
                args[-1](None, 'reply')
                save = active.get_connection.return_value.save_async
                save.assert_called_once()
                save.call_args.args[-1](None, 'saved')
                done.assert_called_once_with(None, False)

    def test_wrong_password_is_retryable_and_never_saved(self):
        backend = self.backend()
        active, device, done = Mock(), Mock(), Mock()
        active.get_state.return_value = backend.nm.ActiveConnectionState.DEACTIVATED
        active.get_state_reason.return_value.value_nick = 'no-secrets'
        device.get_state_reason.return_value.value_nick = 'supplicant-disconnect'
        backend.watch_activation(active, device, True, done)
        self.assertTrue(done.call_args.args[1])
        self.assertEqual(_('Wi-Fi authentication failed. Check the password and try again.'), done.call_args.args[0])
        active.get_connection.assert_not_called()
        self.assertFalse(describe_failure('ip-config-invalid', '')[1])

    def test_saved_activation_disconnect_and_delete_use_existing_objects(self):
        backend = self.backend()
        device = backend.client.get_device_by_path.return_value
        existing = backend.client.get_connection_by_uuid.return_value
        existing.get_setting_wireless.return_value.get_ssid.return_value.get_data.return_value = b'Known'
        done = Mock()
        backend.connect('/wlan', b'Known', WPA2, profile='uuid', done=done)
        args = backend.client.activate_connection_async.call_args.args
        self.assertEqual(args[:3], (existing, device, None))
        active = backend.client.activate_connection_finish.return_value
        active.get_state.return_value = backend.nm.ActiveConnectionState.ACTIVATED
        args[-1](None, 'reply')
        active.get_connection.return_value.save_async.assert_not_called()
        done.assert_called_once_with(None, False)
        backend.disconnect('/wlan', Mock())
        device.disconnect_async.assert_called_once()
        backend.delete('uuid', Mock())
        existing.delete_async.assert_called_once()

    def test_ethernet_reports_carrier_mac_and_both_address_families(self):
        backend = self.backend()
        backend.nm.DeviceWifi = type('DeviceWifi', (), {})
        device = Mock()
        device.get_state.return_value.value_nick = 'activated'
        device.get_ip4_config.return_value.get_addresses.return_value = [
            Mock(get_address=Mock(return_value='192.0.2.1'), get_prefix=Mock(return_value=24))]
        device.get_ip6_config.return_value.get_addresses.return_value = [
            Mock(get_address=Mock(return_value='2001:db8::1'), get_prefix=Mock(return_value=64))]
        device.get_hw_address.return_value = '02:00:00:00:00:01'
        device.get_carrier.return_value = True
        device.get_path.return_value = 'pci-0000:01:00.0'
        backend.nm.Object.get_path.return_value = '/org/freedesktop/NetworkManager/Devices/2'
        status = backend.interface(device)
        self.assertEqual(status.path, '/org/freedesktop/NetworkManager/Devices/2')
        self.assertFalse(status.wifi)
        self.assertTrue(status.carrier)
        self.assertEqual(status.ipv4, ('192.0.2.1/24',))
        self.assertEqual(status.ipv6, ('2001:db8::1/64',))
        self.assertEqual(status.mac, '02:00:00:00:00:01')


class NativeLibnmTests(unittest.TestCase):
    def test_libnm_accepts_open_personal_and_hidden_profiles(self):
        try:
            import gi
            gi.require_version('NM', '1.0')
            from gi.repository import GLib, NM
        except (ImportError, ValueError):
            self.skipTest('libnm introspection not available')
        for security, password, hidden in ((OPEN, '', False), (WPA2, 'correct-789', False),
                                            (WPA3, 'certain-123', True), (OWE, '', False)):
            with self.subTest(security=security, hidden=hidden):
                ssid = 'Café <&>'.encode()
                conn = new_connection(NM, GLib, ssid, security, password, hidden, True)
                self.assertTrue(conn.verify())
                wireless = conn.get_setting_wireless()
                self.assertEqual(bytes(wireless.get_ssid().get_data()), ssid)
                self.assertEqual(wireless.get_hidden(), hidden)
                self.assertTrue(conn.get_setting_connection().get_autoconnect())
                if security != OPEN:
                    secret = conn.get_setting_wireless_security()
                    self.assertEqual(secret.get_key_mgmt(), security)
                    self.assertEqual(secret.get_psk() or '', password)

    def test_ip_patch_preserves_wireless_credentials_and_unedited_settings(self):
        try:
            import gi
            gi.require_version('NM', '1.0')
            from gi.repository import GLib, NM
        except (ImportError, ValueError):
            self.skipTest('libnm introspection not available')
        source = new_connection(NM, GLib, b'Test', WPA2, 'fixture-psk', False, True)
        ipv4 = NM.SettingIP4Config.new()
        ipv4.props.method = 'manual'
        ipv4.props.route_metric = 191
        ipv4.add_dns_search('home.arpa')
        ipv4.add_address(NM.IPAddress.new(socket.AF_INET, '192.0.2.15', 24))
        secondary = NM.IPAddress.new(socket.AF_INET, '192.0.2.16', 24)
        secondary.set_attribute('label', GLib.Variant('s', 'lan:1'))
        ipv4.add_address(secondary)
        source.add_setting(ipv4)

        before = read_profile(source)
        after = replace(before, ipv4=family_from_form(4, before.ipv4, 'manual', '192.0.2.21', '255.255.255.0',
                                                      '192.0.2.1', '192.0.2.53', False),
                        ipv6=Family('disabled'), autoconnect=False)
        candidate = patch_connection(NM, source, before, after, autoconnect=True)
        self.assertTrue(candidate.verify())
        self.assertEqual(read_profile(source), before)
        self.assertEqual(read_profile(candidate), after)
        self.assertEqual(candidate.get_setting_wireless_security().get_psk(), 'fixture-psk')
        self.assertEqual(candidate.get_setting_ip4_config().get_route_metric(), 191)
        self.assertEqual(candidate.get_setting_ip4_config().get_dns_search(0), 'home.arpa')
        self.assertEqual(candidate.get_setting_ip4_config().get_address(1).get_attribute('label').unpack(), 'lan:1')
        self.assertNotIn('psk', candidate.to_dbus(NM.ConnectionSerializationFlags.NO_SECRETS)
                         .unpack()['802-11-wireless-security'])

    @unittest.skipUnless(hasattr(os, 'geteuid') and os.geteuid() == 0,
                         'root refusal exercised in a root test environment')
    def test_root_cannot_launch_gui(self):
        result = subprocess.run([sys.executable, str(ROOT / 'common/local/bin/hyprixe-network')],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertIn('session', result.stderr)


class IPModelTests(unittest.TestCase):
    def test_ipv4_mask_cidr_and_dns_validation(self):
        for value, prefix in (('24', 24), ('/24', 24), ('255.255.255.0', 24), ('0.0.0.0', 0),
                              ('255.255.255.255', 32)):
            self.assertEqual(parse_prefix(value, 4), prefix)
        for value in ('0.0.0.255', '255.0.255.0', '255.255.255.1', '/33', '-1', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_prefix(value, 4)
        self.assertEqual(parse_dns('192.0.2.53, 198.51.100.4\n192.0.2.53', 4),
                         ('192.0.2.53', '198.51.100.4'))
        for value in ('203.0.999.10', 'example.com', '::1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_dns(value, 4)

    def test_dhcp_to_manual_back_and_dns_override(self):
        dhcp = Family('auto')
        manual = family_from_form(4, dhcp, 'manual', '192.0.2.8/23', '/24', '192.0.2.1', '', False)
        self.assertEqual(manual, Family('manual', (('192.0.2.8', 23),), '192.0.2.1'))
        override = family_from_form(4, manual, 'auto', '192.0.2.8', '/23', '192.0.2.1', '192.0.2.53', True)
        self.assertEqual(override, Family('auto', dns=('192.0.2.53',), ignore_auto_dns=True))
        existing = Family('auto', (('192.0.2.63', 24),), '192.0.2.1', ('dns+tls://192.0.2.53',))
        self.assertEqual(family_from_form(4, existing, 'auto', '', '', '', 'dns+tls://192.0.2.53', False),
                         existing)

    def test_ipv6_manual_and_disabled_validation(self):
        old = Family('auto')
        ip6 = family_from_form(6, old, 'manual', '2001:DB8::A', '/64', 'fe80::1', '2001:db8::53', False)
        self.assertEqual(ip6, Family('manual', (('2001:db8::a', 64),), 'fe80::1', ('2001:db8::53',)))
        self.assertEqual(family_from_form(6, ip6, 'disabled', '', '', '', '', False), Family('disabled'))
        for address, prefix, gateway in (('192.0.2.8', '64', ''), ('::1', '129', ''),
                                         ('::1', '64', 'fe80::1%wlan0'), ('::1', '64', '192.0.2.1')):
            with self.subTest(address=address, prefix=prefix, gateway=gateway), self.assertRaises(ValueError):
                family_from_form(6, old, 'manual', address, prefix, gateway, '', False)


class IPTransactionTests(unittest.TestCase):
    def transaction(self):
        backend = Mock()
        backend.cancel.is_cancelled.return_value = False
        backend.glib.Error = RuntimeError
        settings = IPProfile(Family('auto'), Family('auto'), True)
        edit = EditableProfile('test', 'Fixture', '/fixture', 53, settings)
        return IPTransaction(backend, edit, replace(settings, ipv4=Family('manual')), Mock(), Mock())

    def test_checkpoint_permission_denial_leaves_device_and_profile_untouched(self):
        transaction = self.transaction()
        previous = Mock(get_uuid=Mock(return_value='test'))
        transaction.device, transaction.profile = Mock(), Mock()
        transaction.active_unchanged = Mock(return_value=True)
        transaction.backend.error_message.return_value = 'Autorisation refusée'
        transaction.client.checkpoint_create_finish.side_effect = RuntimeError('fixture policy denies request')
        with patch('ip_transaction.patch_connection'):
            transaction.prepare((previous, 23))
        transaction.client.checkpoint_create.call_args.args[-1](None, 'reply')
        transaction.finished.assert_called_once_with('Autorisation refusée')
        transaction.device.reapply_async.assert_not_called()
        transaction.profile.update2.assert_not_called()

    def test_expired_confirmation_rolls_back_instead_of_saving(self):
        transaction = self.transaction()
        transaction.preview_valid = Mock(return_value=False)
        transaction.abort = Mock()
        transaction.keep()
        transaction.abort.assert_called_once()
        transaction.client.checkpoint_adjust_rollback_timeout.assert_not_called()

    def test_update_serializes_no_secrets_and_guards_profile_version(self):
        transaction = self.transaction()
        transaction.saved, transaction.profile = Mock(), Mock()
        transaction.nm.SettingsUpdate2Flags.TO_DISK = 1
        transaction.nm.SettingsUpdate2Flags.NO_REAPPLY = 64
        transaction.save(Mock())
        transaction.saved.to_dbus.assert_called_once_with(transaction.nm.ConnectionSerializationFlags.NO_SECRETS)
        args = transaction.profile.update2.call_args.args
        self.assertEqual(args[1], 65)
        self.assertEqual(transaction.glib.Variant.call_args_list[0].args, ('t', 53))


if __name__ == '__main__':
    unittest.main()
