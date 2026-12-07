"""Apply a single profile through libnm with a daemon-owned rollback."""

from hyprixe_i18n import _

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
            self.complete(_('The profile or interface changed. Reopen the editor.'))
            return
        if self.requested == self.draft.settings:
            self.complete()
            return
        try:
            self.saved = patch_connection(self.nm, self.profile, self.draft.settings, self.requested, autoconnect=True)
            self.saved.verify()
        except (ValueError, self.glib.Error):
            self.complete(_('These settings are incompatible with the existing profile.'))
            return
        active = [conn for conn in self.client.get_active_connections() if conn.get_uuid() == self.draft.uuid]
        ip_changed = (self.requested.ipv4, self.requested.ipv6) != (self.draft.settings.ipv4, self.draft.settings.ipv6)
        if not active or not ip_changed:
            self.save(self.complete)
        elif (len(active) != 1 or active[0].get_devices() != [self.device]
              or self.device.get_state() != self.nm.DeviceState.ACTIVATED):
            self.complete(_('Open the editor on the interface where this profile is connected.'))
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
                  received, _('NetworkManager was unable to apply these settings to the interface.'))

    def prepare(self, applied):
        previous, version = applied
        if not version or previous.get_uuid() != self.draft.uuid or not self.active_unchanged():
            self.complete(_('The active connection changed. Reopen the editor.'))
            return
        try:
            self.live = patch_connection(self.nm, previous, self.draft.settings, self.requested, autoconnect=False)
            self.live.verify()
        except (ValueError, self.glib.Error):
            self.complete(_('These settings are incompatible with the active configuration.'))
            return
        self.previous = previous
        self.original_version = version
        self.call(self.client.checkpoint_create, self.client.checkpoint_create_finish,
                  ([self.device], CONFIRM_SECONDS, self.nm.CheckpointCreateFlags.NONE),
                  self.checkpoint_ready, _('Could not protect the change with a checkpoint.'))

    def checkpoint_ready(self, checkpoint):
        self.checkpoint = checkpoint
        self.deadline = checkpoint.get_created() / 1000 + checkpoint.get_rollback_timeout()
        if not self.preview_valid():
            self.abort(_('The profile, interface or checkpoint has changed.'))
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
            self.abort(_('Could not protect the active configuration against a concurrent change.'))
            return
        self.reapply(self.live, version, lambda _result: self.applied(self.preview_applied))

    def preview_applied(self, applied):
        connection, self.preview_version = applied
        if not self.preview_valid() or not connection.compare(self.live, self.nm.SettingCompareFlags.IGNORE_SECRETS):
            self.abort(_('The active IP configuration does not match the preview.'))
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
                  _("NetworkManager couldn't extend the checkpoint."))

    def show_confirmation(self):
        if not self.preview_valid():
            self.abort(_('The active configuration has changed during the preview.'))
            return
        self.ready(self.deadline)

    def keep(self):
        if self.closed or self.rolling_back or self.confirming:
            return
        if not self.preview_valid():
            self.abort(_('Confirmation timed out or the connection changed.'))
            return
        self.confirming = True
        self.extend(lambda: self.applied(self.commit))

    def commit(self, applied):
        _connection, version = applied
        if version != self.preview_version or not self.preview_valid():
            self.abort(_('The connection changed before the profile could be saved.'))
            return
        self.save(lambda: self.call(self.client.checkpoint_destroy, self.client.checkpoint_destroy_finish,
                                   (self.checkpoint.get_path(),), lambda _result: self.complete(),
                                   _('The checkpoint expired before confirmation.')))

    def save(self, received):
        flags = self.nm.SettingsUpdate2Flags
        settings = self.saved.to_dbus(self.nm.ConnectionSerializationFlags.NO_SECRETS)
        options = self.glib.Variant('a{sv}', {'version-id': self.glib.Variant('t', self.draft.version)})
        self.call(self.profile.update2, self.profile.update2_finish,
                  (settings, flags.TO_DISK | flags.NO_REAPPLY, options),
                  lambda _result: received(), _('Could not save the profile. Reload it before trying again.'))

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
            self.complete(message or _('Confirmation timed out.'))
            return

        def restored(_source, reply):
            try:
                result = client.checkpoint_rollback_finish(reply)
            except self.glib.Error:
                if self.checkpoint in client.get_checkpoints():
                    self.complete(_('Immediate rollback is unavailable. The NetworkManager timer remains active.'))
                else:
                    self.complete(message or _('Confirmation timed out.'))
                return
            if result.get(self.draft.path) != 0:
                self.complete(_('NetworkManager could not restore the interface. Check its status in Details.'))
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
