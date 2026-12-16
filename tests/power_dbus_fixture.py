"""Power service doubles on a real, private GLib D-Bus connection."""

import time

from gi.repository import Gio, GLib

from power_backend import DEVICE, LEGACY, LOGIN, PPD, PROFILE_PATHS, PROPERTIES, ROOT, SYSTEMD, TLP_UNITS, UPOWER


DISPLAY = ROOT + '/devices/DisplayDevice'
BAT0 = ROOT + '/devices/battery_BAT0'
BAT1 = ROOT + '/devices/battery_BAT1'
UNIT = '/org/freedesktop/systemd1/unit/'


def variant(signature, value):
    return GLib.Variant(signature, value)


def interface(name, methods):
    xml = [f'<node><interface name="{name}">']
    for member, inputs, outputs in methods:
        xml.append(f'<method name="{member}">')
        for direction, types in (('in', inputs), ('out', outputs)):
            xml.extend(f'<arg type="{signature}" direction="{direction}"/>' for signature in types)
        xml.append('</method>')
    xml.append('</interface></node>')
    return Gio.DBusNodeInfo.new_for_xml(''.join(xml)).interfaces[0]


def wait(predicate, timeout=5):
    context = GLib.MainContext.default()
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        while context.pending():
            context.iteration(False)
        if value := predicate():
            return value
        time.sleep(.005)
    raise AssertionError('Power fixture timed out')


class Fixture:
    def __init__(self, address):
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.service = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        self.client = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        self.objects, self.records, self.names, self.requests = [], {}, set(), []
        self.denied = False
        self.properties = interface(PROPERTIES, (
            ('Get', ('s', 's'), ('v',)), ('GetAll', ('s',), ('a{sv}',)),
            ('Set', ('s', 's', 'v'), ()),
        ))
        self.root = interface(UPOWER, (('EnumerateDevices', (), ('ao',)), ('GetDisplayDevice', (), ('o',))))
        self.device = interface(DEVICE, (('EnableChargeThreshold', ('b',), ()),))
        self.add(ROOT, UPOWER, {'OnBattery': variant('b', True), 'LidIsPresent': variant('b', True),
                                'LidIsClosed': variant('b', False)}, self.root)
        self.add(DISPLAY, DEVICE, self.battery(), self.device)
        self.add(BAT0, DEVICE, self.battery(), self.device)
        self.add(ROOT + '/devices/mouse_fixture', DEVICE,
                 dict(self.battery(), PowerSupply=variant('b', False)), self.device)
        self.add(PROFILE_PATHS[PPD], PPD, self.profiles(), None)
        self.add(PROFILE_PATHS[LEGACY], LEGACY, self.profiles(), None)
        for unit in TLP_UNITS:
            self.add(UNIT + unit, SYSTEMD + '.Unit', {'ActiveState': variant('s', 'inactive')}, None)
        self.add('/org/freedesktop/login1', LOGIN + '.Manager',
                 {'IdleAction': variant('s', 'ignore'), 'HandleLidSwitch': variant('s', 'suspend'),
                  'HandleLidSwitchExternalPower': variant('s', 'ignore'),
                  'HandleLidSwitchDocked': variant('s', 'ignore')}, None)

    def battery(self):
        values = {'Type': ('u', 2), 'PowerSupply': ('b', True), 'IsPresent': ('b', True),
                  'Model': ('s', 'ThinkPad battery fixture'), 'Vendor': ('s', 'Lenovo'),
                  'NativePath': ('s', 'BAT0'), 'Percentage': ('d', 64.0), 'State': ('u', 2),
                  'Technology': ('u', 1), 'Energy': ('d', 38.4), 'EnergyFull': ('d', 60.0),
                  'EnergyFullDesign': ('d', 66.0), 'EnergyRate': ('d', 8.6), 'Capacity': ('d', 91.0),
                  'Temperature': ('d', 26.0), 'WarningLevel': ('u', 1), 'TimeToEmpty': ('x', 15980),
                  'ChargeCycles': ('i', 120), 'ChargeThresholdSupported': ('b', True),
                  'ChargeThresholdSettingsSupported': ('u', 3), 'ChargeStartThreshold': ('u', 75),
                  'ChargeEndThreshold': ('u', 80), 'ChargeThresholdEnabled': ('b', False)}
        return {key: variant(signature, value) for key, (signature, value) in values.items()}

    def profiles(self, driver='placeholder', performance=True):
        available = ('power-saver', 'balanced', 'performance') if performance else ('power-saver', 'balanced')
        return {'Profiles': variant('aa{sv}', [{'Profile': variant('s', name), 'Driver': variant('s', driver)}
                                               for name in available]),
                'ActiveProfile': variant('s', 'balanced')}

    def add(self, path, name, data, definition):
        self.records[path] = (name, data)
        self.objects.append(self.service.register_object(path, self.properties, self.method, None, None))
        if definition:
            self.objects.append(self.service.register_object(path, definition, self.method, None, None))

    def name(self, name, *, own=True):
        member = 'RequestName' if own else 'ReleaseName'
        args = variant('(su)', (name, 4)) if own else variant('(s)', (name,))
        self.service.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                               member, args, None, Gio.DBusCallFlags.NONE, 1500, None)
        if own:
            self.names.add(name)
        else:
            self.names.discard(name)

    def start(self, *names):
        for name in names or (UPOWER, PPD, SYSTEMD, LOGIN):
            self.name(name)

    def set(self, path, changes):
        name, values = self.records[path]
        values.update(changes)
        self.service.emit_signal(None, path, PROPERTIES, 'PropertiesChanged',
                                 variant('(sa{sv}as)', (name, changes, [])))

    def method(self, _connection, _sender, path, _interface, member, args, request):
        _name, properties = self.records[path]
        values = args.unpack()
        if member == 'EnumerateDevices':
            result = variant('(ao)', ([item for item in self.records
                                       if item.startswith(ROOT + '/devices/') and item != DISPLAY],))
        elif member == 'GetDisplayDevice':
            result = variant('(o)', (DISPLAY,))
        elif member == 'GetAll':
            result = variant('(a{sv})', (properties,))
        elif member == 'Get':
            result = variant('(v)', (properties[values[1]],))
        else:
            self.requests.append((path, member, values, request.get_message().get_flags()))
            if self.denied:
                request.return_dbus_error('org.freedesktop.DBus.Error.AccessDenied', 'fixture refusal')
                return
            changes = ({values[1]: variant('s', values[2])} if member == 'Set'
                       else {'ChargeThresholdEnabled': variant('b', values[0])})
            self.set(path, changes)
            result = variant('()', ())
        request.return_value(result)

    def close(self):
        for name in list(self.names):
            self.name(name, own=False)
        for item in self.objects:
            self.service.unregister_object(item)
        self.client.close_sync(None)
        self.service.close_sync(None)
