"""GTK 3 network panel. The view consumes snapshots and delegates changes."""

from hyprixe_i18n import _, ngettext

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from ip_editor import IPEditor
from ip_transaction import CONFIRM_SECONDS, boot_time
from model import (IDENTITY, State, OPEN, OWE, WPA2, WPA3, TRANSITION, PERSONAL,
                   SUPPORTED, SECURITY_LABELS, palette, placement, ssid_bytes, ssid_label,
                   valid_password)


WIDTH = 400
VERTICAL = Gtk.Orientation.VERTICAL
SERVICE_MESSAGES = {
    'loading': _('Connecting to NetworkManager…'),
    'missing': _('NetworkManager is not active on this system.'),
    'unavailable': _('Could not access the NetworkManager service.'),
    'dependencies': _('The libnm library is unavailable.'),
}
STATES = {
    'activated': _('Connected'), 'disconnected': _('Disconnected'), 'unavailable': _('Unavailable'),
    'unmanaged': _('Not managed by NetworkManager'), 'failed': _('Connection failed'),
    'deactivating': _('Disconnecting…'), 'unknown': _('Unknown state'),
}


def css(colours):
    return '''
    window.hyprixe-network {{ background: transparent; }}
    #network-panel {{
      color: {foreground};
      background: alpha({background}, 0.94);
      border: 1px solid alpha({border}, 0.85);
      border-radius: 17px;
      padding: 14px;
      font-size: 13px;
    }}
    #network-panel label {{ color: {foreground}; }}
    #network-panel image {{ color: {foreground}; -gtk-icon-style: symbolic; }}
    #network-panel .muted {{ color: {foreground_muted}; font-size: 0.91em; }}
    #network-panel .accent {{ color: {accent}; }}
    #network-panel .signal-stem {{ background: alpha({accent}, 0.25); border-radius: 1px; }}
    #network-panel .signal-stem.on {{ background: {accent}; }}
    #network-panel .error {{ color: {error}; }}
    #network-panel .title {{ font-size: 1.28em; font-weight: bold; }}
    #network-panel .section {{ font-size: 0.94em; font-weight: bold; }}
    #network-panel .card {{ background: alpha({surface}, 0.62); padding: 9px; border-radius: 11px; }}
    #network-panel list, #network-panel viewport, #network-panel scrolledwindow {{ background: transparent; }}
    #network-panel row {{ padding: 7px 8px; border-radius: 9px; }}
    #network-panel row:hover, #network-panel row:focus {{ background: {surface_alt}; }}
    #network-panel button, #network-panel entry, #network-panel combobox button {{
      color: {foreground}; background: {surface}; border: 1px solid alpha({border}, 0.60);
      border-radius: 8px; padding: 4px 8px; min-height: 23px; box-shadow: none; text-shadow: none;
    }}
    #network-panel button:hover, #network-panel button:focus, #network-panel entry:focus {{
      background: {surface_alt}; border-color: {accent};
    }}
    #network-panel button.primary {{ background: {selection}; }}
    #network-panel button:disabled {{ opacity: 0.48; }}
    #network-panel checkbutton check {{ color: {foreground}; background: {surface}; border-color: {border}; }}
    #network-panel switch {{ background: {surface_alt}; border: 1px solid {border}; border-radius: 99px; }}
    #network-panel switch:checked {{ background: {selection}; border-color: {accent}; }}
    #network-panel switch slider {{ background: {foreground}; min-width: 16px; min-height: 16px; }}
    #network-panel switch:focus {{ outline-color: {accent}; }}
    #network-panel progressbar trough, #network-panel progressbar progress {{
      min-height: 5px; border: 0; border-radius: 4px; box-shadow: none;
    }}
    #network-panel progressbar trough {{ background: {surface_alt}; }}
    #network-panel progressbar progress {{ background: {accent}; }}
    '''.format(**colours).encode()


def label(text='', style=None, wrap=False):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.get_style_context().add_class(style)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(40)
    else:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
    return widget


def icon(name, accent=False):
    image = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.MENU)
    if accent:
        image.get_style_context().add_class('accent')
    return image


def button(text, action, *, glyph=None, style=None):
    widget = Gtk.Button(label=text) if glyph is None else Gtk.Button(image=icon(glyph))
    if glyph:
        widget.set_tooltip_text(text)
        widget.get_accessible().set_name(text)
    if style:
        widget.get_style_context().add_class(style)
    widget.connect('clicked', lambda *_: action())
    return widget


def vertical(spacing=8):
    return Gtk.Box(orientation=VERTICAL, spacing=spacing)


def scroll(child, minimum=44, maximum=218):
    view = Gtk.ScrolledWindow()
    view.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    view.set_propagate_natural_height(True)
    view.set_min_content_height(minimum)
    view.set_max_content_height(maximum)
    view.add(child)
    return view


class Signal(Gtk.Box):
    def __init__(self):
        super().__init__(spacing=2, valign=Gtk.Align.CENTER)
        self.stems = []
        for height in (4, 7, 10, 13):
            stem = Gtk.Box(valign=Gtk.Align.END)
            stem.set_size_request(3, height)
            stem.get_style_context().add_class('signal-stem')
            self.pack_start(stem, False, False, 0)
            self.stems.append(stem.get_style_context())

    def update(self, strength):
        level = min(4, max(0, (strength + 24) // 25))
        for index, stem in enumerate(self.stems):
            if index < level:
                stem.add_class('on')
            else:
                stem.remove_class('on')


def ap_details(ap):
    return f'{SECURITY_LABELS[ap.security]}  ·  {ap.frequency} MHz  ·  {ap.signal} %'


class Rows:
    """Keep row widgets and keyboard focus while signal readings change."""

    def __init__(self, activated):
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.connect('row-activated', lambda _list, row: activated(row.key))
        self.list.set_sort_func(lambda first, second: first.order - second.order)
        self.rows = {}

    def update(self, items):
        keys = set()
        for order, (key, title, caption, strength, tail) in enumerate(items):
            keys.add(key)
            row = self.rows.get(key)
            if row is None:
                row = Gtk.ListBoxRow()
                row.key = key
                row.order = order
                row.glyph = icon('network-wireless-symbolic', accent=True) if strength is None else Signal()
                row.title, row.caption = label(), label(style='muted')
                row.tail = icon(tail)
                text = vertical(2)
                text.pack_start(row.title, False, False, 0)
                text.pack_start(row.caption, False, False, 0)
                box = Gtk.Box(spacing=9)
                box.pack_start(row.glyph, False, False, 0)
                box.pack_start(text, True, True, 0)
                box.pack_end(row.tail, False, False, 0)
                row.add(box)
                self.rows[key] = row
                self.list.add(row)
                row.show_all()
            row.order = order
            row.title.set_text(title)
            row.caption.set_text(caption)
            if strength is not None:
                row.glyph.update(strength)
            row.tail.set_from_icon_name(tail, Gtk.IconSize.MENU)
        for key in self.rows.keys() - keys:
            self.rows.pop(key).destroy()
        self.list.invalidate_sort()


@dataclass(frozen=True)
class Join:
    path: str
    ssid: bytes = b''
    security: str = OPEN
    ap_path: str = ''
    hidden: bool = False
    profile: str = ''


class Panel:
    def __init__(self, app, layer_shell, backend):
        self.app, self.layer_shell, self.backend = app, layer_shell, backend
        self.state = State()
        self.busy = False
        self.retry = None
        self.join = None
        self.saved_profile = None
        self.ip_page = False
        self.ip_editor = None
        self.ip_transaction = None
        self.ip_timer = 0
        self.details_interfaces = None
        self.detail_edit_buttons = {}
        self.scan_device = ''
        self.wifi_sync = False
        self.position_request = None
        self.closed = False
        self.colours = {}
        self.window = Gtk.ApplicationWindow(application=app, title=_('Hyprixe Network'), resizable=False)
        self.window.set_default_size(WIDTH, -1)
        self.window.get_style_context().add_class(IDENTITY)
        self.window.connect('key-press-event', self.on_key)
        self.window.connect('delete-event', self.on_delete)
        self.window.connect('destroy', self.destroyed)
        if layer_shell:
            self.window.set_decorated(False)
            layer_shell.init_for_window(self.window)
            layer_shell.set_namespace(self.window, IDENTITY)
            layer_shell.set_layer(self.window, layer_shell.Layer.TOP)
            for edge in (layer_shell.Edge.TOP, layer_shell.Edge.RIGHT):
                layer_shell.set_anchor(self.window, edge, True)
            layer_shell.set_margin(self.window, layer_shell.Edge.TOP, 8)
            layer_shell.set_margin(self.window, layer_shell.Edge.RIGHT, 10)
            mode = (layer_shell.KeyboardMode.ON_DEMAND if layer_shell.get_protocol_version() >= 4
                    else layer_shell.KeyboardMode.EXCLUSIVE)
            layer_shell.set_keyboard_mode(self.window, mode)

        self.provider = Gtk.CssProvider()
        self.screen = self.window.get_screen()
        Gtk.StyleContext.add_provider_for_screen(self.screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.paint()
        self.palette_timer = GLib.timeout_add_seconds(1, self.paint)

        body = vertical(9)
        body.set_name('network-panel')
        body.set_size_request(WIDTH, -1)
        self.body = body
        self.header = Gtk.Box(spacing=8)
        self.back_button = button(_('Back'), self.back, glyph='go-previous-symbolic')
        self.header.pack_start(self.back_button, False, False, 0)
        self.brand = icon('network-wireless-symbolic', accent=True)
        self.header.pack_start(self.brand, False, False, 0)
        self.title = label(_('Network'), 'title')
        self.header.pack_start(self.title, True, True, 0)
        self.spinner = Gtk.Spinner()
        self.close_button = button(_('Close (Esc)'), self.close, glyph='window-close-symbolic')
        self.header.pack_end(self.close_button, False, False, 0)
        self.header.pack_end(self.spinner, False, False, 0)
        body.pack_start(self.header, False, False, 0)
        self.stack = Gtk.Stack()
        self.stack.set_homogeneous(False)
        body.pack_start(self.stack, False, False, 0)
        self.stack.add_named(self.main_page(), 'main')
        self.stack.add_named(self.saved_page(), 'saved')
        self.form_body = vertical()
        self.stack.add_named(self.form_body, 'form')
        self.details_body = vertical()
        self.stack.add_named(self.details_body, 'details')
        self.alert = label(style='error', wrap=True)
        body.pack_start(self.alert, False, False, 0)
        self.retry_button = button(_('Try again'), self.retry_action)
        body.pack_start(self.retry_button, False, False, 0)
        self.window.add(body)
        body.show_all()
        self.go('main', _('Network'))
        self.notice()
        self.update(self.state)
        if backend:
            backend.changed = self.update
            backend.start()
        else:
            self.update(State(service='dependencies'))

    def main_page(self):
        page = vertical()
        radio = Gtk.Box(spacing=9)
        radio.get_style_context().add_class('card')
        radio.pack_start(label('Wi-Fi', 'section'), True, True, 0)
        self.refresh_button = button(_('Refresh networks'), self.scan, glyph='view-refresh-symbolic')
        radio.pack_start(self.refresh_button, False, False, 0)
        self.toggle = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.toggle.get_accessible().set_name('Wi-Fi')
        self.toggle.connect('state-set', self.toggle_wifi)
        radio.pack_start(self.toggle, False, False, 0)
        page.pack_start(radio, False, False, 0)
        self.adapter = Gtk.ComboBoxText()
        self.adapter.get_accessible().set_name(_('Wi-Fi interface'))
        self.adapter.connect('changed', self.select_device)
        self.adapter_choices = ()
        page.pack_start(self.adapter, False, False, 0)
        active = Gtk.Box(spacing=8)
        active.get_style_context().add_class('card')
        self.active_icon = icon('network-wireless-offline-symbolic', accent=True)
        active.pack_start(self.active_icon, False, False, 0)
        status = vertical(2)
        self.active_name = label()
        self.active_status = label(style='muted', wrap=True)
        status.pack_start(self.active_name, False, False, 0)
        status.pack_start(self.active_status, False, False, 0)
        active.pack_start(status, True, True, 0)
        self.disconnect_button = button(_('Disconnect'), self.disconnect, glyph='network-offline-symbolic')
        active.pack_end(self.disconnect_button, False, False, 0)
        page.pack_start(active, False, False, 0)
        self.network_header = label(_('Available networks'), 'section')
        page.pack_start(self.network_header, False, False, 0)
        self.networks = Rows(self.choose_network)
        self.network_scroll = scroll(self.networks.list)
        page.pack_start(self.network_scroll, False, False, 0)
        self.empty = label(_('No networks available.'), 'muted', wrap=True)
        page.pack_start(self.empty, False, False, 0)
        shortcuts = Gtk.Box(spacing=6)
        self.hidden_button = button(_('Hidden network'), self.hidden)
        self.saved_button = button(_('Saved'), lambda: self.go('saved', _('Saved networks')))
        self.info_button = button(_('Details'), self.show_details)
        for item in (self.hidden_button, self.saved_button, self.info_button):
            shortcuts.pack_start(item, True, True, 0)
        page.pack_start(shortcuts, False, False, 0)
        self.system_retry = button(_('Check the service'), self.check_service)
        page.pack_start(self.system_retry, False, False, 0)
        return page

    def saved_page(self):
        page = vertical()
        self.saved = Rows(self.choose_profile)
        page.pack_start(scroll(self.saved.list, maximum=275), False, False, 0)
        self.saved_empty = label(_('No saved Wi-Fi profiles.'), 'muted')
        page.pack_start(self.saved_empty, False, False, 0)
        return page

    def paint(self):
        selected = palette(os.environ, Path.home())
        if selected != self.colours:
            self.provider.load_from_data(css(selected))
            self.colours = selected
        return True

    def go(self, page, title):
        self.stack.set_visible_child_name(page)
        self.title.set_text(title)
        self.back_button.set_visible(page != 'main')
        self.brand.set_visible(page == 'main')

    def back(self):
        if self.busy:
            return
        if self.ip_page:
            self.ip_page = False
            self.ip_editor = None
            self.clear_form()
            self.show_details()
            return
        self.notice()
        self.clear_form()
        if self.saved_profile is not None:
            self.go('saved', _('Saved networks'))
            self.saved_profile = None
        else:
            self.go('main', _('Network'))

    def clear_form(self):
        if self.join is not None:
            self.password.set_text('')
            self.password.set_visibility(False)
        self.join = None
        for widget in self.form_body.get_children():
            widget.destroy()

    def notice(self, text=None, retry=None):
        self.retry = retry
        self.alert.set_text(text or '')
        self.alert.set_visible(bool(text))
        self.retry_button.set_visible(retry is not None)

    def retry_action(self):
        retry = self.retry
        self.notice()
        if retry:
            retry()

    def can_wifi(self):
        device = self.state.device
        return bool(device and device.managed and self.state.wifi and self.state.hardware)

    def update(self, state):
        self.state = state
        device = state.device
        connected = bool(device and device.state == 'activated')
        ap = device.access_point if connected else None
        running = state.service == 'running'
        ethernet = next((item for item in state.interfaces if not item.wifi and item.state == 'activated'), None)
        adapters = tuple((item.path, item.name) for item in state.interfaces if item.wifi)
        self.wifi_sync = True
        try:
            if adapters != self.adapter_choices:
                self.adapter.remove_all()
                for path, name in adapters:
                    self.adapter.append(path, name)
                self.adapter_choices = adapters
            self.adapter.set_active_id(state.selected)
            self.toggle.set_active(state.wifi)
            self.toggle.set_state(state.wifi)
        finally:
            self.wifi_sync = False
        can_wifi = self.can_wifi()
        self.adapter.set_visible(len(adapters) > 1)
        self.adapter.set_sensitive(not self.busy)
        self.toggle.set_sensitive(running and bool(adapters) and state.hardware and not self.busy)
        self.refresh_button.set_sensitive(can_wifi and not self.busy and not state.scanning)
        self.hidden_button.set_sensitive(can_wifi and not self.busy)
        self.saved_button.set_sensitive(running and not self.busy)
        self.info_button.set_sensitive(bool(state.interfaces) and not self.busy)
        self.system_retry.set_visible(state.service == 'unavailable')
        self.disconnect_button.set_visible(connected)
        self.disconnect_button.set_sensitive(not self.busy)
        self.back_button.set_sensitive(not self.busy)
        spinning = (self.busy and not self.ip_timer) or state.scanning
        self.spinner.set_visible(spinning)
        if spinning:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.active_name.set_text(ssid_label(ap.ssid) if ap else
                                  ('Wi-Fi' if connected or not ethernet else ethernet.name))
        self.active_icon.set_from_icon_name('network-wireless-symbolic' if ap else
            ('network-wired-symbolic' if ethernet and not connected else 'network-wireless-offline-symbolic'),
            Gtk.IconSize.MENU)
        if connected:
            status = _('Connected') + '  ·  ' + ap_details(ap) if ap else _('Connected')
        elif ethernet:
            status = _('Ethernet connected')
        else:
            status = SERVICE_MESSAGES.get(state.service, self.wifi_status(device))
        self.active_status.set_text(status)
        if not can_wifi and ethernet:
            self.empty.set_text(self.wifi_status(device))
        else:
            self.empty.set_text(_('Scanning…') if state.scanning else _('No networks available.'))
        available = [item for item in state.networks if not item.strongest.active]
        self.networks.update((item.key, ssid_label(item.strongest.ssid), ap_details(item.strongest),
                              item.strongest.signal, 'emblem-default-symbolic' if item.target.profile
                              else ('changes-prevent-symbolic' if item.strongest.security != OPEN else None))
                             for item in available)
        self.network_header.set_visible(can_wifi)
        self.network_scroll.set_visible(can_wifi and bool(available))
        self.networks.list.set_sensitive(not self.busy)
        self.empty.set_visible((can_wifi and not available) or bool(ethernet and not can_wifi))
        self.saved.update((profile.uuid, profile.name or ssid_label(profile.ssid),
                           _('Connected') if profile.active else SECURITY_LABELS[profile.security],
                           None, 'go-next-symbolic') for profile in state.profiles)
        self.saved_empty.set_visible(not state.profiles)
        if self.stack.get_visible_child_name() == 'details':
            self.render_details()
        if can_wifi and self.scan_device != state.selected:
            self.scan_device = state.selected
            GLib.idle_add(self.initial_scan, state.selected)
        elif not can_wifi:
            self.scan_device = ''

    def wifi_status(self, device):
        if device is None:
            return _('No Wi-Fi interface detected.')
        if not device.managed:
            return _('This Wi-Fi interface is not managed by NetworkManager.')
        if not self.state.hardware:
            return _('Wi-Fi blocked by the hardware or system.')
        if not self.state.wifi:
            return _('Wi-Fi is off.')
        return STATES.get(device.state, _('Connecting…'))

    def select_device(self, combo):
        if not self.wifi_sync and combo.get_active_id():
            self.notice()
            self.backend.select(combo.get_active_id())

    def check_service(self):
        self.backend.initialize()

    def initial_scan(self, path):
        if not self.closed and self.can_wifi() and self.state.selected == path and not self.state.scanning:
            self.backend.scan(path, lambda _error: None)
        return False

    def scan(self):
        self.notice()
        self.backend.scan(self.state.selected, lambda error: self.notice(error, self.scan if error else None))

    def toggle_wifi(self, _widget, enabled):
        if not self.wifi_sync and not self.busy and self.backend and self.state.service == 'running':
            self.begin()
            self.backend.set_wifi(enabled, lambda error: self.end(error))
        return not self.wifi_sync

    def disconnect(self):
        self.begin()
        self.backend.disconnect(self.state.selected, lambda error: self.end(error, self.disconnect if error else None))

    def choose_network(self, key):
        item = next((item for item in self.state.networks if item.key == key), None)
        if item is None or self.busy:
            return
        ap = item.target
        request = Join(self.state.selected, ap.ssid, ap.security, ap.path, profile=ap.profile)
        if ap.profile:
            self.connect(request)
        elif ap.security in SUPPORTED:
            self.show_join(request)
        else:
            self.notice(_('This security type requires a profile configured in NetworkManager.'))

    def hidden(self):
        self.show_join(Join(self.state.selected, hidden=True))

    def show_join(self, request, *, temporary=False):
        self.clear_form()
        self.notice()
        self.saved_profile = None
        self.join = request
        self.temporary = temporary
        form = self.form_body
        if request.ssid:
            form.pack_start(label(ssid_label(request.ssid), 'section'), False, False, 0)
        else:
            form.pack_start(label(_('Network name'), 'section'), False, False, 0)
        self.ssid = Gtk.Entry(text=ssid_label(request.ssid) if request.ssid else '', max_length=32)
        self.ssid.get_accessible().set_name(_('Network name'))
        self.ssid.connect('activate', lambda *_: self.submit())
        if not request.ssid:
            form.pack_start(self.ssid, False, False, 0)
        options = ((OPEN, WPA2, WPA3, OWE) if not request.ssid else
                   (WPA3, WPA2) if request.security == TRANSITION else (request.security,))
        self.security = Gtk.ComboBoxText()
        self.security.get_accessible().set_name(_('Security type'))
        for key in options:
            self.security.append(key, SECURITY_LABELS[key])
        self.security.set_active(0)
        if len(options) > 1:
            form.pack_start(self.security, False, False, 0)
        self.password_row = Gtk.Box(spacing=6)
        self.password = Gtk.Entry(visibility=False, input_purpose=Gtk.InputPurpose.PASSWORD,
                                  placeholder_text=_('Password'), max_length=64)
        self.password.get_accessible().set_name(_('Wi-Fi password'))
        self.password.connect('activate', lambda *_: self.submit())
        self.password_row.pack_start(self.password, True, True, 0)
        self.reveal = button(_('Show password'), self.reveal_password, glyph='view-reveal-symbolic')
        self.password_row.pack_start(self.reveal, False, False, 0)
        form.pack_start(self.password_row, False, False, 0)
        self.security.connect('changed', lambda *_: self.password_visibility())
        self.remember = Gtk.CheckButton(label=_('Save for future connections'), active=not temporary)
        if not temporary:
            form.pack_start(self.remember, False, False, 0)
        else:
            form.pack_start(label(_('Temporary connection. The saved profile is preserved.'), 'muted', wrap=True),
                            False, False, 0)
        self.submit_button = button(_('Connect'), self.submit, style='primary')
        form.pack_start(self.submit_button, False, False, 0)
        form.show_all()
        self.password_visibility()
        self.go('form', _('Hidden network') if not request.ssid else _('Wi-Fi connection'))
        if not request.ssid:
            self.ssid.grab_focus()
        elif self.security.get_active_id() in PERSONAL:
            self.password.grab_focus()
        else:
            self.submit_button.grab_focus()

    def password_visibility(self):
        personal = self.security.get_active_id() in PERSONAL
        self.password_row.set_visible(personal)
        if not personal:
            self.password.set_text('')
        self.password.set_visibility(False)
        self.reveal.set_image(icon('view-reveal-symbolic'))
        self.reveal.set_tooltip_text(_('Show password'))
        self.reveal.get_accessible().set_name(_('Show password'))

    def reveal_password(self):
        reveal = not self.password.get_visibility()
        self.password.set_visibility(reveal)
        self.reveal.set_image(icon('view-conceal-symbolic' if reveal else 'view-reveal-symbolic'))
        title = _('Hide password') if reveal else _('Show password')
        self.reveal.set_tooltip_text(title)
        self.reveal.get_accessible().set_name(title)

    def submit(self):
        if self.busy:
            return
        request = self.join
        security = self.security.get_active_id()
        try:
            ssid = request.ssid or ssid_bytes(self.ssid.get_text())
        except ValueError as error:
            self.notice(str(error))
            return
        password = self.password.get_text()
        saved = next((profile for profile in self.state.profiles
                      if not request.ssid and profile.ssid == ssid and profile.security == security
                      and request.path in profile.devices), None)
        if not saved and not valid_password(security, password):
            self.notice(_('Invalid Wi-Fi password. Check its length.'))
            self.password.grab_focus()
            return
        self.password.set_text('')
        self.password_visibility()
        target = Join(request.path, ssid, security, request.ap_path, request.hidden, saved.uuid if saved else '')
        self.connect(target, password='' if saved else password, remember=self.remember.get_active())

    def choose_profile(self, uuid):
        profile = next((profile for profile in self.state.profiles if profile.uuid == uuid), None)
        if profile is None or self.busy:
            return
        self.notice()
        self.clear_form()
        self.saved_profile = uuid
        caption = SECURITY_LABELS[profile.security]
        if profile.hidden:
            caption += '  ·  ' + _('Hidden network')
        caption += '  ·  ' + (_('Automatic') if profile.autoconnect else _('Manual'))
        self.form_body.pack_start(label(profile.name, 'section'), False, False, 0)
        self.form_body.pack_start(label(caption, 'muted', wrap=True), False, False, 0)
        path = self.state.selected if self.state.selected in profile.devices else next(iter(profile.devices), '')
        activate = button(_('Connect'), lambda: self.connect(
            Join(path, profile.ssid, profile.security, hidden=profile.hidden, profile=uuid)), style='primary')
        activate.set_sensitive(bool(path) and self.state.wifi and not profile.active)
        self.form_body.pack_start(activate, False, False, 0)
        self.form_body.pack_start(button(_('Forget this network…'), lambda: self.confirm_forget(uuid)), False, False, 0)
        self.form_body.show_all()
        self.go('form', _('Wi-Fi profile'))

    def confirm_forget(self, uuid):
        self.clear_form()
        self.notice()
        self.form_body.pack_start(label(_('Remove this profile from NetworkManager? This may interrupt an active connection.'),
                                       wrap=True), False, False, 0)
        self.form_body.pack_start(button(_('Forget network'), lambda: self.forget(uuid), style='primary'),
                                  False, False, 0)
        self.form_body.pack_start(button(_('Cancel'), lambda: self.choose_profile(uuid)), False, False, 0)
        self.form_body.show_all()
        self.go('form', _('Forget network'))

    def forget(self, uuid):
        self.begin()

        def finished(error):
            self.end(error, (lambda: self.forget(uuid)) if error else None)
            if not self.closed and not error:
                self.back()

        self.backend.delete(uuid, finished)

    def connect(self, request, *, password='', remember=False):
        self.begin(connecting=True)

        def finished(error, auth):
            if not error:
                self.clear_form()
                self.saved_profile = None
                self.go('main', _('Network'))
            if auth and request.profile and request.security in PERSONAL:
                alternate = Join(request.path, request.ssid, request.security, request.ap_path, request.hidden)
                retry = lambda: self.show_join(alternate, temporary=True)
            elif request.profile:
                retry = lambda: self.connect(request)
            elif self.join is not None:
                retry = self.password.grab_focus if request.security in PERSONAL else self.submit
            else:
                retry = lambda: self.show_join(request)
            self.end(error, retry if error else None)

        self.backend.connect(request.path, request.ssid, request.security, ap_path=request.ap_path,
                             profile=request.profile, hidden=request.hidden, password=password,
                             remember=remember, done=finished)

    def begin(self, connecting=False):
        self.notice()
        self.busy = True
        self.form_body.set_sensitive(False)
        self.saved.list.set_sensitive(False)
        self.update(self.state)
        if connecting:
            self.notice(_('Connecting…'))
            self.alert.get_style_context().remove_class('error')

    def end(self, error, retry=None):
        self.busy = False
        if not self.window.get_visible():
            self.window.destroy()
            return
        self.form_body.set_sensitive(True)
        self.saved.list.set_sensitive(True)
        self.alert.get_style_context().add_class('error')
        self.update(self.state)
        self.notice(error, retry)
        if error and self.join is not None and self.password_row.get_visible():
            self.password.grab_focus()

    def show_details(self):
        self.notice()
        self.go('details', _('Network information'))
        self.render_details()

    def render_details(self):
        if self.details_interfaces == self.state.interfaces:
            return
        self.details_interfaces = self.state.interfaces
        focused = next((path for path, control in self.detail_edit_buttons.items() if control.is_focus()), '')
        self.detail_edit_buttons.clear()
        for child in self.details_body.get_children():
            child.destroy()
        entries = vertical()
        for device in self.state.interfaces:
            card = vertical(3)
            card.get_style_context().add_class('card')
            heading = ('Wi-Fi' if device.wifi else 'Ethernet') + '  ·  ' + device.name
            header = Gtk.Box(spacing=8)
            header.pack_start(label(heading, 'section'), True, True, 0)
            if self.backend and device.managed:
                control = button(_('Edit'), lambda path=device.path: self.choose_ip_profile(path))
                self.detail_edit_buttons[device.path] = control
                header.pack_end(control, False, False, 0)
            card.pack_start(header, False, False, 0)
            state = STATES.get(device.state, _('Connecting…'))
            if not device.wifi:
                state += '  ·  ' + (_('Cable connected') if device.carrier else _('Cable disconnected'))
            card.pack_start(label(state, 'muted', wrap=True), False, False, 0)
            if device.access_point:
                card.pack_start(label(ssid_label(device.access_point.ssid), wrap=True), False, False, 0)
                card.pack_start(label(ap_details(device.access_point), 'muted', wrap=True), False, False, 0)
            for field, values in (('IPv4', device.ipv4), ('IPv6', device.ipv6),
                                  ('MAC', (device.mac,) if device.mac else ())):
                value = label(field + '   ' + ('\n         '.join(values) or '—'), wrap=True)
                value.set_selectable(True)
                card.pack_start(value, False, False, 0)
            entries.pack_start(card, False, False, 0)
        self.details_body.pack_start(scroll(entries, maximum=335), False, False, 0)
        self.details_body.show_all()
        if focused in self.detail_edit_buttons:
            self.detail_edit_buttons[focused].grab_focus()

    def choose_ip_profile(self, path):
        profiles = self.backend.editable_profiles(path)
        if not profiles:
            self.notice(_('No editable NetworkManager profile for this interface.'))
            return
        if len(profiles) == 1:
            self.edit_ip_profile(profiles[0])
            return
        self.notice()
        self.clear_form()
        self.ip_page = True
        choice = Gtk.ComboBoxText()
        choice.get_accessible().set_name(_('Network profile'))
        for profile in profiles:
            choice.append(profile.uuid, profile.name)
        choice.set_active(0)
        self.form_body.pack_start(choice, False, False, 0)
        self.form_body.pack_start(button(_('Edit this profile'), lambda: self.edit_ip_profile(
            next(profile for profile in profiles if profile.uuid == choice.get_active_id())), style='primary'),
            False, False, 0)
        self.form_body.show_all()
        self.go('form', _('Choose a profile'))
        choice.grab_focus()

    def edit_ip_profile(self, profile):
        self.notice()
        self.clear_form()
        self.ip_page = True
        self.ip_editor = IPEditor(profile, self.form_body, label, vertical, scroll, button, self.back, self.apply_ip)
        self.go('form', _('Edit profile'))
        self.ip_editor.ipv4.mode.grab_focus()

    def apply_ip(self):
        if self.busy:
            return
        try:
            settings = self.ip_editor.settings()
        except ValueError as error:
            self.notice(str(error))
            return
        self.begin()
        self.ip_transaction = self.backend.ip_transaction(self.ip_editor.profile, settings,
                                                          self.confirm_ip, self.finish_ip)
        self.ip_transaction.start()

    def confirm_ip(self, deadline):
        self.clear_form()
        self.ip_editor = None
        self.form_body.set_sensitive(True)
        self.form_body.pack_start(label(_('Check your connection before you keep these settings.'), wrap=True),
                                  False, False, 0)
        counter = label(style='section', wrap=True)
        self.form_body.pack_start(counter, False, False, 0)
        progress = Gtk.ProgressBar()
        self.form_body.pack_start(progress, False, False, 0)
        footer = Gtk.Box(spacing=6)
        restore = button(_('Restore'), self.ip_transaction.abort)
        keep = button(_('Keep changes'), lambda: self.keep_ip(counter, footer), style='primary')
        footer.pack_start(restore, True, True, 0)
        footer.pack_start(keep, True, True, 0)
        self.form_body.pack_start(footer, False, False, 0)
        self.form_body.show_all()
        self.go('form', _('Confirm IP settings'))
        restore.grab_focus()

        def tick():
            remaining = max(0, deadline - boot_time())
            seconds = math.ceil(remaining)
            counter.set_text(ngettext('Automatic rollback in {seconds} second',
                                      'Automatic rollback in {seconds} seconds', seconds).format(seconds=seconds))
            progress.set_fraction(min(1, remaining / CONFIRM_SECONDS))
            if not remaining:
                self.ip_timer = 0
                footer.set_sensitive(False)
                self.ip_transaction.abort(_('Time expired. NetworkManager is restoring the previous settings.'))
                return False
            return True

        if tick():
            self.ip_timer = GLib.timeout_add(100, tick)
            self.spinner.stop()
            self.spinner.hide()

    def stop_ip_timer(self):
        if self.ip_timer:
            GLib.source_remove(self.ip_timer)
            self.ip_timer = 0

    def keep_ip(self, counter, footer):
        self.stop_ip_timer()
        self.spinner.show()
        self.spinner.start()
        counter.set_text(_('Saving profile…'))
        footer.set_sensitive(False)
        self.ip_transaction.keep()

    def finish_ip(self, error):
        self.stop_ip_timer()
        self.ip_transaction = None
        if not error or self.ip_editor is None:
            self.ip_page = False
            self.ip_editor = None
            self.clear_form()
            self.go('details', _('Network information'))
            self.render_details()
        self.end(error)

    def on_key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def on_delete(self, *_):
        self.close()
        return True

    def close(self):
        if self.ip_transaction and not self.ip_transaction.confirming:
            self.window.hide()
            self.ip_transaction.abort()
            return
        if self.join is not None:
            self.password.set_text('')
            self.password_visibility()
        if self.busy:
            self.window.hide()
        else:
            self.window.destroy()

    def destroyed(self, *_):
        self.closed = True
        self.stop_ip_timer()
        if self.position_request:
            self.position_request.cancel()
        GLib.source_remove(self.palette_timer)
        Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)
        if self.backend:
            self.backend.close()

    def present(self):
        if self.position_request:
            return
        if self.layer_shell is None or not os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):
            self.window.present()
            return
        try:
            process = Gio.Subprocess.new(['hyprctl', '-j', 'cursorpos'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self.window.present()
            return
        cancel = Gio.Cancellable()
        self.position_request = cancel

        def expire():
            process.force_exit()
            cancel.cancel()
            return False

        def located(_process, result):
            if not cancel.is_cancelled():
                GLib.source_remove(timeout)
            self.position_request = None
            if self.closed:
                return
            try:
                _, output, _error = process.communicate_utf8_finish(result)
                point = json.loads(output)
                display = self.window.get_display()
                monitors = (display.get_monitor(index) for index in range(display.get_n_monitors()))
                monitor, margin = placement(((item, item.get_geometry()) for item in monitors),
                                            point['x'], point['y'], WIDTH)
                if monitor and monitor != self.layer_shell.get_monitor(self.window):
                    self.layer_shell.set_monitor(self.window, monitor)
                self.layer_shell.set_margin(self.window, self.layer_shell.Edge.RIGHT, margin)
            except (GLib.Error, ValueError, TypeError, KeyError):
                pass
            self.window.present()

        timeout = GLib.timeout_add(450, expire)
        process.communicate_utf8_async(None, cancel, located)
