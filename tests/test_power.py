"""Regression coverage for power capabilities and the private D-Bus protocol."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe/power'))
from power_model import State, battery, configured_limits, profile_ids, tlp_device, tlp_values

try:
    from gi.repository import Gio
except ImportError:
    Gio = None


class PowerModelTests(unittest.TestCase):
    def test_system_batteries_and_threshold_capabilities(self):
        self.assertTrue(battery({'Type': 2, 'PowerSupply': True}))
        self.assertFalse(battery({'Type': 2, 'PowerSupply': False}))
        self.assertFalse(battery({'Type': 2, 'PowerSupply': True, 'IsPresent': False}))
        self.assertEqual(configured_limits({'ChargeThresholdSettingsSupported': 2,
                                           'ChargeStartThreshold': 60, 'ChargeEndThreshold': 80}), (None, 80))
        self.assertEqual(configured_limits({'ChargeStartThreshold': 4294967295}), (None, None))
        self.assertEqual(tlp_device({'NativePath': '/sys/class/power_supply/BAT1'}), 'BAT1')
        self.assertIsNone(tlp_device({'NativePath': '--help'}))
        self.assertTrue(tlp_values(40, 80))
        self.assertFalse(tlp_values(80, 80))
        self.assertFalse(tlp_values(30, 101))
        self.assertFalse(tlp_values(True, 80))

    def test_profile_order_and_charge_ownership(self):
        self.assertEqual(profile_ids({'Profiles': [{'Profile': 'balanced'}, {'Profile': 'other'},
                                                    {'Profile': 'power-saver'}]}), ('power-saver', 'balanced'))
        device = {'ChargeThresholdSupported': True}
        self.assertIsNone(State(batteries={'battery': device}).charge_backend('battery'))
        self.assertEqual(State(batteries={'battery': device}, tlp_known=True).charge_backend('battery'), 'upower')
        self.assertEqual(State(batteries={'battery': device}, tlp=True, tlp_known=True,
                               limits={'battery': (40, 80)}).charge_backend('battery'), 'tlp')
        device['ChargeThresholdEnabled'] = True
        self.assertIsNone(State(batteries={'battery': device}, tlp=True, tlp_known=True,
                                limits={'battery': (40, 80)}).charge_backend('battery'))

    def test_command_help(self):
        subprocess.run([sys.executable, '-B', str(ROOT / 'common/local/bin/hyprixe-power'), '--help'],
                       capture_output=True, check=True, timeout=10)


@unittest.skipUnless(Gio, 'PyGObject and GLib are required for private D-Bus tests')
class PowerBusTests(unittest.TestCase):
    def setUp(self):
        import shutil
        if not shutil.which('dbus-daemon'):
            self.skipTest('dbus-daemon is required')
        from power_backend import PowerBackend
        from power_dbus_fixture import Fixture
        bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        with patch.dict(os.environ):
            bus.up()
        self.addCleanup(bus.down)
        self.fixture = Fixture(bus.get_bus_address())
        self.addCleanup(self.fixture.close)
        self.reports = []
        sysfs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        node = sysfs / 'BAT0'
        node.mkdir()
        for side, value in (('start', '45'), ('end', '90')):
            (node / f'charge_control_{side}_threshold').write_text(value)
        with patch('power_backend.system_command', side_effect=lambda name: '/usr/bin/' + name):
            self.backend = PowerBackend(lambda _state: None, self.reports.append, bus=self.fixture.client, sysfs=sysfs)
        self.backend.start()
        self.addCleanup(self.backend.close)

    def test_profiles_charging_and_service_restart(self):
        from power_dbus_fixture import BAT0, BAT1, DISPLAY, PPD, ROOT as BUS_ROOT, UPOWER, variant, wait
        wait(lambda: self.backend.state.connected)
        self.assertIsNone(self.backend.state.upower)
        self.fixture.start()
        wait(lambda: BAT0 in self.backend.state.batteries and self.backend.state.profiles)
        self.assertEqual(set(self.backend.state.batteries), {BAT0})
        self.assertTrue(self.backend.state.upower['OnBattery'])
        self.assertEqual(self.backend.state.display['TimeToEmpty'], 15980)
        self.backend.select_profile('power-saver')
        wait(lambda: self.backend.state.profiles['ActiveProfile'] == 'power-saver')
        self.assertTrue(self.fixture.requests[-1][-1] & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        self.fixture.set(BUS_ROOT, {'OnBattery': variant('b', False)})
        self.fixture.set(DISPLAY, {'TimeToFull': variant('x', 1800), 'State': variant('u', 1)})
        wait(lambda: self.backend.state.display.get('TimeToFull') == 1800)
        self.assertFalse(self.backend.state.upower['OnBattery'])
        from power_backend import DEVICE
        self.fixture.add(BAT1, DEVICE, self.fixture.battery(), self.fixture.device)
        self.fixture.service.emit_signal(None, BUS_ROOT, UPOWER, 'DeviceAdded', variant('(o)', (BAT1,)))
        wait(lambda: set(self.backend.state.batteries) == {BAT0, BAT1})
        self.fixture.name(UPOWER, own=False)
        wait(lambda: self.backend.state.upower is None)
        self.fixture.name(UPOWER)
        wait(lambda: BAT0 in self.backend.state.batteries)
        self.fixture.name(PPD, own=False)
        wait(lambda: not self.backend.state.profiles)
        self.fixture.name(PPD)
        wait(lambda: self.backend.state.profiles)

    def test_presets_and_polkit_denial(self):
        from power_dbus_fixture import BAT0, wait
        self.fixture.start()
        wait(lambda: self.backend.state.charge_backend(BAT0) == 'upower')
        self.backend.set_preset(BAT0, True)
        wait(lambda: self.backend.state.batteries[BAT0]['ChargeThresholdEnabled'])
        self.assertTrue(self.fixture.requests[-1][-1] & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        self.fixture.denied = True
        self.backend.set_preset(BAT0, False)
        wait(lambda: self.reports and self.reports[-1])
        self.assertTrue(self.backend.state.batteries[BAT0]['ChargeThresholdEnabled'])

    def test_tlp_delegation_and_conflict(self):
        from power_dbus_fixture import BAT0, PPD, PROFILE_PATHS, TLP_UNITS, UNIT, variant, wait
        self.fixture.start()
        self.fixture.set(UNIT + TLP_UNITS[0], {'ActiveState': variant('s', 'active')})
        wait(lambda: self.backend.state.charge_backend(BAT0) == 'tlp')
        self.assertTrue(self.backend.state.profile_conflict)
        self.assertEqual(self.backend.state.limits[BAT0], (45, 90))
        subprocess_new = Gio.Subprocess.new
        with patch('power_backend.Gio.Subprocess.new') as spawn:
            # Run a harmless command to simulate completion. Record the intended authorization request.
            spawn.side_effect = lambda _args, flags: subprocess_new(['/bin/true'], flags)
            self.backend.set_limits(BAT0, (45, 80))
            wait(lambda: self.reports)
            self.assertEqual(spawn.call_args.args[0],
                             ['/usr/bin/pkexec', '--disable-internal-agent', '/usr/bin/tlp', 'setcharge', '45', '80', 'BAT0'])
        self.fixture.set(PROFILE_PATHS[PPD], self.fixture.profiles(driver='tlp', performance=False))
        wait(lambda: not self.backend.state.profile_conflict)
        self.assertEqual(profile_ids(self.backend.state.profiles), ('power-saver', 'balanced'))

    def test_charge_write_rechecks_policy_before_authorization(self):
        from power_dbus_fixture import BAT0, TLP_UNITS, UNIT, variant, wait
        self.fixture.start()
        wait(lambda: self.backend.state.charge_backend(BAT0) == 'upower')
        # A newly started owner may not have sent a notification to the panel yet.
        self.fixture.records[UNIT + TLP_UNITS[0]][1]['ActiveState'] = variant('s', 'active')
        self.backend.set_preset(BAT0, True)
        wait(lambda: self.reports and self.reports[-1])
        self.assertEqual(self.fixture.requests, [])
        self.assertTrue(self.backend.state.tlp)

    def test_no_batteries_or_second_profile_owner(self):
        from power_dbus_fixture import BAT0, LEGACY, UPOWER, variant, wait
        self.fixture.start()
        self.fixture.set(BAT0, {'IsPresent': variant('b', False)})
        wait(lambda: self.backend.state.upower is not None)
        self.assertEqual(self.backend.state.batteries, {})
        self.fixture.name(UPOWER, own=False)
        self.fixture.start(LEGACY)
        wait(lambda: self.backend.state.upower is None)
        self.assertFalse(self.backend.state.profile_conflict)
        self.fixture.name(LEGACY, own=False)
        self.fixture.client.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                                      'RequestName', variant('(su)', (LEGACY, 4)), None,
                                      Gio.DBusCallFlags.NONE, 1500, None)
        wait(lambda: self.backend.state.profile_conflict)
