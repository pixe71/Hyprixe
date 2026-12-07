"""BlueZ-shaped service on a private D-Bus daemon. No host Bluetooth access."""

from gi.repository import Gio, GLib


ROOT = '/org/bluez'
OBJECT_MANAGER = 'org.freedesktop.DBus.ObjectManager'
PROPERTIES = 'org.freedesktop.DBus.Properties'
ADAPTER = 'org.bluez.Adapter1'
DEVICE = 'org.bluez.Device1'
BATTERY = 'org.bluez.Battery1'
MANAGER = 'org.bluez.AgentManager1'
PLAYER = ROOT + '/hci0/dev_01_02_03_04_05_06'
KEYBOARD = ROOT + '/hci0/dev_10_20_30_40_50_60'
PHONE = ROOT + '/hci0/dev_11_22_33_44_55_66'


def variant(signature, *values):
    return GLib.Variant(signature, values)


def properties(**values):
    types = {'Adapter': 'o', 'RSSI': 'n', 'Percentage': 'y', 'UUIDs': 'as'}
    return {key: GLib.Variant(types.get(key) or ('b' if isinstance(value, bool) else 's'), value)
            for key, value in values.items()}


def demo_objects():
    adapter = ROOT + '/hci0'
    objects = {
        adapter: {ADAPTER: properties(Alias='Bluetooth 5.3', Address='00:11:22:33:44:55',
                                      Powered=True, Discovering=False, Discoverable=False, Pairable=True)},
        ROOT + '/hci1': {ADAPTER: properties(Alias='USB Bluetooth', Address='00:11:22:33:44:56',
                                             Powered=False, Discovering=False, Discoverable=False, Pairable=False)},
        PLAYER: {DEVICE: properties(Alias='Studio & Travel', Icon='audio-headphones', Adapter=adapter,
                                   Address='01:02:03:04:05:06', Connected=True, Paired=True, Trusted=True,
                                   UUIDs=['0000110b-0000-1000-8000-00805f9b34fb',
                                          '0000111e-0000-1000-8000-00805f9b34fb']),
                 BATTERY: properties(Percentage=84)},
        KEYBOARD: {DEVICE: properties(Alias='Clavier Érable', Icon='input-keyboard', Adapter=adapter,
                                     Address='10:20:30:40:50:60', Connected=False, Paired=True, Trusted=False,
                                     UUIDs=['00001812-0000-1000-8000-00805f9b34fb'])},
        PHONE: {DEVICE: properties(Alias='Teléfono móvil', Icon='phone', Adapter=adapter,
                                  Address='11:22:33:44:55:66', Connected=False, Paired=False, Trusted=False,
                                  RSSI=-63)},
    }
    for interfaces in objects.values():
        if ADAPTER in interfaces:
            interfaces[ADAPTER].update(properties(AddressType='public'))
        if DEVICE in interfaces:
            interfaces[DEVICE].update(properties(AddressType='public', Blocked=False, ServicesResolved=True))
    return objects


class FixtureBlueZ:
    def __init__(self, address, objects=None):
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.conn = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        self.conn.set_exit_on_close(False)
        self.conn.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                            'RequestName', variant('(su)', 'org.bluez', 4), None, Gio.DBusCallFlags.NONE, 2000, None)
        self.objects = demo_objects() if objects is None else objects
        self.registrations = {}
        self.agent = None
        self.agent_request = ('RequestConfirmation', 'ou', (23107,))
        self.agent_replies = []
        self.pair = None
        self.calls = []
        self.errors = {}
        self.register('/', OBJECT_MANAGER, {'GetManagedObjects': ('', 'a{oa{sa{sv}}}')})
        self.register(ROOT, MANAGER, {'RegisterAgent': ('os', ''), 'UnregisterAgent': ('o', '')})
        for path, interfaces in self.objects.items():
            self.register_device(path, interfaces)

    def register_device(self, path, interfaces):
        if ADAPTER in interfaces:
            self.register(path, ADAPTER, {'StartDiscovery': ('', ''), 'StopDiscovery': ('', ''),
                                          'RemoveDevice': ('o', '')})
        if DEVICE in interfaces:
            self.register(path, DEVICE, {method: ('', '') for method in ('Pair', 'CancelPairing', 'Connect', 'Disconnect')})
        self.register(path, PROPERTIES, {'Set': ('ssv', '')})

    def register(self, path, interface, methods):
        # ObjectManager's nested containers and the properties variant need complete signatures.
        args = {'GetManagedObjects': ((), ('a{oa{sa{sv}}}',)), 'Set': (('s', 's', 'v'), ())}
        body = ''
        for method, (ins, outs) in methods.items():
            inputs, outputs = args.get(method, (ins, outs))
            arguments = ''.join(f'<arg type="{arg}" direction="in"/>' for arg in inputs)
            arguments += ''.join(f'<arg type="{arg}" direction="out"/>' for arg in outputs)
            body += f'<method name="{method}">{arguments}</method>'
        node = Gio.DBusNodeInfo.new_for_xml(f'<node><interface name="{interface}">{body}</interface></node>')
        self.registrations[(path, interface)] = self.conn.register_object(path, node.interfaces[0],
                                                                           self.handle, None, None)

    def handle(self, _conn, sender, path, interface, method, parameters, inv):
        self.calls.append((method, path))
        if method in self.errors:
            inv.return_dbus_error(self.errors.pop(method), 'Fixture error')
            return
        args = parameters.unpack()
        if method == 'GetManagedObjects':
            inv.return_value(variant('(a{oa{sa{sv}}})', self.objects))
            return
        if method == 'RegisterAgent':
            self.agent = (sender, args[0])
        elif method == 'UnregisterAgent':
            self.agent = None
        elif method == 'Set':
            self.change(path, args[0], **{args[1]: args[2]})
        elif method in ('StartDiscovery', 'StopDiscovery'):
            self.change(path, ADAPTER, Discovering=method == 'StartDiscovery')
        elif method == 'RemoveDevice':
            self.remove(args[0])
        elif method in ('Connect', 'Disconnect'):
            self.change(path, DEVICE, Connected=method == 'Connect')
        elif method == 'Pair':
            self.pair = inv
            request, signature, values = self.agent_request
            if request == 'DisplayPinCode' or request == 'DisplayPasskey':
                self.ask(request, signature, (path, *values), lambda *_: None)
            else:
                self.ask(request, signature, (path, *values),
                         lambda conn, result: self.paired(conn, result, path, inv))
            return
        elif method == 'CancelPairing' and self.pair:
            pending, self.pair = self.pair, None
            pending.return_dbus_error('org.bluez.Error.AuthenticationCanceled', 'Fixture canceled')
        inv.return_value(None)

    def ask(self, method, signature, args, callback):
        self.conn.call(*self.agent, 'org.bluez.Agent1', method, variant(f'({signature})', *args), None,
                       Gio.DBusCallFlags.NONE, 10000, None, callback)

    def paired(self, conn, result, path, inv):
        try:
            reply = conn.call_finish(result)
        except GLib.Error:
            if self.pair == inv:
                self.pair = None
                inv.return_dbus_error('org.bluez.Error.AuthenticationRejected', 'Fixture rejected')
        else:
            self.agent_replies.append(reply.unpack())
            if self.pair == inv:
                self.pair = None
                self.change(path, DEVICE, Paired=True)
                inv.return_value(None)

    def change(self, path, interface, **updates):
        values = properties(**updates)
        self.objects[path][interface].update(values)
        self.conn.emit_signal(None, path, PROPERTIES, 'PropertiesChanged',
                              variant('(sa{sv}as)', interface, values, []))

    def add(self, path, interfaces):
        self.objects[path] = interfaces
        self.register_device(path, interfaces)
        self.conn.emit_signal(None, '/', OBJECT_MANAGER, 'InterfacesAdded',
                              variant('(oa{sa{sv}})', path, interfaces))

    def remove(self, path):
        interfaces = self.objects.pop(path)
        self.conn.emit_signal(None, '/', OBJECT_MANAGER, 'InterfacesRemoved',
                              variant('(oas)', path, list(interfaces)))
        for key in list(self.registrations):
            if key[0] == path:
                self.conn.unregister_object(self.registrations.pop(key))

    def close(self):
        self.conn.close_sync(None)
