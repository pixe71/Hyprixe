"""NetworkManager through libnm. All IPC and mutations use asynchronous APIs."""

import time
import uuid

from ip_config import EditableProfile, read_profile
from ip_transaction import IPTransaction
from model import (AccessPoint, Interface, Profile, State, OPEN, OWE, WPA2, WPA3, TRANSITION,
                   WEP, ENTERPRISE, UNKNOWN, PERSONAL, group_networks, security_kind, ssid_label,
                   valid_password)


NM_PATH = '/org/freedesktop/NetworkManager'
NM_INTERFACE = 'org.freedesktop.NetworkManager'
AUTH_FAILURES = {'no-secrets', 'login-failed', 'supplicant-disconnect', 'supplicant-failed',
                 'supplicant-config-failed', 'supplicant-timeout'}


def describe_failure(active_reason, device_reason):
    reasons = {active_reason, device_reason}
    if reasons & AUTH_FAILURES:
        return 'L’authentification Wi-Fi a échoué. Vérifiez le mot de passe puis réessayez.', True
    if reasons & {'ip-config-invalid', 'ip-config-unavailable', 'dhcp-error', 'dhcp-failed', 'dhcp-start-failed'}:
        return 'Le réseau n’a pas fourni de configuration IP. Vérifiez le routeur et réessayez.', False
    if reasons & {'ssid-not-found', 'device-removed', 'device-disconnected'}:
        return 'Le réseau ou l’interface Wi-Fi n’est plus disponible.', False
    return 'La connexion Wi-Fi a échoué. Vérifiez le signal puis réessayez.', False


def profile_security(profile):
    setting = profile.get_setting_wireless_security()
    if setting is None:
        return OPEN
    return {'wpa-psk': WPA2, 'sae': WPA3, 'owe': OWE, 'none': WEP,
            'wpa-eap': ENTERPRISE, 'wpa-eap-suite-b-192': ENTERPRISE, 'ieee8021x': ENTERPRISE
            }.get(setting.get_key_mgmt(), UNKNOWN)


def new_connection(nm, glib, ssid, security, password, hidden, remember):
    connection = nm.SimpleConnection.new()
    settings = nm.SettingConnection.new()
    settings.props.id = ssid_label(ssid)
    settings.props.uuid = str(uuid.uuid4())
    settings.props.type = '802-11-wireless'
    settings.props.autoconnect = remember
    settings.add_permission('user', glib.get_user_name(), None)
    connection.add_setting(settings)
    wifi = nm.SettingWireless.new()
    wifi.props.ssid = glib.Bytes.new(ssid)
    wifi.props.mode = 'infrastructure'
    wifi.props.hidden = hidden
    connection.add_setting(wifi)
    if security != OPEN:
        secret = nm.SettingWirelessSecurity.new()
        secret.props.key_mgmt = security
        if security in PERSONAL:
            secret.props.psk = password
        connection.add_setting(secret)
    return connection


class NMBackend:
    def __init__(self, nm, gio, glib, changed):
        self.nm, self.gio, self.glib = nm, gio, glib
        self.changed = changed
        self.cancel = gio.Cancellable()
        self.client = None
        self.state = State()
        self.service = 'loading'
        self.preferred = ''
        self.scan_request = None
        self.timer = 0

    def start(self):
        if self.timer:
            return
        self.timer = self.glib.timeout_add(850, self.refresh)
        self.initialize()

    def initialize(self):
        self.service = 'loading'
        self.refresh()

        def loaded(_source, result):
            if self.cancel.is_cancelled():
                return
            try:
                self.client = self.nm.Client.new_finish(result)
            except self.glib.Error:
                self.service = 'unavailable'
            self.refresh()

        try:
            self.nm.Client.new_async(self.cancel, loaded)
        except self.glib.Error:
            self.service = 'unavailable'
            self.refresh()

    def close(self):
        self.cancel.cancel()
        if self.timer:
            self.glib.source_remove(self.timer)
            self.timer = 0

    def select(self, path):
        if self.scan_request and self.nm.Object.get_path(self.scan_request[0]) != path:
            self.scan_request = None
        self.preferred = path
        self.refresh()

    def access_point(self, ap, *, active=False, profiles=()):
        security_flags = getattr(self.nm, '80211ApSecurityFlags')
        privacy = bool(ap.get_flags() & getattr(self.nm, '80211ApFlags').PRIVACY)
        flags = ap.get_rsn_flags() | ap.get_wpa_flags()
        security = security_kind(
            privacy, flags & security_flags.KEY_MGMT_PSK, flags & security_flags.KEY_MGMT_SAE,
            flags & (security_flags.KEY_MGMT_OWE | security_flags.KEY_MGMT_OWE_TM),
            flags & (security_flags.KEY_MGMT_802_1X | security_flags.KEY_MGMT_EAP_SUITE_B_192), flags,
        )
        ssid = ap.get_ssid()
        profile = next((p.get_uuid() for p in profiles if ap.connection_valid(p)), '')
        return AccessPoint(ap.get_path(), bytes(ssid.get_data()) if ssid else b'', security,
                           ap.get_strength(), ap.get_frequency(), active, profile)

    def snapshot(self):
        if self.client is None:
            return State(service=self.service)
        if not self.client.get_nm_running():
            return State(service='missing')
        client = self.client
        wifi = client.wireless_get_enabled()
        hardware = client.wireless_hardware_get_enabled()
        devices = sorted((device for device in client.get_devices()
                          if isinstance(device, (self.nm.DeviceWifi, self.nm.DeviceEthernet))),
                         key=lambda device: device.get_iface())
        interfaces = tuple(self.interface(device) for device in devices)
        adapters = tuple(device for device in interfaces if device.wifi)
        selected = next((device for device in adapters if device.path == self.preferred), None)
        if selected is None and adapters:
            selected = min(adapters, key=lambda device: (not device.managed, device.state != 'activated'))
        wifi_devices = [device for device in devices if isinstance(device, self.nm.DeviceWifi) and device.get_managed()]
        connections = [conn for conn in client.get_connections()
                       if conn.get_setting_wireless() is not None
                       and not conn.get_flags() & (self.nm.SettingsConnectionFlags.VOLATILE
                                                   | self.nm.SettingsConnectionFlags.NM_GENERATED
                                                   | self.nm.SettingsConnectionFlags.EXTERNAL)]
        connections.sort(key=lambda conn: (-conn.get_setting_connection().get_timestamp(), conn.get_uuid()))
        active = {device.profile for device in interfaces}
        profiles = tuple(self.profile(conn, wifi_devices, active) for conn in connections)
        networks = ()
        if wifi and selected is not None and selected.managed:
            device = next(device for device in devices if self.nm.Object.get_path(device) == selected.path)
            compatible = [conn for conn in connections if device.connection_valid(conn)]
            current = selected.access_point.path if selected.access_point else ''
            networks = group_networks(self.access_point(ap, active=ap.get_path() == current, profiles=compatible)
                                      for ap in device.get_access_points()
                                      if ap.get_mode() == getattr(self.nm, '80211Mode').INFRA)
        return State('running', wifi, hardware, interfaces, selected.path if selected else '',
                     networks, profiles, self.scan_request is not None)

    def refresh(self):
        if self.scan_request is not None:
            self.check_scan()
        state = self.snapshot()
        if state != self.state:
            self.state = state
            self.changed(state)
        return True

    def interface(self, device):
        def addresses(config):
            return tuple(f'{address.get_address()}/{address.get_prefix()}'
                         for address in config.get_addresses()) if config else ()

        wifi = isinstance(device, self.nm.DeviceWifi)
        active = device.get_active_connection()
        ap = device.get_active_access_point() if wifi else None
        # NM.Device.get_path() reports the hardware path. IPC uses NM.Object's D-Bus path.
        return Interface(self.nm.Object.get_path(device), device.get_iface(), wifi, device.get_managed(),
                         device.get_state().value_nick, device.get_hw_address() or '',
                         addresses(device.get_ip4_config()), addresses(device.get_ip6_config()),
                         False if wifi else device.get_carrier(), active.get_uuid() if active else '',
                         self.access_point(ap, active=True) if ap else None)

    def profile(self, connection, devices, active):
        settings = connection.get_setting_connection()
        wireless = connection.get_setting_wireless()
        ssid = wireless.get_ssid()
        return Profile(connection.get_uuid(), settings.get_id(), bytes(ssid.get_data()) if ssid else b'',
                       profile_security(connection), wireless.get_hidden(), settings.get_autoconnect(),
                       tuple(self.nm.Object.get_path(device) for device in devices if device.connection_valid(connection)),
                       connection.get_uuid() in active)

    def device(self, path):
        if not path or self.client is None or not self.client.get_nm_running():
            return None
        return self.client.get_device_by_path(path)

    def connection(self, uuid):
        if self.client is None or not self.client.get_nm_running():
            return None
        return self.client.get_connection_by_uuid(uuid)

    def editable_profiles(self, path):
        device = self.device(path)
        if not device or not device.get_managed():
            return ()
        current = device.get_active_connection()
        active_uuid = current.get_uuid() if current else ''
        flags = self.nm.SettingsConnectionFlags
        kind = '802-11-wireless' if isinstance(device, self.nm.DeviceWifi) else '802-3-ethernet'
        profiles = [profile for profile in self.client.get_connections()
                    if profile.get_connection_type() == kind and device.connection_valid(profile)
                    and not profile.get_flags() & (flags.EXTERNAL | flags.VOLATILE)]
        profiles.sort(key=lambda profile: (profile.get_uuid() != active_uuid, profile.get_id().casefold(),
                                           profile.get_uuid()))
        return tuple(EditableProfile(profile.get_uuid(), profile.get_id(), path, profile.get_version_id(),
                                     read_profile(profile)) for profile in profiles)

    def ip_transaction(self, profile, settings, ready, finished):
        return IPTransaction(self, profile, settings, ready, finished)

    def error_message(self, error, fallback):
        if isinstance(error, self.glib.Error):
            remote = self.gio.DBusError.get_remote_error(error) or ''
            denied = (error.matches(self.nm.ManagerError.quark(), self.nm.ManagerError.PERMISSIONDENIED)
                      or error.matches(self.nm.SettingsError.quark(), self.nm.SettingsError.PERMISSIONDENIED)
                      or error.matches(self.gio.DBusError.quark(), self.gio.DBusError.ACCESS_DENIED))
            if denied or remote.endswith(('PermissionDenied', 'AccessDenied', 'NotAuthorized')):
                return 'Autorisation refusée par NetworkManager. Vérifiez les permissions de la session.'
        # Do not expose raw D-Bus errors, which can contain connection settings.
        return fallback

    def call(self, async_method, finish, arguments, fallback, done):
        def completed(_source, result):
            if self.cancel.is_cancelled():
                return
            try:
                finish(result)
            except self.glib.Error as error:
                done(self.error_message(error, fallback))
            else:
                done(None)
            self.refresh()

        async_method(*arguments, self.cancel, completed)

    def set_wifi(self, enabled, done):
        self.call(self.client.dbus_set_property, self.client.dbus_set_property_finish,
                  (NM_PATH, NM_INTERFACE, 'WirelessEnabled', self.glib.Variant('b', enabled), 15000),
                  'Impossible de modifier l’état du Wi-Fi.', done)

    def scan(self, path, done):
        device = self.device(path)
        if not device or not device.get_managed() or not self.client.wireless_get_enabled():
            done('Cette interface Wi-Fi n’est pas disponible.')
            return
        if self.scan_request is not None:
            return
        request = (device, device.get_last_scan(), time.monotonic() + 15, done)
        self.scan_request = request

        def finished(error):
            if error and self.scan_request is request:
                self.scan_request = None
                done(error)

        self.call(device.request_scan_async, device.request_scan_finish, (),
                  'La recherche a été refusée. Attendez quelques secondes puis réessayez.', finished)
        self.refresh()

    def check_scan(self):
        device, previous, deadline, done = self.scan_request
        error = None
        if self.device(self.nm.Object.get_path(device)) is None or not self.client.wireless_get_enabled():
            error = 'La recherche a été interrompue.'
        elif device.get_last_scan() == previous:
            if time.monotonic() < deadline:
                return
            error = 'La recherche Wi-Fi n’a pas abouti. Réessayez.'
        self.scan_request = None
        done(error)

    def disconnect(self, path, done):
        device = self.device(path)
        if device is None:
            done('L’interface n’est plus disponible.')
            return
        self.call(device.disconnect_async, device.disconnect_finish, (),
                  'Impossible de déconnecter l’interface.', done)

    def delete(self, uuid, done):
        connection = self.connection(uuid)
        if connection is None:
            done('Le profil a déjà été supprimé.')
            return
        self.call(connection.delete_async, connection.delete_finish, (),
                  'Impossible de supprimer ce profil enregistré.', done)

    def connect(self, path, ssid, security, *, ap_path='', profile='', hidden=False,
                password='', remember=False, done):
        device = self.device(path)
        if not device or not device.get_managed() or not self.client.wireless_get_enabled():
            done('Cette interface Wi-Fi n’est plus disponible.', False)
            return
        ap = device.get_access_point_by_path(ap_path) if ap_path else None
        if ap_path and (ap is None or self.access_point(ap).ssid != ssid):
            done('Ce point d’accès n’est plus disponible. Actualisez la liste.', False)
            return
        if profile:
            connection = self.connection(profile)
            wireless = connection.get_setting_wireless() if connection else None
            known_ssid = wireless.get_ssid() if wireless else None
            if (not known_ssid or bytes(known_ssid.get_data()) != ssid
                    or not device.connection_valid(connection) or (ap and not ap.connection_valid(connection))):
                done('Le profil ne correspond plus à cette interface ou à ce réseau.', False)
                return
            action = self.client.activate_connection_async
            finish = self.client.activate_connection_finish
            arguments = (connection, device, ap_path or None)
        else:
            if security not in (OPEN, OWE, WPA2, WPA3) or not valid_password(security, password):
                done('Vérifiez le type de sécurité et le format du mot de passe.', True)
                return
            try:
                connection = new_connection(self.nm, self.glib, ssid, security, password, hidden, remember)
            except (ValueError, TypeError, self.glib.Error):
                done('Impossible de préparer la connexion. Vérifiez les paramètres.', False)
                return
            if ap and not ap.connection_valid(connection):
                done('Le type de sécurité ne correspond plus à ce point d’accès.', False)
                return
            action = self.client.add_and_activate_connection2
            finish = self.client.add_and_activate_connection2_finish
            options = self.glib.Variant('a{sv}', {'persist': self.glib.Variant('s', 'volatile')})
            arguments = (connection, device, ap_path or None, options)

        def activated(_source, result):
            if self.cancel.is_cancelled():
                return
            try:
                active = finish(result)
                if not profile:
                    active, _details = active
            except self.glib.Error as error:
                done(self.error_message(error, 'Impossible de lancer la connexion. Réessayez.'), False)
            else:
                self.watch_activation(active, device, remember and not profile, done)

        try:
            action(*arguments, self.cancel, activated)
        except (ValueError, TypeError, self.glib.Error):
            done('Impossible de préparer la connexion. Vérifiez les paramètres.', False)

    def watch_activation(self, active, device, remember, done):
        deadline = time.monotonic() + 35

        def check():
            if self.cancel.is_cancelled():
                return False
            state = active.get_state()
            if state == self.nm.ActiveConnectionState.ACTIVATED:
                profile = active.get_connection()
                if remember and profile is None:
                    done('Connecté. Le profil temporaire n’a pas pu être enregistré.', False)
                elif remember:
                    self.call(profile.save_async, profile.save_finish, (),
                              'Connecté. NetworkManager n’a pas pu enregistrer le profil.',
                              lambda error: done(error, False))
                else:
                    done(None, False)
            elif state in (self.nm.ActiveConnectionState.DEACTIVATED, self.nm.ActiveConnectionState.DEACTIVATING):
                done(*describe_failure(active.get_state_reason().value_nick, device.get_state_reason().value_nick))
            elif time.monotonic() >= deadline:
                self.client.deactivate_connection_async(active, self.cancel, None)
                done('Délai de connexion dépassé. Vérifiez le réseau ou le mot de passe.', True)
            else:
                return True
            self.refresh()
            return False

        if check():
            self.glib.timeout_add(220, check)
