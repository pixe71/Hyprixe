"""Model and Agent1 coverage with a simulated BlueZ service on real D-Bus."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'common/locale'), str(ROOT / 'common/local/share/hyprixe/bluetooth'),
                str(ROOT / 'common/local/share/hyprixe/panels')]
from bt_agent import valid_answer
from bt_model import ADAPTER, BATTERY, DEVICE, sections, snapshot
from hyprixe_panel import application_id

try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = GLib = None


class ModelTests(unittest.TestCase):
    def test_device_sections_optional_values_and_profiles(self):
        state = snapshot({
            '/hci0': {ADAPTER: {'Alias': 'USB adapter', 'Powered': True}},
            '/hci1': {ADAPTER: {'Alias': 'Internal adapter'}},
            '/one': {DEVICE: {'Adapter': '/hci0', 'Alias': '🎧 <audio>&', 'Connected': True,
                              'UUIDs': ['0000110B-0000-1000-8000-00805F9B34FB'],
                              'RSSI': -63}, BATTERY: {'Percentage': 0}},
            '/two': {DEVICE: {'Adapter': '/hci0', 'Alias': 'Keyboard', 'Bonded': True, 'Appearance': 0x03c1}},
            '/three': {DEVICE: {'Adapter': '/hci0', 'Icon': 'phone'}, BATTERY: {'Percentage': 255}},
            '/other': {DEVICE: {'Adapter': '/hci1'}},
            '/orphan': {DEVICE: {'Adapter': '/missing'}},
        })
        connected, saved, nearby = sections(state.devices, '/hci0')
        self.assertEqual(len(state.adapters), 2)
        self.assertEqual([device.path for device in state.devices if device.path == '/orphan'], [])
        self.assertEqual(connected[0].name, '🎧 <audio>&')
        self.assertEqual((connected[0].battery, connected[0].rssi), (0, -63))
        self.assertEqual(connected[0].appearance[0], 'audio-speakers-symbolic')
        self.assertTrue(connected[0].audio)
        self.assertTrue(saved[0].paired)
        self.assertEqual(saved[0].appearance[0], 'input-keyboard-symbolic')
        self.assertIsNone(nearby[0].battery)
        self.assertIsNone(nearby[0].rssi)
        self.assertEqual(nearby[0].appearance[0], 'phone-symbolic')

    def test_pin_and_passkey_validation(self):
        self.assertTrue(valid_answer('pin', 'A012Z'))
        self.assertFalse(valid_answer('pin', 'a\nb'))
        self.assertFalse(valid_answer('pin', 'é' * 9))
        self.assertTrue(valid_answer('passkey', '000059'))
        for invalid in ('１２', '+59', '1234567', '', 'A9'):
            self.assertFalse(valid_answer('passkey', invalid))

    def test_applications_are_unique_per_display_and_independent(self):
        env = {'XDG_RUNTIME_DIR': '/run/user/1000', 'WAYLAND_DISPLAY': 'wayland-1'}
        ident = application_id(env, 'Bluetooth')
        self.assertEqual(ident, application_id(env, 'Bluetooth'))
        self.assertNotEqual(ident, application_id(env))
        self.assertNotEqual(ident, application_id(dict(env, WAYLAND_DISPLAY='wayland-2'), 'Bluetooth'))

    @unittest.skipUnless(getattr(os, 'geteuid', lambda: -1)() == 0, 'root guard needs root')
    def test_cli_root_guard(self):
        run = subprocess.run([sys.executable, ROOT / 'common/local/bin/hyprixe-bluetooth'],
                             capture_output=True, env=dict(os.environ, LC_ALL='C'), timeout=5)
        self.assertEqual(run.returncode, 1)
        self.assertIn(b'must be run by the session user', run.stderr)


@unittest.skipUnless(Gio is not None and shutil.which('dbus-daemon'), 'PyGObject and dbus-daemon required')
class PrivateBusTests(unittest.TestCase):
    def setUp(self):
        from bluetooth_fixture import FixtureBlueZ, demo_objects, ROOT as BLUEZ, PHONE, KEYBOARD, PLAYER, properties
        from bt_backend import BlueZ
        self.Fixture, self.objects, self.props = FixtureBlueZ, demo_objects, properties
        self.adapter, self.phone, self.keyboard, self.player = BLUEZ + '/hci0', PHONE, KEYBOARD, PLAYER
        self.saved_env = {key: os.environ.get(key) for key in
                          ('DBUS_SESSION_BUS_ADDRESS', 'DISPLAY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR')}
        self.bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        self.bus.up()
        self.address = self.bus.get_bus_address()
        self.service = FixtureBlueZ(self.address)
        self.states, self.prompts, self.results = [], [], []
        self.backend = BlueZ(Gio, GLib, self.states.append, self.prompts.append, address=self.address,
                             agent_timeout=1)
        self.backend.start()
        self.wait(lambda: self.backend.state.status == 'ready')

    def tearDown(self):
        if not self.backend.closed:
            closed = []
            self.backend.close(lambda: closed.append(True))
            self.wait(lambda: closed)
        if self.service is not None:
            self.service.close()
        self.bus.down()
        for key, value in self.saved_env.items():
            if value is not None:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)

    def wait(self, condition, timeout=6):
        deadline = time.monotonic() + timeout
        context = GLib.MainContext.default()
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            if condition():
                return
            time.sleep(.005)
        calls = self.service.calls if self.service else []
        self.fail(f'D-Bus transition did not occur. State = {self.backend.state!r}; calls = {calls!r}')

    def device(self, path=None):
        return next(device for device in self.backend.state.devices if device.path == (path or self.phone))

    def adapter_state(self):
        return next(item for item in self.backend.state.adapters if item.path == self.adapter)

    def change(self, kind, path, value=None, *, settle=True):
        self.results.clear()
        self.backend.change(kind, path, value, self.results.append)
        if settle:
            self.wait(lambda: self.results)
            return self.results[0]

    def test_power_selection_visibility_and_pairable(self):
        self.assertEqual(len(self.backend.state.adapters), 2)
        for kind, prop in (('power', 'powered'), ('visibility', 'discoverable'), ('pairable', 'pairable')):
            for value in (False, True):
                self.assertIsNone(self.change(kind, self.adapter, value))
                self.wait(lambda: getattr(self.adapter_state(), prop) == value)

    def test_discovery_only_stops_its_own_session_and_updates_devices(self):
        self.backend.stop_scan()
        self.assertNotIn(('StopDiscovery', self.adapter), self.service.calls)
        self.backend.scan(self.adapter, self.results.append)
        self.wait(lambda: self.backend.owned_scan == self.adapter and self.adapter_state().discovering)
        new = self.phone + '1'
        self.service.add(new, {DEVICE: self.props(Adapter=self.adapter, Alias='Discovery & BLE', RSSI=-76)})
        self.wait(lambda: any(device.path == new for device in self.backend.state.devices))
        self.service.remove(new)
        self.wait(lambda: all(device.path != new for device in self.backend.state.devices))
        self.backend.stop_scan()
        self.wait(lambda: not self.backend.owned_scan and not self.adapter_state().discovering)
        self.assertEqual(self.service.calls.count(('StopDiscovery', self.adapter)), 1)

    def test_connect_disconnect_trust_battery_and_remove(self):
        self.assertIsNone(self.change('disconnect', self.player))
        self.wait(lambda: not self.device(self.player).connected)
        self.assertIsNone(self.change('connect', self.player))
        self.wait(lambda: self.device(self.player).connected)
        self.assertIsNone(self.change('trust', self.keyboard, True))
        self.wait(lambda: self.device(self.keyboard).trusted)
        self.assertIsNone(self.device(self.keyboard).battery)
        self.service.change(self.player, BATTERY, Percentage=76)
        self.wait(lambda: self.device(self.player).battery == 76)
        self.assertIsNone(self.change('forget', self.keyboard))
        self.wait(lambda: all(device.path != self.keyboard for device in self.backend.state.devices))

    def test_pairing_numeric_confirmation_is_explicit(self):
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.prompts and self.prompts[-1])
        self.assertEqual(self.prompts[-1].code, '023107')
        self.assertFalse(self.results)
        self.assertFalse(self.device().trusted)
        self.assertIsNotNone(self.service.agent)
        self.assertTrue(self.backend.agent.answer(True))
        self.wait(lambda: self.results and self.device().paired)
        self.assertEqual(self.results, [None])
        self.assertFalse(self.device().trusted)
        self.wait(lambda: self.service.agent is None and not self.backend.unregistering)

    def test_authorize_decline_and_then_pin(self):
        self.service.agent_request = ('RequestAuthorization', 'o', ())
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        self.assertEqual(self.backend.agent.prompt.kind, 'authorize')
        self.backend.agent.answer(False)
        self.wait(lambda: self.results)
        self.assertEqual(self.results, ['AuthenticationRejected'])
        self.service.agent_request = ('RequestPinCode', 'o', ())
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        self.assertFalse(self.backend.agent.answer(True, ''))
        self.assertTrue(self.backend.agent.answer(True, 'A791'))
        self.wait(lambda: self.results and self.device().paired)
        self.assertEqual(self.service.agent_replies, [('A791',)])

    def test_numeric_input_and_explicit_service_authorization(self):
        self.service.agent_request = ('RequestPasskey', 'o', ())
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        self.assertFalse(self.backend.agent.answer(True, '0123Q'))
        self.assertTrue(self.backend.agent.answer(True, '000969'))
        self.wait(lambda: self.results and self.device().paired)
        self.assertEqual(self.service.agent_replies, [(969,)])
        self.service.agent_request = ('AuthorizeService', 'os', ('0000110b-0000-1000-8000-00805f9b34fb',))
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        self.assertEqual(self.backend.agent.prompt.kind, 'service')
        self.assertTrue(self.backend.agent.answer(True))
        self.wait(lambda: self.results)
        self.assertEqual(self.results, [None])
        self.assertEqual(self.service.agent_replies, [(969,), ()])

    def test_passkey_display_cancel_and_timeout(self):
        self.service.agent_request = ('DisplayPasskey', 'ouq', (903, 2))
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        prompt = self.backend.agent.prompt
        self.assertEqual((prompt.kind, prompt.code, prompt.entered), ('display', '000903', 2))
        self.backend.cancel_operation()
        self.wait(lambda: self.results)
        self.assertEqual(self.results, ['Canceled'])
        self.assertIn(('CancelPairing', self.phone), self.service.calls)
        self.service.agent_request = ('RequestPasskey', 'o', ())
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.results)
        self.assertEqual(self.results, ['AuthenticationTimeout'])
        self.assertIsNone(self.backend.agent.prompt)

    def test_unrelated_agent_request_declined_and_permission_errors(self):
        self.assertIsNone(self.service.agent)
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        outcomes = []
        def ended(conn, result):
            try:
                conn.call_finish(result)
            except GLib.Error as error:
                outcomes.append(Gio.DBusError.get_remote_error(error))
        self.service.ask('AuthorizeService', 'os', (self.player, 'service'), ended)
        self.wait(lambda: outcomes)
        self.assertEqual(outcomes, ['org.bluez.Error.Rejected'])
        self.assertEqual([prompt.path for prompt in self.prompts], [self.phone])
        self.backend.cancel_operation()
        self.wait(lambda: self.results and self.service.agent is None)
        self.service.errors['Set'] = 'org.bluez.Error.NotAuthorized'
        self.assertEqual(self.change('trust', self.phone, True), 'NotAuthorized')
        self.assertFalse(self.device().trusted)
        self.service.errors['Connect'] = 'org.bluez.Error.ConnectionAttemptFailed'
        self.assertEqual(self.change('connect', self.keyboard), 'ConnectionAttemptFailed')

    def test_blueZ_disappearance_and_restart_without_adapter(self):
        self.service.close()
        self.service = None
        self.wait(lambda: self.backend.state.status == 'missing')
        self.assertFalse(self.backend.state.adapters)
        self.assertEqual(self.change('power', self.adapter, True), 'service-changed')
        self.service = self.Fixture(self.address, {})
        self.wait(lambda: self.backend.state.status == 'ready')
        self.assertFalse(self.backend.state.adapters)

    def test_adapter_removed_and_close_releases_scan_and_agent(self):
        self.service.remove(self.adapter)
        self.wait(lambda: len(self.backend.state.adapters) == 1 and not self.backend.state.devices)
        self.service.add(self.adapter, self.objects()[self.adapter])
        self.wait(lambda: len(self.backend.state.adapters) == 2)
        self.backend.scan(self.adapter, self.results.append)
        self.wait(lambda: self.backend.owned_scan == self.adapter)
        self.change('pair', self.phone, settle=False)
        self.wait(lambda: self.backend.agent.prompt is not None)
        closed = []
        self.backend.close(lambda: closed.append(True))
        self.wait(lambda: closed)
        self.assertIn(('StopDiscovery', self.adapter), self.service.calls)
        self.assertIn(('UnregisterAgent', '/org/bluez'), self.service.calls)
