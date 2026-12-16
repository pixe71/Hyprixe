"""Asynchronous clients for the host's power services."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from gi.repository import Gio, GLib

from hyprixe_i18n import _
from power_model import State, battery, profile_driver, profile_ids, system_command, tlp_device, tlp_values


UPOWER = 'org.freedesktop.UPower'
DEVICE = UPOWER + '.Device'
ROOT = '/org/freedesktop/UPower'
PPD = UPOWER + '.PowerProfiles'
LEGACY = 'net.hadess.PowerProfiles'
PROFILE_PATHS = {PPD: ROOT + '/PowerProfiles', LEGACY: '/net/hadess/PowerProfiles'}
SYSTEMD = 'org.freedesktop.systemd1'
LOGIN = 'org.freedesktop.login1'
TLP_UNITS = ('tlp_2eservice', 'tlp_2dpd_2eservice')
PROPERTIES = 'org.freedesktop.DBus.Properties'
NO_START = Gio.DBusCallFlags.NO_AUTO_START


class PowerBackend:
    def __init__(self, update, report, *, bus=None, sysfs=Path('/sys/class/power_supply')):
        self.update, self.report = update, report
        self.bus, self.sysfs = bus, sysfs
        self.cancel = Gio.Cancellable()
        self.owners = {}
        self.watches, self.signals = [], []
        self.state = State()
        self.profile_endpoint = None
        self.tlp = system_command('tlp')
        self.pkexec = system_command('pkexec')
        self.timer = 0
        self.busy = self.connecting = self.refreshing = self.dirty = False
        self.published_owners = {}
        self.charge_request = None

    def start(self):
        if self.bus is not None:
            self.watch()
            return
        if self.connecting:
            return
        self.connecting = True

        def connected(_source, result):
            self.connecting = False
            try:
                self.bus = Gio.bus_get_finish(result)
            except GLib.Error:
                if not self.cancel.is_cancelled():
                    self.state = State(connected=True)
                    self.update(self.state)
                return
            if not self.cancel.is_cancelled():
                self.watch()

        Gio.bus_get(Gio.BusType.SYSTEM, self.cancel, connected)

    def watch(self):
        for name in (UPOWER, PPD, LEGACY, SYSTEMD, LOGIN):
            self.watches.append(Gio.bus_watch_name_on_connection(
                self.bus, name, Gio.BusNameWatcherFlags.NONE, self.appeared, self.vanished))
        for interface, member in ((PROPERTIES, 'PropertiesChanged'), (UPOWER, 'DeviceAdded'),
                                  (UPOWER, 'DeviceRemoved')):
            self.signals.append(self.bus.signal_subscribe(
                None, interface, member, None, None, Gio.DBusSignalFlags.NONE, self.changed))

    def appeared(self, _bus, name, owner):
        self.owners[name] = owner
        self.refresh()

    def vanished(self, _bus, name):
        if self.owners.pop(name, None):
            self.profile_endpoint = None
            self.state = State(connected=True)
            self.update(self.state)
        self.refresh()

    def changed(self, _bus, sender, path, _interface, member, args):
        if sender in (self.owners.get(UPOWER), self.owners.get(PPD), self.owners.get(LEGACY), self.owners.get(LOGIN)):
            self.refresh()
        elif sender == self.owners.get(SYSTEMD) and path.rsplit('/', 1)[-1] in TLP_UNITS:
            if member == 'PropertiesChanged' and args.get_child_value(0).get_string() == SYSTEMD + '.Unit':
                self.refresh()

    def close(self):
        self.cancel.cancel()
        if self.timer:
            GLib.source_remove(self.timer)
        for watch in self.watches:
            Gio.bus_unwatch_name(watch)
        for subscription in self.signals:
            self.bus.signal_unsubscribe(subscription)

    def call(self, owner, path, interface, member, args, callback, *, interactive=False):
        flags = NO_START | Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else NO_START

        def finished(bus, result):
            try:
                value = bus.call_finish(result).unpack()
            except GLib.Error as error:
                if not self.cancel.is_cancelled():
                    callback(None, error)
            else:
                if not self.cancel.is_cancelled():
                    callback(value, None)

        self.bus.call(owner, path, interface, member, args, None, flags,
                      120000 if interactive else 2500, self.cancel, finished)

    def batch(self, requests, callback):
        if not requests:
            callback({})
            return
        results = {}

        def received(key, value, error):
            results[key] = (value, error)
            if len(results) == len(requests):
                callback(results)

        for key, request in requests.items():
            self.call(*request, partial(received, key))

    def refresh(self):
        if self.bus is None and not self.cancel.is_cancelled():
            self.start()
            return
        if self.refreshing:
            self.dirty = True
        elif not self.timer and self.bus and not self.cancel.is_cancelled():
            self.timer = GLib.timeout_add(75, self.read)

    def read(self):
        self.timer = 0
        self.refreshing = True
        owners = self.owners.copy()
        requests = {}
        if owner := owners.get(UPOWER):
            requests.update(root=get_all(owner, ROOT, UPOWER),
                            devices=(owner, ROOT, UPOWER, 'EnumerateDevices', None),
                            display=(owner, ROOT, UPOWER, 'GetDisplayDevice', None))
        for name, path in PROFILE_PATHS.items():
            if owner := owners.get(name):
                requests[name] = get_all(owner, path, name)
        if owner := owners.get(SYSTEMD):
            for unit in TLP_UNITS:
                requests[unit] = (owner, '/org/freedesktop/systemd1/unit/' + unit, PROPERTIES, 'Get',
                                  GLib.Variant('(ss)', (SYSTEMD + '.Unit', 'ActiveState')))
        if owner := owners.get(LOGIN):
            requests['policy'] = get_all(owner, '/org/freedesktop/login1', LOGIN + '.Manager')
        self.batch(requests, partial(self.read_devices, owners))
        return GLib.SOURCE_REMOVE

    def read_devices(self, owners, results):
        if owners != self.owners:
            self.complete()
            return
        same_provider = len({owners[name] for name in PROFILE_PATHS if name in owners}) <= 1
        endpoint, profiles = None, {}
        if same_provider:
            for name, path in PROFILE_PATHS.items():
                properties = first(results, name, {})
                if profile_ids(properties):
                    endpoint, profiles = (owners[name], path, name), properties
                    break
        tlp = profile_driver(profiles) == 'tlp'
        unit_states = []
        for unit in TLP_UNITS:
            value, error = results.get(unit, (None, None))
            if value:
                unit_states.append(value[0])
            elif error and Gio.DBusError.get_remote_error(error) in (
                    'org.freedesktop.DBus.Error.UnknownObject', SYSTEMD + '.NoSuchUnit'):
                unit_states.append('inactive')
        tlp |= any(value in ('active', 'activating', 'reloading', 'deactivating') for value in unit_states)
        state = State(connected=True, upower=first(results, 'root'), profiles=profiles,
                      profile_conflict=not same_provider or (tlp and endpoint is not None
                                                             and profile_driver(profiles) != 'tlp'),
                      tlp=tlp, tlp_known=tlp or len(unit_states) == len(TLP_UNITS),
                      policy=first(results, 'policy', {}))
        display = first(results, 'display')
        paths = set(first(results, 'devices', ()))
        requests = {path: get_all(owners[UPOWER], path, DEVICE) for path in paths}
        if display:
            requests['display'] = get_all(owners[UPOWER], display, DEVICE)
        self.batch(requests, partial(self.store_devices, owners, endpoint, state))

    def store_devices(self, owners, endpoint, state, results):
        devices = {path: value[0] for path, (value, _error) in sorted(results.items())
                   if path != 'display' and value and battery(value[0])}
        state = replace(state, display=first(results, 'display', {}), batteries=devices)
        if state.tlp and self.tlp and self.pkexec and devices:
            # Some drivers query the embedded controller on reads. Keep those
            # sysfs reads off the GTK thread.
            task = Gio.Task.new(None, self.cancel,
                                lambda *_: self.publish(owners, endpoint, replace(state, limits=limits)), None)
            limits = {}

            def read_limits(task, *_):
                for path, properties in devices.items():
                    name = tlp_device(properties)
                    if not name:
                        continue
                    try:
                        node = self.sysfs / name
                        values = tuple(int((node / ('charge_control_' + side + '_threshold')).read_text())
                                       for side in ('start', 'end'))
                    except (OSError, ValueError):
                        continue
                    if tlp_values(*values):
                        limits[path] = values
                task.return_boolean(True)

            task.run_in_thread(read_limits)
        else:
            self.publish(owners, endpoint, state)

    def publish(self, owners, endpoint, state):
        if self.cancel.is_cancelled():
            return
        if owners == self.owners:
            self.profile_endpoint = endpoint
            self.published_owners = owners
            self.state = state
            self.update(state)
            if self.charge_request and not self.dirty:
                mode, path, action = self.charge_request
                self.charge_request = None
                if state.charge_backend(path) == mode:
                    action()
                else:
                    self.finish(_('Charge controls are unavailable for this battery.'))
        self.complete()

    def complete(self):
        self.refreshing = False
        if self.dirty:
            self.dirty = False
            self.refresh()

    def can_change(self):
        return not self.busy and self.published_owners == self.owners

    def select_profile(self, profile):
        if not self.can_change() or self.state.profile_conflict or profile not in profile_ids(self.state.profiles):
            return
        owner, path, interface = self.profile_endpoint
        args = GLib.Variant('(ssv)', (interface, 'ActiveProfile', GLib.Variant('s', profile)))
        self.busy = True
        self.call(owner, path, PROPERTIES, 'Set', args, self.finished, interactive=True)

    def set_preset(self, path, enabled):
        def apply_preset():
            self.call(self.owners[UPOWER], path, DEVICE, 'EnableChargeThreshold',
                      GLib.Variant('(b)', (enabled,)), self.finished, interactive=True)

        self.queue_charge('upower', path, apply_preset)

    def set_limits(self, path, limits=None):
        if limits is not None and not tlp_values(*limits):
            self.report(_('The start threshold must be lower than the end threshold.'))
            return
        self.queue_charge('tlp', path, partial(self.apply_limits, path, limits))

    def queue_charge(self, mode, path, action):
        if self.can_change() and self.state.charge_backend(path) == mode:
            # Recheck the battery and the current owner before requesting authorization.
            self.charge_request = mode, path, action
            self.busy = True
            self.refresh()

    def apply_limits(self, path, limits):
        name = tlp_device(self.state.batteries[path])
        values = [] if limits is None else list(map(str, limits))
        command = [self.pkexec, '--disable-internal-agent', self.tlp, 'setcharge', *values, name]
        try:
            process = Gio.Subprocess.new(command, Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self.finish(_('Could not start the authorized TLP operation.'))
            return
        def done(program, result):
            try:
                program.wait_finish(result)
            except GLib.Error:
                self.finish(_('The charge thresholds could not be changed.'))
                return
            message = None
            if not program.get_successful():
                rejected = program.get_if_exited() and program.get_exit_status() in (126, 127)
                message = (_('Authorization was denied or cancelled.') if rejected
                           else _('The charge thresholds could not be changed.'))
            self.finish(message)

        # An authorized write may already be in progress when the panel closes.
        process.wait_async(None, done)

    def finished(self, _value, error):
        message = None
        if error:
            name = Gio.DBusError.get_remote_error(error) or ''
            if name.endswith(('.AccessDenied', '.NotAuthorized', '.NotAuthorizedByPolicy', '.PermissionDenied')):
                message = _('Authorization was denied or cancelled.')
            else:
                message = _('The power service could not apply the change.')
        self.finish(message)

    def finish(self, message):
        self.busy = False
        if not self.cancel.is_cancelled():
            self.report(message)
            self.refresh()


def get_all(owner, path, interface):
    return owner, path, PROPERTIES, 'GetAll', GLib.Variant('(s)', (interface,))


def first(results, key, default=None):
    value, _error = results.get(key, (None, None))
    return value[0] if value else default
