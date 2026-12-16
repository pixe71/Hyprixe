"""Regression coverage for power capabilities and the private D-Bus protocol."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / 'common/local/share/hyprixe/power'))
from power_model import State, battery, configured_limits, profile_ids, tlp_device, tlp_values
from power_thresholds import (ATTRIBUTES, CONFLICT, MISMATCH, ROLLBACK_FAILED, battery_name, bus_call,
                              disable_values, native_owner, read_limits, set_values, valid_limits)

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


class NativeChargeTests(unittest.TestCase):
    def setUp(self):
        self.node = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for attribute, value in zip(ATTRIBUTES, (70, 85)):
            (self.node / attribute).write_text(str(value))

    def test_driver_capabilities_and_input_validation(self):
        self.assertEqual(read_limits(self.node, writable=True), (70, 85))
        (self.node / ATTRIBUTES[0]).unlink()
        self.assertEqual(read_limits(self.node, writable=True), (None, 85))
        self.assertTrue(valid_limits((None, 80)))
        self.assertFalse(valid_limits((None, None)))
        self.assertFalse(valid_limits((71, 70)))
        self.assertFalse(valid_limits((70, 101)))
        self.assertIsNone(battery_name('../..'))
        self.assertIsNone(battery_name('--help'))
        self.assertEqual(battery_name('/sys/class/power_supply/CMB1'), 'CMB1')

    def test_safe_write_order_and_disable(self):
        opened = []
        real_open = os.open

        def capture(path, flags):
            opened.append(path.name)
            return real_open(path, flags)

        with patch('power_thresholds.os.open', side_effect=capture):
            self.assertEqual(set_values(self.node, (70, 85), (90, 95)), 0)
        self.assertEqual(opened, list(reversed(ATTRIBUTES)))
        self.assertEqual(read_limits(self.node), (90, 95))
        self.assertEqual(set_values(self.node, (90, 95), (65, 80)), 0)
        self.assertEqual(set_values(self.node, (65, 80), disable_values((65, 80))), 0)
        self.assertEqual(read_limits(self.node), (99, 100))
        self.assertEqual(set_values(self.node, (99, 100), (None, 80)), CONFLICT)

    def test_readback_rounding_and_partial_write_rollback(self):
        with patch('power_thresholds.read_limits', side_effect=[(65, 80), (70, 85)]):
            self.assertEqual(set_values(self.node, (70, 85), (65, 82)), MISMATCH)
        self.assertEqual(read_limits(self.node), (70, 85))
        real_open = os.open

        def reject_end(path, flags):
            if path.name == ATTRIBUTES[1]:
                raise OSError('Driver rejected the end threshold')
            return real_open(path, flags)

        with patch('power_thresholds.os.open', side_effect=reject_end):
            self.assertEqual(set_values(self.node, (70, 85), (60, 80)), MISMATCH)
        self.assertEqual(read_limits(self.node), (70, 85))
        with patch('power_thresholds.read_limits', side_effect=[(65, 80), (65, 80)]):
            self.assertEqual(set_values(self.node, (70, 85), (65, 82)), ROLLBACK_FAILED)

    def test_native_helper_rechecks_competing_owners(self):
        path = '/org/freedesktop/UPower/devices/battery_BAT0'
        props = {key: {'data': value} for key, value in (
            ('NativePath', 'BAT0'), ('Type', 2), ('PowerSupply', True),
            ('IsPresent', True), ('ChargeThresholdEnabled', False))}
        with patch('power_thresholds.SYSTEM_BIN', ()), patch('power_thresholds.bus_call') as call:
            call.side_effect = [[], props]
            self.assertTrue(native_owner(path, 'BAT0'))
            call.side_effect = [[('tlp.service', '', 'loaded', 'active')]]
            self.assertFalse(native_owner(path, 'BAT0'))
            props['ChargeThresholdEnabled']['data'] = True
            call.side_effect = [[], props]
            self.assertFalse(native_owner(path, 'BAT0'))
            props['ChargeThresholdEnabled']['data'] = False
            call.side_effect = [[], props]
            self.assertFalse(native_owner(path, 'BAT1'))


@unittest.skipUnless(Gio, 'PyGObject and GLib are required for private D-Bus tests')
class PowerBusTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which('dbus-daemon'):
            self.skipTest('dbus-daemon is required')
        from power_backend import PowerBackend
        from power_dbus_fixture import Fixture
        bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        with patch.dict(os.environ):
            bus.up()
        self.address = bus.get_bus_address()
        self.addCleanup(bus.down)
        self.fixture = Fixture(self.address)
        self.addCleanup(self.fixture.close)
        self.reports = []
        self.sysfs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.add_battery_node('BAT0', (45, 90))
        self.commands = {'tlp': '/usr/bin/tlp', 'pkexec': '/usr/bin/pkexec'}
        self.enterContext(patch('power_backend.system_command', side_effect=self.commands.get))
        self.backend = PowerBackend(lambda _state: None, self.reports.append, bus=self.fixture.client, sysfs=self.sysfs)
        self.backend.start()
        self.addCleanup(self.backend.close)

    def add_battery_node(self, name, limits):
        node = self.sysfs / name
        node.mkdir(exist_ok=True)
        for attribute, value in zip(ATTRIBUTES, limits):
            if value is not None:
                (node / attribute).write_text(str(value))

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
        self.add_battery_node('BAT0', (75, 80))
        self.backend.set_preset(BAT0, True)
        wait(lambda: self.reports == [None] and self.backend.state.batteries[BAT0]['ChargeThresholdEnabled'])
        self.assertTrue(self.fixture.requests[-1][-1] & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        self.fixture.denied = True
        self.backend.set_preset(BAT0, False)
        wait(lambda: len(self.reports) == 2 and self.reports[-1])
        self.assertTrue(self.backend.state.batteries[BAT0]['ChargeThresholdEnabled'])

    def test_tlp_delegation_and_conflict(self):
        from power_dbus_fixture import BAT0, PPD, PROFILE_PATHS, TLP_UNITS, UNIT, variant, wait
        self.fixture.start()
        self.fixture.set(UNIT + TLP_UNITS[0], {'ActiveState': variant('s', 'active')})
        wait(lambda: self.backend.state.charge_backend(BAT0) == 'tlp')
        self.assertTrue(self.backend.state.profile_conflict)
        self.assertEqual(self.backend.state.limits[BAT0], (45, 90))
        subprocess_new = Gio.Subprocess.new

        def apply(args, flags):
            limits = (96, 100) if 'fullcharge' in args else (45, 80)
            self.add_battery_node('BAT0', limits)
            return subprocess_new(['/bin/true'], flags)

        with patch('power_backend.Gio.Subprocess.new') as spawn:
            spawn.side_effect = apply
            self.backend.set_limits(BAT0, (45, 80))
            wait(lambda: self.reports == [None])
            self.assertEqual(spawn.call_args.args[0],
                             ['/usr/bin/pkexec', '--disable-internal-agent', '/usr/bin/tlp', 'setcharge', '45', '80', 'BAT0'])
            self.backend.disable_limit(BAT0)
            wait(lambda: self.reports == [None, None])
            self.assertEqual(spawn.call_args.args[0][-2:], ['fullcharge', 'BAT0'])
            self.assertEqual(self.backend.state.limits[BAT0], (96, 100))
        self.fixture.set(PROFILE_PATHS[PPD], self.fixture.profiles(driver='tlp', performance=False))
        wait(lambda: not self.backend.state.profile_conflict)
        self.assertEqual(profile_ids(self.backend.state.profiles), ('power-saver', 'balanced'))

    def test_native_per_battery_write_readback_and_unavailable_preset(self):
        from power_backend import DEVICE
        from power_dbus_fixture import BAT0, BAT1, ROOT as BUS_ROOT, UPOWER, variant, wait
        self.commands.pop('tlp')
        self.commands['hyprixe-charge-thresholds'] = '/path/to/helper'
        self.fixture.start()
        other = self.fixture.battery()
        other['NativePath'] = variant('s', 'BAT1')
        self.fixture.add(BAT1, DEVICE, other, self.fixture.device)
        self.add_battery_node('BAT1', (None, 90))
        self.fixture.service.emit_signal(None, BUS_ROOT, UPOWER, 'DeviceAdded', variant('(o)', (BAT1,)))
        wait(lambda: self.backend.state.charge_backend(BAT1) == 'native')
        self.assertEqual(self.backend.state.limits[BAT0], (45, 90))
        self.assertEqual(self.backend.state.limits[BAT1], (None, 90))

        subprocess_new = Gio.Subprocess.new

        def apply(args, flags):
            _path, name, start, end = args[-4:]
            self.add_battery_node(name, (None if start == '-' else int(start), int(end)))
            return subprocess_new(['/bin/true'], flags)

        with patch('power_backend.Gio.Subprocess.new', side_effect=apply) as spawn:
            self.backend.set_limits(BAT0, (70, 85))
            wait(lambda: self.reports == [None])
            self.assertEqual(self.backend.state.limits[BAT0], (70, 85))
            self.backend.disable_limit(BAT1)
            wait(lambda: self.reports == [None, None])
            self.assertEqual(spawn.call_args.args[0][-4:], [BAT1, 'BAT1', '-', '100'])
            self.assertEqual(self.backend.state.limits[BAT1], (None, 100))

        with patch('power_backend.Gio.Subprocess.new', side_effect=lambda _args, flags: subprocess_new(['/bin/true'], flags)):
            self.backend.set_limits(BAT0, (75, 85))
            wait(lambda: len(self.reports) == 3)
            self.assertTrue(self.reports[-1])
            self.assertEqual(self.backend.state.limits[BAT0], (70, 85))
        self.fixture.set(BAT0, {'ChargeThresholdEnabled': variant('b', True)})
        wait(lambda: self.backend.state.charge_backend(BAT0) == 'upower')

    @unittest.skipUnless(shutil.which('busctl'), 'systemd busctl is required')
    def test_native_helper_decodes_real_busctl_device_properties(self):
        from power_backend import DEVICE, UPOWER
        from power_dbus_fixture import BAT0, wait
        self.fixture.start()
        real_run = subprocess.run

        def private_bus(args, **kwargs):
            return real_run([args[0], f'--address={self.address}', *args[2:]], **kwargs)

        with patch('power_thresholds.subprocess.run', side_effect=private_bus), ThreadPoolExecutor(1) as executor:
            process = executor.submit(bus_call, UPOWER, BAT0, 'org.freedesktop.DBus.Properties', 'GetAll', 's', DEVICE)
            wait(process.done)
            props = process.result()
        self.assertEqual(props['NativePath']['data'], 'BAT0')
        self.assertIs(props['ChargeThresholdEnabled']['data'], False)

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
