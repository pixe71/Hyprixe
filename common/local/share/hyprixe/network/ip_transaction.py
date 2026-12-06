"""Apply a single profile through libnm with a daemon-owned rollback."""

import time

from ip_config import patch_connection


CONFIRM_SECONDS = 30


def boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class IPTransaction:
    def __init__(self, backend, draft, requested, ready, finished):
        self.backend, self.draft, self.requested = backend, draft, requested
        self.client, self.nm, self.glib = backend.client, backend.nm, backend.glib
        self.ready, self.finished = ready, finished
        self.checkpoint = None
        self.deadline = 0
        self.confirming = False
        self.rolling_back = False
        self.closed = False

    def start(self):
        self.device = self.backend.device(self.draft.path)
        self.profile = self.backend.connection(self.draft.uuid)
        if (not self.device or not self.profile or not self.device.get_managed()
                or not self.device.connection_valid(self.profile) or not self.profile_unchanged()):
            self.complete('Le profil ou l’interface a changé. Rouvrez l’éditeur.')
            return
        if self.requested == self.draft.settings:
            self.complete()
            return
        try:
            self.saved = patch_connection(self.nm, self.profile, self.draft.settings, self.requested, autoconnect=True)
            self.saved.verify()
        except (ValueError, self.glib.Error):
            self.complete('Ces paramètres sont incompatibles avec les réglages existants du profil.')
            return
        active = [conn for conn in self.client.get_active_connections() if conn.get_uuid() == self.draft.uuid]
        ip_changed = (self.requested.ipv4, self.requested.ipv6) != (self.draft.settings.ipv4, self.draft.settings.ipv6)
        if not active or not ip_changed:
            self.save(self.complete)
        elif (len(active) != 1 or active[0].get_devices() != [self.device]
              or self.device.get_state() != self.nm.DeviceState.ACTIVATED):
            self.complete('Ouvrez l’éditeur sur l’interface où ce profil est connecté.')
        else:
            self.active_path = active[0].get_path()
            self.applied(self.prepare)

    def profile_unchanged(self):
        return (self.draft.version > 0 and self.profile.get_version_id() == self.draft.version
                and self.backend.connection(self.draft.uuid) == self.profile)

    def active_unchanged(self):
        current = self.device.get_active_connection()
        return (self.backend.device(self.draft.path) == self.device and self.device.get_managed()
                and current is not None and current.get_path() == self.active_path
                and current.get_uuid() == self.draft.uuid)

    def call(self, method, finish, args, received, fallback, failed=None):
        def result(_source, response):
            if self.closed or self.rolling_back or self.backend.cancel.is_cancelled():
                return
            try:
                value = finish(response)
            except self.glib.Error as error:
                (failed or self.abort)(self.backend.error_message(error, fallback))
            else:
                received(value)

        method(*args, self.backend.cancel, result)

    def applied(self, received):
        self.call(self.device.get_applied_connection_async, self.device.get_applied_connection_finish, (0,),
                  received, 'Impossible de lire la configuration IP active.')

    def reapply(self, connection, version, received):
        self.call(self.device.reapply_async, self.device.reapply_finish,
                  (connection, version, int(self.nm.DeviceReapplyFlags.PRESERVE_EXTERNAL_IP)),
                  received, 'NetworkManager n’a pas pu appliquer ces réglages à l’interface.')

    def prepare(self, applied):
        previous, version = applied
        if not version or previous.get_uuid() != self.draft.uuid or not self.active_unchanged():
            self.complete('La connexion active a changé. Rouvrez l’éditeur.')
            return
        try:
            self.live = patch_connection(self.nm, previous, self.draft.settings, self.requested, autoconnect=False)
            self.live.verify()
        except (ValueError, self.glib.Error):
            self.complete('Ces paramètres sont incompatibles avec la configuration active.')
            return
        self.previous = previous
        self.original_version = version
        self.call(self.client.checkpoint_create, self.client.checkpoint_create_finish,
                  ([self.device], CONFIRM_SECONDS, self.nm.CheckpointCreateFlags.NONE),
                  self.checkpoint_ready, 'Impossible de sécuriser la modification avec un checkpoint.')

    def checkpoint_ready(self, checkpoint):
        self.checkpoint = checkpoint
        self.deadline = checkpoint.get_created() / 1000 + checkpoint.get_rollback_timeout()
        if not self.preview_valid():
            self.abort('Le profil, l’interface ou le checkpoint a changé.')
            return
        # NM increments the applied version for an autoconnect difference, then
        # restores that property itself. This changes neither the IP nor the
        # saved profile. Rollback now invalidates the version even if PolicyKit
        # is still deciding on a subsequent Reapply request.
        armed = self.nm.SimpleConnection.new_clone(self.previous)
        setting = armed.get_setting_connection()
        setting.props.autoconnect = not setting.get_autoconnect()
        self.reapply(armed, self.original_version, lambda _result: self.applied(self.armed))

    def armed(self, applied):
        connection, version = applied
        if (not self.preview_valid() or not version or version == self.original_version
                or not connection.compare(self.previous, self.nm.SettingCompareFlags.IGNORE_SECRETS)):
            self.abort('Impossible de protéger la configuration active contre une modification concurrente.')
            return
        self.reapply(self.live, version, lambda _result: self.applied(self.preview_applied))

    def preview_applied(self, applied):
        connection, self.preview_version = applied
        if not self.preview_valid() or not connection.compare(self.live, self.nm.SettingCompareFlags.IGNORE_SECRETS):
            self.abort('La configuration IP active ne correspond pas à l’aperçu.')
            return
        self.extend(self.show_confirmation)

    def preview_valid(self):
        return (boot_time() < self.deadline and self.checkpoint in self.client.get_checkpoints()
                and self.active_unchanged() and self.profile_unchanged())

    def extend(self, received):
        earliest = boot_time() + CONFIRM_SECONDS

        def extended(_result):
            advertised = self.checkpoint.get_created() / 1000 + self.checkpoint.get_rollback_timeout()
            # The daemon rounds its property to the nearest second. Use a
            # lower bound so the button can't outlive the daemon's timer.
            self.deadline = max(earliest, advertised - 0.5)
            received()

        self.call(self.client.checkpoint_adjust_rollback_timeout, self.client.checkpoint_adjust_rollback_timeout_finish,
                  (self.checkpoint.get_path(), CONFIRM_SECONDS), extended,
                  'NetworkManager n’a pas pu prolonger le checkpoint.')

    def show_confirmation(self):
        if not self.preview_valid():
            self.abort('La configuration active a changé pendant l’aperçu.')
            return
        self.ready(self.deadline)

    def keep(self):
        if self.closed or self.rolling_back or self.confirming:
            return
        if not self.preview_valid():
            self.abort('Le délai de confirmation a expiré ou la connexion a changé.')
            return
        self.confirming = True
        self.extend(lambda: self.applied(self.commit))

    def commit(self, applied):
        _connection, version = applied
        if version != self.preview_version or not self.preview_valid():
            self.abort('La connexion a changé avant l’enregistrement.')
            return
        self.save(lambda: self.call(self.client.checkpoint_destroy, self.client.checkpoint_destroy_finish,
                                   (self.checkpoint.get_path(),), lambda _result: self.complete(),
                                   'Le checkpoint a expiré avant la confirmation.'))

    def save(self, received):
        flags = self.nm.SettingsUpdate2Flags
        settings = self.saved.to_dbus(self.nm.ConnectionSerializationFlags.NO_SECRETS)
        options = self.glib.Variant('a{sv}', {'version-id': self.glib.Variant('t', self.draft.version)})
        self.call(self.profile.update2, self.profile.update2_finish,
                  (settings, flags.TO_DISK | flags.NO_REAPPLY, options),
                  lambda _result: received(), 'Impossible d’enregistrer le profil. Rechargez-le avant de réessayer.')

    def abort(self, message=None):
        if self.closed or self.rolling_back:
            return
        if not self.checkpoint:
            self.complete(message)
            return
        self.rolling_back = True
        client = self.client
        path = self.checkpoint.get_path()
        if self.checkpoint not in client.get_checkpoints():
            self.complete(message or 'Le délai de confirmation a expiré.')
            return

        def restored(_source, reply):
            try:
                result = client.checkpoint_rollback_finish(reply)
            except self.glib.Error:
                if self.checkpoint in client.get_checkpoints():
                    self.complete('Restauration immédiate indisponible. Le délai de NetworkManager reste actif.')
                else:
                    self.complete(message or 'Le délai de confirmation a expiré.')
                return
            if result.get(self.draft.path) != 0:
                self.complete('NetworkManager n’a pas pu restaurer l’interface. Vérifiez son état dans Détails.')
            else:
                self.complete(message)

        # This request may complete after the window is gone. The daemon's
        # deadline remains the fallback if the process or D-Bus disappears.
        client.checkpoint_rollback(path, None, restored)

    def complete(self, error=None):
        if not self.closed:
            self.closed = True
            self.finished(error)
            if not self.backend.cancel.is_cancelled():
                self.backend.refresh()
