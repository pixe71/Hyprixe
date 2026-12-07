"""Asynchronous BlueZ client, with discovery and Agent1 scoped to a private bus connection."""

from dataclasses import dataclass

from bt_agent import AGENT_PATH, MANAGER, PairingAgent
from bt_model import ADAPTER, BATTERY, DEVICE, State, snapshot


BLUEZ = 'org.bluez'
PROPERTIES = 'org.freedesktop.DBus.Properties'
SCAN_SECONDS = 20
CALL_MS = 10000
OPERATION_MS = 90000
ADAPTER_SETTINGS = {'power': 'Powered', 'visibility': 'Discoverable', 'pairable': 'Pairable'}
DEVICE_METHODS = {'pair': 'Pair', 'connect': 'Connect', 'disconnect': 'Disconnect'}


@dataclass(frozen=True)
class Operation:
    kind: str
    path: str
    adapter: str
    done: object


class BlueZ:
    def __init__(self, Gio, GLib, changed, prompt, *, address=None, agent_timeout=45):
        self.Gio, self.GLib = Gio, GLib
        self.changed, self.address = changed, address
        self.connection = self.manager = self.owner = None
        self.closed = self.registered = self.registering = self.unregistering = False
        self.state = State()
        self.operation = None
        self.waiting_for_agent = self.canceling = False
        self.requested_scan = self.owned_scan = self.scan_call = ''
        self.scan_timer = self.refresh_id = self.retry_id = 0
        self.scan_done = None
        self.export_id = 0
        self.agent = PairingAgent(Gio, GLib, self.agent_context, prompt, self.agent_expired,
                                  self.agent_released, agent_timeout)

    def start(self):
        self.retry_id = 0
        if self.closed:
            return False
        Gio = self.Gio
        try:
            address = self.address or Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
            flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
            Gio.DBusConnection.new_for_address(address, flags, None, None, self.bus_ready)
        except self.GLib.Error:
            self.retry()
        return False

    def retry(self):
        if not self.closed and not self.retry_id:
            self.state = State('unavailable')
            self.changed(self.state)
            self.retry_id = self.GLib.timeout_add_seconds(3, self.start)

    def bus_ready(self, _source, result):
        try:
            connection = self.Gio.DBusConnection.new_for_address_finish(result)
        except self.GLib.Error:
            self.retry()
            return
        if self.closed:
            connection.close(None, None)
            return
        self.connection = connection
        connection.set_exit_on_close(False)
        connection.connect('closed', self.bus_closed)
        self.export_id = self.agent.export(connection)
        flags = self.Gio.DBusObjectManagerClientFlags.DO_NOT_AUTO_START
        self.Gio.DBusObjectManagerClient.new(connection, flags, BLUEZ, '/', None, None, None,
                                             self.manager_ready, connection)

    def bus_closed(self, connection, *_args):
        if not self.closed and self.connection == connection:
            self.connection = self.manager = None
            self.owner_changed()
            self.retry()

    def manager_ready(self, _source, result, connection):
        if self.closed or self.connection != connection:
            return
        try:
            self.manager = self.Gio.DBusObjectManagerClient.new_finish(result)
        except self.GLib.Error:
            self.connection = None
            connection.close(None, None)
            self.retry()
            return
        self.manager.connect('notify::name-owner', self.owner_changed)
        for signal in ('object-added', 'object-removed', 'interface-added', 'interface-removed',
                       'interface-proxy-properties-changed'):
            self.manager.connect(signal, self.queue_refresh)
        self.owner_changed()

    def owner_changed(self, *_args):
        owner = self.manager.get_name_owner() if self.manager else None
        if owner != self.owner:
            self.owner = owner
            self.registered = self.registering = self.unregistering = False
            self.agent.dismiss()
            self.finish(self.operation, 'service-changed')
            self.clear_scan()
        self.queue_refresh()

    def queue_refresh(self, *_args):
        if not self.closed and not self.refresh_id:
            self.refresh_id = self.GLib.idle_add(self.refresh)

    def refresh(self):
        self.refresh_id = 0
        if not self.owner:
            self.state = State('missing' if self.manager else 'unavailable')
        else:
            objects = {}
            for proxy in self.manager.get_objects():
                interfaces = {}
                for interface in proxy.get_interfaces():
                    name = interface.get_interface_name()
                    if name in (ADAPTER, DEVICE, BATTERY):
                        interfaces[name] = {key: value.unpack() for key in interface.get_cached_property_names()
                                            if (value := interface.get_cached_property(key)) is not None}
                if interfaces:
                    objects[proxy.get_object_path()] = interfaces
            self.state = snapshot(objects)
            if self.operation and self.operation.path not in objects and self.operation.kind != 'forget':
                self.finish(self.operation, 'device-gone')
            elif self.operation and self.operation.adapter not in objects:
                self.finish(self.operation, 'device-gone')
            active_adapters = {adapter.path for adapter in self.state.adapters if adapter.powered}
            scan = self.owned_scan or self.requested_scan
            if scan and scan not in active_adapters:
                self.stop_scan()
        self.changed(self.state)
        return False

    def variant(self, signature, *values):
        return self.GLib.Variant(signature, values)

    def call(self, path, interface, method, parameters, done, timeout=CALL_MS):
        connection, owner = self.connection, self.owner

        def finish(_conn, result):
            if not self.closed and connection == self.connection and owner == self.owner:
                done(self.error_from_reply(connection, result))

        flags = self.Gio.DBusCallFlags.NO_AUTO_START
        connection.call(owner, path, interface, method, parameters, None, flags, timeout, None, finish)

    def error_from_reply(self, connection, result):
        try:
            connection.call_finish(result)
            return None
        except self.GLib.Error as error:
            remote = self.Gio.DBusError.get_remote_error(error)
            return remote.rsplit('.', 1)[-1] if remote else (
                'TimedOut' if error.matches(self.Gio.io_error_quark(), self.Gio.IOErrorEnum.TIMED_OUT) else 'Failed')

    def register_agent(self):
        if not self.owner or self.registered or self.registering or self.unregistering:
            return
        self.registering = True

        def registered(error):
            self.registering = False
            self.registered = error is None
            if self.operation and self.operation.kind in ('pair', 'connect') and self.waiting_for_agent:
                self.waiting_for_agent = False
                if error:
                    self.finish(self.operation, error)
                else:
                    self.run_device(self.operation)
            elif self.registered:
                self.unregister_agent()

        self.call('/org/bluez', MANAGER, 'RegisterAgent', self.variant('(os)', AGENT_PATH, 'KeyboardDisplay'),
                  registered)

    def unregister_agent(self):
        if not self.owner or not self.registered or self.unregistering:
            return
        self.unregistering = True

        def unregistered(error):
            self.unregistering = False
            self.registered = False
            if error not in (None, 'DoesNotExist'):
                # Dropping our private connection also releases the agent.
                self.connection.close(None, None)
            elif self.waiting_for_agent:
                self.register_agent()

        self.call('/org/bluez', MANAGER, 'UnregisterAgent', self.variant('(o)', AGENT_PATH), unregistered)

    def agent_context(self):
        active = self.operation
        path = (active.path if active and active.kind in ('pair', 'connect') and
                self.registered and not self.waiting_for_agent and not self.canceling else None)
        return self.owner, path

    def agent_released(self):
        self.registered = False
        if self.operation and self.operation.kind in ('pair', 'connect') and not self.waiting_for_agent:
            self.cancel_operation('Canceled')

    def agent_expired(self):
        self.cancel_operation('AuthenticationTimeout')

    def finish(self, operation, error):
        if operation is None or self.operation is not operation:
            return
        self.operation = None
        self.waiting_for_agent = self.canceling = False
        self.agent.dismiss()
        if operation.kind in ('pair', 'connect'):
            self.unregister_agent()
        operation.done(error)
        self.queue_refresh()

    def change(self, kind, path, value, done):
        if self.closed or not self.owner:
            done('service-changed')
            return
        if self.operation:
            done('InProgress')
            return
        adapter = next((item for item in self.state.adapters if item.path == path), None)
        device = next((item for item in self.state.devices if item.path == path), None)
        if (kind in ADAPTER_SETTINGS and adapter is None) or (kind not in ADAPTER_SETTINGS and device is None):
            done('device-gone')
            return
        operation = self.operation = Operation(kind, path, adapter.path if adapter else device.adapter, done)
        self.waiting_for_agent = self.canceling = False
        self.queue_refresh()
        if kind in ADAPTER_SETTINGS:
            self.set_property(operation, ADAPTER, ADAPTER_SETTINGS[kind], value)
        elif kind == 'trust':
            self.set_property(operation, DEVICE, 'Trusted', value)
        elif kind == 'forget':
            self.call(operation.adapter, ADAPTER, 'RemoveDevice', self.variant('(o)', path),
                      lambda error: self.finish(operation, error))
        elif kind in ('pair', 'connect') and (not self.registered or self.unregistering):
            self.waiting_for_agent = True
            self.register_agent()
        else:
            self.run_device(operation)

    def set_property(self, operation, interface, prop, value):
        parameters = self.variant('(ssv)', interface, prop, self.GLib.Variant('b', value))
        self.call(operation.path, PROPERTIES, 'Set', parameters, lambda error: self.finish(operation, error))

    def run_device(self, operation):
        def finished(error):
            if self.operation == operation and not self.canceling:
                if error in ('TimedOut', 'NoReply') and operation.kind in ('pair', 'connect'):
                    self.cancel_operation(error)
                else:
                    self.finish(operation, error)

        self.call(operation.path, DEVICE, DEVICE_METHODS[operation.kind], None, finished, OPERATION_MS)

    def cancel_operation(self, reason='Canceled'):
        operation = self.operation
        if not operation or operation.kind not in ('pair', 'connect') or self.canceling:
            return
        if self.waiting_for_agent or not self.owner:
            self.finish(operation, reason)
            return
        self.canceling = True
        self.agent.dismiss()
        method = 'CancelPairing' if operation.kind == 'pair' else 'Disconnect'
        self.call(operation.path, DEVICE, method, None,
                  lambda _error: self.finish(operation, reason), timeout=3000)

    def scan(self, path, done):
        if not self.owner or not any(adapter.path == path and adapter.powered for adapter in self.state.adapters):
            done('NotReady')
            return
        self.requested_scan = path
        self.scan_done = done
        self.sync_scan()

    def stop_scan(self):
        self.requested_scan = ''
        if self.scan_timer:
            self.GLib.source_remove(self.scan_timer)
            self.scan_timer = 0
        self.sync_scan()

    def end_scan(self):
        self.scan_timer = 0
        self.stop_scan()
        return False

    def clear_scan(self):
        self.requested_scan = self.owned_scan = self.scan_call = ''
        self.scan_done = None
        self.stop_scan()

    def sync_scan(self):
        if self.closed or not self.owner or self.scan_call or self.owned_scan == self.requested_scan:
            return
        path = self.scan_call = self.owned_scan or self.requested_scan
        start = not self.owned_scan

        def finished(error):
            self.scan_call = ''
            if start and error is None:
                self.owned_scan = path
                if self.requested_scan == path:
                    self.scan_timer = self.GLib.timeout_add_seconds(SCAN_SECONDS, self.end_scan)
            elif start and self.requested_scan == path:
                self.requested_scan = ''
            elif not start:
                self.owned_scan = ''
            if self.scan_done:
                self.scan_done(error)
            self.sync_scan()
            self.queue_refresh()

        self.call(path, ADAPTER, 'StartDiscovery' if start else 'StopDiscovery', None, finished)
        self.queue_refresh()

    def close(self, done):
        self.closed = True
        self.agent.dismiss()
        for token in (self.refresh_id, self.retry_id, self.scan_timer):
            if token:
                self.GLib.source_remove(token)
        self.refresh_id = self.retry_id = self.scan_timer = 0
        connection, owner = self.connection, self.owner
        if connection is None or connection.is_closed():
            done()
            return
        operation = self.operation
        cleanup = []
        if owner and self.owned_scan:
            cleanup.append((self.owned_scan, ADAPTER, 'StopDiscovery', None))
        if owner and operation and operation.kind == 'pair' and not self.waiting_for_agent:
            cleanup.append((operation.path, DEVICE, 'CancelPairing', None))
        if owner and self.registered and not self.unregistering:
            cleanup.append(('/org/bluez', MANAGER, 'UnregisterAgent', self.variant('(o)', AGENT_PATH)))

        def disconnect():
            if self.export_id:
                connection.unregister_object(self.export_id)
            connection.close(None, lambda *_args: done())

        def cleaned(*_args):
            cleanup.pop()
            if not cleanup:
                disconnect()

        if not cleanup:
            disconnect()
            return
        for path, interface, method, parameters in tuple(cleanup):
            connection.call(owner, path, interface, method, parameters, None,
                            self.Gio.DBusCallFlags.NO_AUTO_START, 1200, None, cleaned)
