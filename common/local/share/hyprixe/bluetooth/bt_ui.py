"""GTK 3 Bluetooth panel. System state is always taken from BlueZ snapshots."""

import os
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from bt_agent import valid_answer
from bt_backend import BlueZ
from bt_model import State, sections, service_name
from hyprixe_gtk import PanelPosition, button, icon, init_layer, label, scroll, vertical
from hyprixe_i18n import _
from hyprixe_panel import css, palette


IDENTITY = 'hyprixe-bluetooth'
PANEL_ID = 'bluetooth-panel'
WIDTH = 400
STATUS = {
    'loading': _('Connecting to BlueZ…'),
    'missing': _('BlueZ is not active on this system.'),
    'unavailable': _('Could not access the system Bluetooth service.'),
}
PROGRESS = {
    'power': _('Changing Bluetooth power…'), 'visibility': _('Changing visibility…'),
    'pairable': _('Changing pairing settings…'), 'trust': _('Updating device trust…'),
    'pair': _('Pairing…'), 'connect': _('Connecting…'), 'disconnect': _('Disconnecting…'),
    'forget': _('Removing device…'),
}
ERRORS = {
    'AccessDenied': _('Bluetooth permissions denied.'),
    'NotAuthorized': _('Bluetooth permissions denied.'),
    'PermissionDenied': _('Bluetooth permissions denied.'),
    'NotPermitted': _('Bluetooth permissions denied.'),
    'NotReady': _('Turn on the Bluetooth adapter and try again.'),
    'Blocked': _('Bluetooth is blocked by the system.'),
    'NotSupported': _('This Bluetooth operation is not supported.'),
    'InProgress': _('Another Bluetooth operation is in progress.'),
    'AuthenticationFailed': _('Bluetooth authentication failed. Try pairing again.'),
    'AuthenticationRejected': _('The pairing request was declined.'),
    'Rejected': _('The Bluetooth request was declined.'),
    'AuthenticationCanceled': _('The pairing request was canceled.'),
    'AuthenticationTimeout': _('The pairing request expired.'),
    'ConnectionAttemptFailed': _('Could not reach the device. Check that it is nearby and turned on.'),
    'NotAvailable': _('The device or service is unavailable.'),
    'device-gone': _('The device or adapter is no longer available.'),
    'service-changed': _('The Bluetooth service disconnected.'),
    'Canceled': _('Bluetooth operation canceled.'),
    'TimedOut': _('The Bluetooth operation timed out.'),
    'NoReply': _('The Bluetooth operation timed out.'),
}


def describe_error(code):
    return ERRORS.get(code, _('Bluetooth operation failed. ({error})').format(error=code))


def toggle_row(text, changed):
    box = Gtk.Box(spacing=10)
    box.pack_start(label(text, wrap=True), True, True, 0)
    toggle = Gtk.Switch(valign=Gtk.Align.CENTER)
    toggle.get_accessible().set_name(text)
    toggle.connect('state-set', changed)
    box.pack_end(toggle, False, False, 0)
    return box, toggle


def card():
    box = vertical(7)
    box.get_style_context().add_class('card')
    return box


def action_button(text, action, primary=False):
    widget = button(text, action, style='primary' if primary else None)
    child = widget.get_child()
    child.set_line_wrap(True)
    child.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return widget


class DeviceSection:
    def __init__(self, title, activate):
        self.box = vertical(2)
        self.box.pack_start(label(title, 'section', wrap=True), False, False, 0)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.connect('row-activated', lambda _list, row: activate(row.path))
        self.list.set_sort_func(lambda first, second: first.order - second.order)
        self.box.pack_start(self.list, False, False, 0)
        self.rows = {}

    def update(self, devices):
        paths = {device.path for device in devices}
        for path in self.rows.keys() - paths:
            self.rows.pop(path).destroy()
        for order, device in enumerate(devices):
            row = self.rows.get(device.path)
            if row is None:
                row = Gtk.ListBoxRow()
                row.path, row.order = device.path, order
                row.image, row.arrow = icon('bluetooth-symbolic', True), icon('go-next-symbolic')
                row.name, row.kind, row.battery = label(), label(style='muted'), label(style='accent')
                text = vertical(1)
                text.pack_start(row.name, False, False, 0)
                text.pack_start(row.kind, False, False, 0)
                content = Gtk.Box(spacing=8)
                content.pack_start(row.image, False, False, 0)
                content.pack_start(text, True, True, 0)
                content.pack_start(row.battery, False, False, 0)
                content.pack_end(row.arrow, False, False, 0)
                row.add(content)
                self.rows[device.path] = row
                self.list.add(row)
                row.show_all()
            row.order = order
            glyph, kind = device.appearance
            row.image.set_from_icon_name(glyph, Gtk.IconSize.MENU)
            row.name.set_text(device.name)
            row.name.set_tooltip_text(device.name)
            row.kind.set_text(kind)
            row.battery.set_text(f'{device.battery}%' if device.battery is not None else '')
            row.battery.set_visible(device.battery is not None)
            row.battery.get_accessible().set_name(
                _('Battery: {percent}%').format(percent=device.battery) if device.battery is not None else '')
        self.list.invalidate_sort()
        self.box.set_visible(bool(devices))


class Panel:
    def __init__(self, app, shell, *, backend_factory=BlueZ):
        self.app = app
        self.backend = backend_factory(Gio, GLib, self.update, self.show_prompt)
        self.state = State()
        self.adapter = self.device = ''
        self.adapter_key = ()
        self.syncing = self.closed = False
        self.prompt = None
        self.colours = {}
        self.detail_device = None

        self.window = Gtk.ApplicationWindow(application=app, title=_('Hyprixe Bluetooth'), resizable=False)
        self.window.set_default_size(WIDTH, -1)
        init_layer(self.window, shell, IDENTITY)
        self.position = PanelPosition(self.window, shell, WIDTH)
        self.window.connect('key-press-event', self.key)
        self.window.connect('destroy', self.destroy)
        self.provider = Gtk.CssProvider()
        self.screen = self.window.get_screen()
        Gtk.StyleContext.add_provider_for_screen(self.screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.paint()
        self.palette_timer = GLib.timeout_add_seconds(1, self.paint)

        body = vertical(10)
        body.set_name(PANEL_ID)
        self.window.add(body)
        header = Gtk.Box(spacing=9)
        self.back_button = button(_('Back'), self.back, glyph='go-previous-symbolic')
        header.pack_start(self.back_button, False, False, 0)
        header.pack_start(icon('bluetooth-symbolic', True), False, False, 0)
        self.title = label(_('Bluetooth'), 'title', wrap=True)
        header.pack_start(self.title, True, True, 0)
        header.pack_end(button(_('Close'), self.window.destroy, glyph='window-close-symbolic'), False, False, 0)
        body.pack_start(header, False, False, 0)

        self.status_row = Gtk.Box(spacing=8)
        self.spinner = Gtk.Spinner()
        self.status_row.pack_start(self.spinner, False, False, 0)
        self.status = label(style='muted', wrap=True)
        self.status_row.pack_start(self.status, True, True, 0)
        self.cancel = action_button(_('Cancel'), self.backend.cancel_operation)
        self.status_row.pack_end(self.cancel, False, False, 0)
        body.pack_start(self.status_row, False, False, 0)
        self.error = label(style='error', wrap=True)
        body.pack_start(self.error, False, False, 0)
        self.stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        body.pack_start(self.stack, False, False, 0)

        self.build_main()
        self.build_details()
        self.forget_page = vertical()
        self.forget_text = label(wrap=True)
        self.forget_page.pack_start(self.forget_text, False, False, 0)
        self.forget_page.pack_start(action_button(_('Remove device'), self.remove, True), False, False, 0)
        self.forget_page.pack_start(action_button(_('Cancel'), self.back), False, False, 0)
        self.stack.add_named(self.forget_page, 'forget')
        self.build_prompt()
        self.window.show_all()
        self.go('main', _('Bluetooth'))
        self.notice()
        self.update(self.state)
        self.backend.start()

    def build_main(self):
        main = vertical(9)
        self.stack.add_named(main, 'main')
        self.unavailable = label(style='muted', wrap=True)
        main.pack_start(self.unavailable, False, False, 0)
        self.adapter_card = card()
        main.pack_start(self.adapter_card, False, False, 0)
        self.adapter_combo = Gtk.ComboBoxText()
        self.adapter_combo.get_accessible().set_name(_('Bluetooth adapter'))
        for cell in self.adapter_combo.get_cells():
            cell.set_property('ellipsize', Pango.EllipsizeMode.END)
        self.adapter_combo.connect('changed', self.select_adapter)
        self.adapter_card.pack_start(self.adapter_combo, False, False, 0)
        self.toggles = {}
        for key, text in (
            ('power', _('Bluetooth')),
            ('visibility', _('Visible to nearby devices')),
            ('pairable', _('Allow incoming pairing')),
        ):
            row, toggle = toggle_row(text, lambda _switch, enabled, setting=key:
                                     self.toggle(setting, self.adapter, enabled))
            self.toggles[key] = toggle
            self.adapter_card.pack_start(row, False, False, 0)
        self.scan_button = action_button(_('Search for devices'), self.scan, True)
        self.adapter_card.pack_start(self.scan_button, False, False, 0)

        device_list = vertical(10)
        self.sections = [DeviceSection(title, self.open_device) for title in
                         (_('Connected devices'), _('Saved devices'), _('Available devices'))]
        for section in self.sections:
            device_list.pack_start(section.box, False, False, 0)
        self.empty = label(_('No devices found.'), 'muted', wrap=True)
        device_list.pack_start(self.empty, False, False, 0)
        self.devices_view = scroll(device_list, minimum=36, maximum=293)
        main.pack_start(self.devices_view, False, False, 0)

    def build_details(self):
        details = vertical()
        self.stack.add_named(details, 'details')
        self.info = vertical(6)
        details.pack_start(scroll(self.info, minimum=110, maximum=295), False, False, 0)
        self.action = action_button('', self.device_action, True)
        details.pack_start(self.action, False, False, 0)
        trust_row, self.trust = toggle_row(_('Trust this device'),
                                           lambda _switch, enabled: self.toggle('trust', self.device, enabled))
        details.pack_start(trust_row, False, False, 0)
        self.forget_button = action_button(_('Remove device'), self.ask_remove)
        details.pack_start(self.forget_button, False, False, 0)

    def build_prompt(self):
        view = card()
        self.stack.add_named(view, 'prompt')
        self.prompt_text = label(wrap=True)
        view.pack_start(self.prompt_text, False, False, 0)
        self.code = label(style='title', wrap=True)
        self.code.set_xalign(.5)
        self.code.set_selectable(True)
        view.pack_start(self.code, False, False, 0)
        self.prompt_entry = Gtk.Entry(visibility=False)
        self.prompt_entry.connect('activate', lambda *_: self.answer())
        self.prompt_entry.connect('changed', self.prompt_entry_changed)
        view.pack_start(self.prompt_entry, False, False, 0)
        self.accept = action_button(_('Confirm'), self.answer, True)
        view.pack_start(self.accept, False, False, 0)
        self.reject = action_button(_('Cancel'), self.cancel_prompt)
        view.pack_start(self.reject, False, False, 0)

    def paint(self):
        colors = palette(os.environ, Path.home())
        if colors != self.colours:
            self.provider.load_from_data(css(colors, IDENTITY, PANEL_ID))
            self.colours = colors
        return True

    def go(self, page, title):
        self.stack.set_visible_child_name(page)
        self.title.set_text(title)
        self.back_button.set_visible(page in ('details', 'forget'))

    def notice(self, error=None):
        self.error.set_text(describe_error(error) if error else '')
        self.error.set_visible(bool(error))

    def update(self, state):
        if self.closed:
            return
        self.state = state
        adapter = next((item for item in state.adapters if item.path == self.adapter), None)
        if adapter is None:
            adapter = next((item for item in state.adapters if item.powered), next(iter(state.adapters), None))
        self.adapter = adapter.path if adapter else ''
        key = tuple((item.path, item.name, item.address) for item in state.adapters)
        operation = self.backend.operation
        busy = operation is not None
        self.syncing = True
        if self.adapter_key != key:
            self.adapter_combo.remove_all()
            for path, name, address in key:
                self.adapter_combo.append(path, f'{name} · {address}' if address and address != name else name)
            self.adapter_key = key
        self.adapter_combo.set_active_id(self.adapter or None)
        self.adapter_combo.set_sensitive(not busy)
        self.adapter_card.set_visible(adapter is not None)
        self.unavailable.set_visible(adapter is None)
        self.unavailable.set_text(STATUS.get(state.status, _('No Bluetooth adapter found.')))
        scanning = self.backend.requested_scan == self.adapter and bool(self.adapter)
        for key, current in (('power', adapter and adapter.powered), ('visibility', adapter and adapter.discoverable),
                             ('pairable', adapter and adapter.pairable)):
            self.toggles[key].set_active(bool(current))
            self.toggles[key].set_sensitive(bool(adapter and not busy and (key == 'power' or adapter.powered)))
        self.scan_button.set_label(_('Stop searching') if scanning else _('Search for devices'))
        self.scan_button.set_sensitive(bool(adapter and adapter.powered and not busy))
        groups = sections(state.devices, self.adapter)
        for section, devices in zip(self.sections, groups):
            section.update(devices)
        self.empty.set_text(_('Bluetooth is turned off.') if adapter and not adapter.powered and not any(groups)
                            else _('No devices found.'))
        self.empty.set_visible(not any(groups))
        self.devices_view.set_visible(adapter is not None)

        description = (PROGRESS[operation.kind] if operation else _('Searching for devices…') if scanning
                       else _('Another application is searching for devices…') if adapter and adapter.discovering
                       else '')
        self.status.set_text(description)
        self.status_row.set_visible(bool(description))
        self.cancel.set_visible(bool(operation and operation.kind in ('pair', 'connect') and not self.prompt))
        if description:
            self.spinner.start()
        else:
            self.spinner.stop()
        device = self.selected_device()
        if device:
            self.render_details(device, bool(adapter and adapter.powered), busy)
        elif self.stack.get_visible_child_name() in ('details', 'forget'):
            self.back()
        self.syncing = False

    def select_adapter(self, widget):
        path = widget.get_active_id()
        if not self.syncing and path and path != self.adapter:
            self.backend.stop_scan()
            self.adapter = path
            self.device = ''
            self.notice()
            self.update(self.state)

    def scan(self):
        self.notice()
        if self.backend.requested_scan:
            self.backend.stop_scan()
        else:
            self.backend.scan(self.adapter, self.notice)
        self.update(self.state)

    def toggle(self, kind, path, enabled):
        if not self.syncing:
            self.change(kind, path, enabled)
        return not self.syncing

    def change(self, kind, path, value=None):
        self.notice()
        self.backend.change(kind, path, value, self.notice)
        self.update(self.state)

    def selected_device(self):
        return next((device for device in self.state.devices if device.path == self.device), None)

    def open_device(self, path):
        self.device = path
        if self.selected_device() is None:
            return
        self.notice()
        self.go('details', _('Device details'))
        self.update(self.state)

    def render_details(self, device, powered, busy):
        toggle = self.syncing
        self.syncing = True
        self.trust.set_active(device.trusted)
        self.syncing = toggle
        self.trust.set_sensitive(not busy)
        self.forget_button.set_sensitive(not busy)
        self.forget_button.set_visible(device.saved or device.connected)
        self.action.set_sensitive(powered and not busy)
        self.action.set_label(_('Disconnect') if device.connected else _('Connect') if device.paired else _('Pair'))
        if self.detail_device == device:
            return
        self.detail_device = device
        for child in self.info.get_children():
            child.destroy()
        summary = card()
        name = label(device.name, 'title', wrap=True)
        name.set_selectable(True)
        summary.pack_start(name, False, False, 0)
        summary.pack_start(label(device.appearance[1], 'muted', wrap=True), False, False, 0)
        summary.pack_start(label(_('Connected') if device.connected else _('Disconnected'), 'accent', wrap=True),
                           False, False, 0)
        self.info.pack_start(summary, False, False, 0)
        stats = card()
        for name, value in (
            (_('MAC address'), device.address or _('Unavailable')),
            (_('Pairing'), _('Paired') if device.paired else _('Not paired')),
            (_('Trust'), _('Trusted') if device.trusted else _('Not trusted')),
            (_('Battery'), f'{device.battery}%' if device.battery is not None else _('Unavailable')),
            (_('Signal strength'), f'{device.rssi} dBm' if device.rssi is not None else _('Unavailable')),
        ):
            stats.pack_start(label(_('{label}: {value}').format(label=name, value=value), wrap=True), False, False, 0)
        self.info.pack_start(stats, False, False, 0)
        if device.audio:
            audio = card()
            audio.pack_start(label(_('Bluetooth audio profiles'), 'section', wrap=True), False, False, 0)
            for name in device.audio:
                audio.pack_start(label(name, wrap=True), False, False, 0)
            self.info.pack_start(audio, False, False, 0)
        services = card()
        services.pack_start(label(_('Services'), 'section', wrap=True), False, False, 0)
        for name in sorted({service_name(uuid) for uuid in device.uuids}) or [_('No services reported.')]:
            services.pack_start(label(name, wrap=True), False, False, 0)
        self.info.pack_start(services, False, False, 0)
        self.info.show_all()

    def device_action(self):
        device = self.selected_device()
        if device:
            self.change('disconnect' if device.connected else 'connect' if device.paired else 'pair', device.path)

    def ask_remove(self):
        device = self.selected_device()
        if device:
            self.forget_text.set_text(
                _('Remove {device}? You will need to pair it again before reconnecting.').format(device=device.name))
            self.go('forget', _('Remove device'))

    def remove(self):
        path = self.device
        self.back()
        self.change('forget', path)

    def back(self):
        if self.stack.get_visible_child_name() == 'forget' and self.selected_device():
            self.go('details', _('Device details'))
        else:
            self.device = ''
            self.go('main', _('Bluetooth'))

    def show_prompt(self, request):
        if self.closed:
            return
        previous, self.prompt = self.prompt, request
        if request is None:
            self.prompt_entry.set_text('')
            if self.selected_device():
                self.go('details', _('Device details'))
            else:
                self.go('main', _('Bluetooth'))
            self.update(self.state)
            return
        device = next((device for device in self.state.devices if device.path == request.path), None)
        name = device.name if device else _('Unknown device')
        messages = {
            'pin': _('Enter the PIN for {device}.'),
            'passkey': _('Enter the numeric passkey for {device}.'),
            'display': _('Type this code on {device}, then press Enter on that device.'),
            'confirm': _('Check that this code matches the one on {device}.'),
            'authorize': _('Allow {device} to pair?'),
            'service': _('Allow {device} to use {service}?'),
        }
        self.prompt_text.set_text(messages[request.kind].format(device=name, service=service_name(request.service)))
        code = request.code
        if request.entered is not None:
            code += '\n' + _('{entered} of 6 digits entered').format(entered=request.entered)
        self.code.set_text(code)
        self.code.set_visible(bool(code))
        self.prompt_entry.set_visible(request.kind in ('pin', 'passkey'))
        self.prompt_entry.set_input_purpose(Gtk.InputPurpose.DIGITS if request.kind == 'passkey'
                                            else Gtk.InputPurpose.PASSWORD)
        self.prompt_entry.set_max_length(6 if request.kind == 'passkey' else 16)
        self.prompt_entry.set_placeholder_text(_('PIN') if request.kind == 'pin' else _('Passkey'))
        self.accept.set_label(_('Allow') if request.kind in ('service', 'authorize') else _('Confirm'))
        self.accept.set_visible(request.kind != 'display')
        self.go('prompt', _('Pairing request'))
        if previous is None or previous.kind != request.kind:
            self.prompt_entry.set_text('')
            (self.prompt_entry if self.prompt_entry.get_visible() else self.reject).grab_focus()
        self.prompt_entry_changed()
        self.update(self.state)

    def prompt_entry_changed(self, *_args):
        self.accept.set_sensitive(bool(self.prompt and valid_answer(self.prompt.kind, self.prompt_entry.get_text())))

    def answer(self):
        self.backend.agent.answer(True, self.prompt_entry.get_text())

    def cancel_prompt(self):
        if not self.backend.agent.answer(False):
            self.backend.cancel_operation()

    def key(self, _window, event):
        if event.keyval != Gdk.KEY_Escape:
            return False
        page = self.stack.get_visible_child_name()
        if page == 'prompt':
            self.cancel_prompt()
        elif page != 'main':
            self.back()
        else:
            self.window.destroy()
        return True

    def present(self):
        self.position.present()

    def destroy(self, *_args):
        self.closed = True
        self.position.close()
        self.prompt_entry.set_text('')
        GLib.source_remove(self.palette_timer)
        Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)
        self.app.hold()
        self.backend.close(self.app.release)
