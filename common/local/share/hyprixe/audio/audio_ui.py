"""GTK controls for the shared session audio state."""

from collections import defaultdict
import os
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk, Pango

from audio_backend import AudioBackend, Request
from audio_model import State, limit_for, stereo_balance, volume_percent
from hyprixe_gtk import PanelPosition, button, icon, init_layer, label, scroll, vertical
from hyprixe_i18n import _
from hyprixe_panel import css, palette


IDENTITY = 'hyprixe-audio'
PANEL_ID = 'audio-panel'
PAGES = {'output': _('Output'), 'input': _('Input'), 'apps': _('Applications'), 'devices': _('Devices')}
ERRORS = {
    'gone': _('The audio device, stream or selection is no longer available.'),
    'stale': _('The audio service restarted. Select the device or stream again.'),
    'failed': _('The audio service could not apply this change.'),
}


def card():
    box = vertical(7)
    box.get_style_context().add_class('card')
    return box


def caption(parent, text):
    child = label(text, 'section', wrap=True)
    parent.pack_start(child, False, False, 0)
    return child


def compact_button(text, action, *, glyph=None):
    widget = button(text, action, glyph=glyph)
    if glyph is None:
        widget.get_child().set_line_wrap(True)
        widget.get_child().set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.get_child().set_justify(Gtk.Justification.CENTER)
    return widget


class Choices(Gtk.ComboBoxText):
    def __init__(self, title, action):
        super().__init__()
        self.options = ()
        self.updating = False
        self.get_accessible().set_name(title)
        for cell in self.get_cells():
            cell.set_property('ellipsize', Pango.EllipsizeMode.END)
            cell.set_property('max-width-chars', 26)
        self.connect('changed', lambda *_: action(self.get_active_id())
                     if not self.updating and self.get_active_id() else None)

    def update(self, options, selection):
        options = tuple(options)
        self.updating = True
        if self.options != options:
            self.remove_all()
            for key, title in options:
                self.append(key, title)
            self.options = options
        self.set_active_id(selection)
        self.set_sensitive(bool(options))
        self.updating = False


class Volume(Gtk.Box):
    def __init__(self, panel, accessible):
        super().__init__(spacing=8)
        self.panel = panel
        self.targets = ()
        self.syncing = self.muted = False
        self.timer = 0
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.get_accessible().set_name(accessible)
        self.scale.connect('value-changed', self.slide)
        self.pct = label(style='accent')
        self.pct.set_width_chars(5)
        self.pct.set_xalign(1)
        self.mute = compact_button(_('Mute'), self.toggle_mute, glyph='audio-volume-high-symbolic')
        self.pack_start(self.scale, True, True, 0)
        self.pack_start(self.pct, False, False, 0)
        self.pack_start(self.mute, False, False, 0)
        self.connect('destroy', self.cancel)

    def update(self, items):
        items = tuple(items)
        targets = tuple(item.target for item in items)
        if targets != self.targets:
            self.cancel()
            self.targets = targets
        self.syncing = True
        self.scale.set_sensitive(any(item.volumes for item in items))
        self.mute.set_sensitive(bool(items))
        self.scale.set_range(0, limit_for(self.panel.amplified))
        if not self.timer:
            percent = max((volume_percent(item.volumes) for item in items), default=0)
            self.scale.set_value(percent)
            self.pct.set_text(f'{percent}%' if items else '—')
        self.muted = bool(items) and all(item.muted for item in items)
        title = _('Unmute') if self.muted else _('Mute')
        self.mute.set_tooltip_text(title)
        self.mute.get_accessible().set_name(title)
        self.mute.set_image(icon('audio-volume-muted-symbolic' if self.muted else 'audio-volume-high-symbolic'))
        self.syncing = False

    def slide(self, _widget):
        if not self.syncing and self.targets:
            self.cancel()
            self.pct.set_text(f'{round(self.scale.get_value())}%')
            self.timer = GLib.timeout_add(75, self.apply_volume)

    def apply_volume(self):
        self.timer = 0
        self.panel.send('volume', self.targets, self.scale.get_value())
        return False

    def toggle_mute(self):
        if self.targets:
            self.panel.send('mute', self.targets, not self.muted)

    def cancel(self, *_args):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0


class MixerRow:
    def __init__(self, panel, show_identity=True):
        self.panel = panel
        self.streams = ()
        self.box = card() if show_identity else vertical(4)
        self.header = Gtk.Box(spacing=8)
        self.icon = icon('applications-multimedia-symbolic', True)
        self.header.pack_start(self.icon, False, False, 0)
        self.name = label(style='section')
        self.header.pack_start(self.name, True, True, 0)
        self.box.pack_start(self.header, False, False, 0)
        self.details = label(style='muted', wrap=True)
        self.box.pack_start(self.details, False, False, 0)
        self.volume = Volume(panel, _('Application volume'))
        self.box.pack_start(self.volume, False, False, 0)
        self.route = Choices(_('Stream device'), self.move)
        self.box.pack_start(self.route, False, False, 0)
        self.children = {}
        self.expand = Gtk.Expander(label=_('Individual streams')) if show_identity else None
        if self.expand:
            self.list = vertical()
            self.expand.add(self.list)
            self.box.pack_start(self.expand, False, False, 0)

    def update(self, streams, endpoints):
        self.streams = streams
        self.endpoints = {str(item.target.index): item for item in endpoints}
        stream = streams[0]
        text = stream.application if self.expand else stream.name
        self.name.set_text(text)
        self.name.set_tooltip_text(text)
        self.panel.set_icon(self.icon, stream.icon, 'applications-multimedia-symbolic')
        direction = _('Playback') if stream.direction == 'output' else _('Recording')
        playing = _('Active') if any(item.active for item in streams) else _('Idle')
        self.details.set_text(f'{direction} · {playing}')
        self.volume.update(streams)
        current = {item.device for item in streams}
        options = [(key, item.description) for key, item in self.endpoints.items()]
        selected = str(next(iter(current))) if len(current) == 1 else ''
        if selected not in self.endpoints:
            options.insert(0, ('current', _('Multiple devices') if len(current) > 1 else _('Current device unavailable')))
            selected = 'current'
        self.route.update(options, selected)
        self.route.set_sensitive(bool(endpoints))
        if self.expand:
            separate = streams if len(streams) > 1 else ()
            for target in self.children.keys() - {item.target for item in separate}:
                self.children.pop(target).box.destroy()
            for item in separate:
                widget = self.children.get(item.target)
                if widget is None:
                    widget = self.children[item.target] = MixerRow(self.panel, False)
                    self.list.pack_start(widget.box, False, False, 0)
                    widget.box.show_all()
                widget.update((item,), endpoints)
            self.expand.set_visible(bool(separate))

    def move(self, key):
        selected = self.endpoints.get(key)
        if selected:
            self.panel.send('route', tuple(item.target for item in self.streams), selected.target)


class Panel:
    def __init__(self, app, shell, backend_factory=AudioBackend):
        self.state = State()
        self.closed = self.amplified = self.syncing = False
        self.endpoint = self.hardware = ''
        self.meter_source = None
        self.pending = None
        self.balance_timer = 0
        self.groups, self.colours = {}, {}
        self.window = Gtk.ApplicationWindow(application=app, title=_('Hyprixe Audio'), resizable=False)
        gdk = self.window.get_display()
        monitors = [gdk.get_monitor(i).get_geometry() for i in range(gdk.get_n_monitors())]
        width = min(420, min((area.width - 22 for area in monitors), default=420))
        self.height = min(420, max(90, min((area.height - 185 for area in monitors), default=420)))
        self.window.set_default_size(width, -1)
        init_layer(self.window, shell, IDENTITY)
        self.position = PanelPosition(self.window, shell, width)
        self.window.connect('key-press-event', self.key)
        self.window.connect('destroy', self.destroy)

        self.provider = Gtk.CssProvider()
        self.screen = self.window.get_screen()
        Gtk.StyleContext.add_provider_for_screen(self.screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.paint()
        self.palette_timer = GLib.timeout_add_seconds(1, self.paint)
        self.backend = backend_factory(GLib.idle_add, self.update, self.report, self.measure)

        body = vertical(9)
        body.set_name(PANEL_ID)
        self.window.add(body)
        header = Gtk.Box(spacing=8)
        header.pack_start(icon('audio-volume-high-symbolic', True), False, False, 0)
        header.pack_start(label(_('Audio'), 'title', wrap=True), True, True, 0)
        header.pack_end(compact_button(_('Close'), self.window.destroy, glyph='window-close-symbolic'),
                        False, False, 0)
        body.pack_start(header, False, False, 0)
        self.nav = {}
        columns = 2 if width < 390 else len(PAGES)
        navbar = Gtk.Grid(column_spacing=3, row_spacing=3)
        for index, (name, title) in enumerate(PAGES.items()):
            tab = self.nav[name] = compact_button(title, lambda page=name: self.select(page))
            tab.set_hexpand(True)
            navbar.attach(tab, index % columns, index // columns, 1, 1)
        body.pack_start(navbar, False, False, 0)
        self.message = label(style='muted', wrap=True)
        body.pack_start(self.message, False, False, 0)
        self.error = label(style='error', wrap=True)
        body.pack_start(self.error, False, False, 0)
        self.stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        body.pack_start(self.stack, False, False, 0)

        self.default_choices, self.quick_volume, self.quick_status, self.quick_icon = {}, {}, {}, {}
        for direction in ('output', 'input'):
            self.build_quick(direction)
        self.build_apps()
        self.build_devices()
        self.window.show_all()
        self.error.hide()
        self.select('output')
        self.update(self.state)
        self.backend.start()

    def page(self, name):
        box = vertical()
        self.stack.add_named(scroll(box, minimum=64, maximum=self.height), name)
        return box

    def build_quick(self, direction):
        page = self.page(direction)
        box = card()
        page.pack_start(box, False, False, 0)
        title = _('Default output') if direction == 'output' else _('Default microphone')
        row = Gtk.Box(spacing=8)
        self.quick_icon[direction] = icon('audio-volume-high-symbolic', True)
        row.pack_start(self.quick_icon[direction], False, False, 0)
        row.pack_start(label(title, 'section', wrap=True), True, True, 0)
        box.pack_start(row, False, False, 0)
        self.default_choices[direction] = Choices(title, lambda key: self.set_default(direction, key))
        box.pack_start(self.default_choices[direction], False, False, 0)
        self.quick_status[direction] = label(style='muted', wrap=True)
        box.pack_start(self.quick_status[direction], False, False, 0)
        volume = self.quick_volume[direction] = Volume(self, _('Volume') if direction == 'output' else _('Microphone gain'))
        box.pack_start(volume, False, False, 0)
        if direction == 'input':
            meter_box = card()
            self.meter_switch = Gtk.CheckButton(label=_('Show microphone level'))
            self.meter_switch.connect('toggled', self.toggle_meter)
            meter_box.pack_start(self.meter_switch, False, False, 0)
            self.meter = Gtk.ProgressBar()
            self.meter.get_accessible().set_name(_('Microphone level'))
            meter_box.pack_start(self.meter, False, False, 0)
            page.pack_start(meter_box, False, False, 0)
            caption(page, _('Apps using this microphone'))
            self.capture = label(style='muted', wrap=True)
            page.pack_start(self.capture, False, False, 0)

    def build_apps(self):
        self.app_list = self.page('apps')
        self.no_streams = label(_('No application audio streams.'), 'muted', wrap=True)
        self.app_list.pack_start(self.no_streams, False, False, 0)

    def build_devices(self):
        page = self.page('devices')
        controls = self.endpoint_box = card()
        page.pack_start(controls, False, False, 0)
        caption(controls, _('Output and input devices'))
        self.device_choice = Choices(_('Audio device'), self.select_endpoint)
        controls.pack_start(self.device_choice, False, False, 0)
        self.device_details = label(style='muted', wrap=True)
        info = Gtk.Box(spacing=8)
        self.device_icon = icon('audio-speakers-symbolic', True)
        info.pack_start(self.device_icon, False, False, 0)
        info.pack_start(self.device_details, True, True, 0)
        controls.pack_start(info, False, False, 0)
        self.device_volume = Volume(self, _('Device volume'))
        controls.pack_start(self.device_volume, False, False, 0)
        self.port_box = vertical(4)
        caption(self.port_box, _('Port'))
        self.port = Choices(_('Device port'), self.set_port)
        self.port_box.pack_start(self.port, False, False, 0)
        controls.pack_start(self.port_box, False, False, 0)
        self.stereo_box = vertical(4)
        caption(self.stereo_box, _('Balance'))
        self.balance = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -1, 1, .05)
        self.balance.set_draw_value(False)
        self.balance.add_mark(0, Gtk.PositionType.BOTTOM, None)
        self.balance.get_accessible().set_name(_('Balance'))
        self.balance.connect('value-changed', self.change_balance)
        self.stereo_box.pack_start(self.balance, False, False, 0)
        self.tests = Gtk.Box(homogeneous=True, spacing=5)
        self.tests.pack_start(compact_button(_('Test left'), lambda: self.tone('left')), True, True, 0)
        self.tests.pack_start(compact_button(_('Test right'), lambda: self.tone('right')), True, True, 0)
        self.stereo_box.pack_start(self.tests, False, False, 0)
        controls.pack_start(self.stereo_box, False, False, 0)

        self.profile_box = card()
        caption(self.profile_box, _('Audio hardware'))
        self.card_choice = Choices(_('Hardware device'), self.select_card)
        self.profile_box.pack_start(self.card_choice, False, False, 0)
        caption(self.profile_box, _('Active profile'))
        self.profiles = Choices(_('Audio profile'), self.set_profile)
        self.profile_box.pack_start(self.profiles, False, False, 0)
        self.bluetooth_help = label(_('High-quality Bluetooth playback and the headset microphone may require different profiles.'), 'muted', wrap=True)
        self.profile_box.pack_start(self.bluetooth_help, False, False, 0)
        page.pack_start(self.profile_box, False, False, 0)
        self.amplify = Gtk.CheckButton(label=_('Allow volume above 100% (up to 150%)'))
        self.amplify.get_child().set_line_wrap(True)
        self.amplify.connect('toggled', self.toggle_amplify)
        page.pack_start(self.amplify, False, False, 0)

    def set_icon(self, image, name, fallback):
        theme = Gtk.IconTheme.get_for_screen(self.screen)
        image.set_from_icon_name(name if theme.has_icon(name) else fallback, Gtk.IconSize.MENU)

    def paint(self):
        colors = palette(os.environ, Path.home())
        if colors != self.colours:
            accent, surface = colors['accent'], colors['surface_alt']
            extra = (f'#{PANEL_ID} scale trough {{ background: {surface}; }}'
                     f'#{PANEL_ID} scale highlight {{ background: {accent}; }}').encode()
            self.provider.load_from_data(css(colors, IDENTITY, PANEL_ID) + extra)
            self.colours = colors
        return True

    def select(self, page):
        self.stack.set_visible_child_name(page)
        for name, widget in self.nav.items():
            style = widget.get_style_context()
            (style.add_class if name == page else style.remove_class)('primary')
        if page != 'input':
            self.stop_meter()

    def send(self, operation, targets, value=None):
        if self.closed or self.state.status != 'ready':
            return
        request = Request(self.state.epoch, operation, targets, value, self.amplified)
        if operation in ('route', 'default', 'port', 'profile', 'test'):
            self.pending = request
            self.status()
        self.error.hide()
        self.backend.submit(request)

    def report(self, request, error):
        if self.closed:
            return
        if request == self.pending:
            self.pending = None
            self.status()
            if request.action == 'test':
                self.update(self.state)
        if error:
            if request.action == 'meter' and request.targets and self.meter_source == request.targets[0]:
                self.stop_meter()
            self.update(self.state)
            self.error.set_text(ERRORS[error])
            self.error.show()

    def status(self):
        message = {'loading': _('Connecting to the audio service…'),
                   'unavailable': _('Audio service unavailable. Waiting to reconnect…')}.get(self.state.status, '')
        if self.state.status == 'ready':
            if self.pending:
                message = _('Applying audio changes…')
            elif not self.state.outputs and not self.state.inputs:
                message = _('No audio devices available.')
        self.message.set_text(message)
        self.message.set_visible(bool(message))

    def update(self, state):
        if self.closed:
            return
        self.state = state
        self.status()
        self.syncing = True
        for direction, endpoints in (('output', state.outputs), ('input', state.inputs)):
            default = state.default(direction)
            self.default_choices[direction].update(
                ((str(item.target.index), item.description) for item in endpoints),
                str(default.target.index) if default else None)
            self.quick_volume[direction].update((default,) if default else ())
            self.quick_status[direction].set_text(self.device_status(default))
            fallback = 'audio-speakers-symbolic' if direction == 'output' else 'audio-input-microphone-symbolic'
            self.set_icon(self.quick_icon[direction], default.icon if default else fallback, fallback)
        mic = state.default('input')
        if self.meter_source and (not mic or mic.target != self.meter_source or mic.muted):
            self.stop_meter()
        self.meter_switch.set_sensitive(bool(mic and not mic.muted))
        users = sorted({s.application for s in state.streams if mic and s.direction == 'input' and
                        s.active and s.device == mic.target.index})
        self.capture.set_text('\n'.join(users) if users else _('No applications using this microphone.'))
        self.update_apps()
        self.update_devices()
        self.syncing = False

    def device_status(self, endpoint):
        if not endpoint:
            return _('No device selected.')
        status = _('Active') if endpoint.active else _('Idle')
        port = next((p.description for p in endpoint.ports if p.name == endpoint.port), '')
        return f'{status} · {port}' if port else status

    def set_default(self, direction, key):
        endpoints = self.state.outputs if direction == 'output' else self.state.inputs
        item = next((item for item in endpoints if str(item.target.index) == key), None)
        if item:
            self.send('default', (item.target,))

    def update_apps(self):
        groups = defaultdict(list)
        for stream in self.state.streams:
            groups[(stream.group, stream.direction)].append(stream)
        for key in self.groups.keys() - groups.keys():
            self.groups.pop(key).box.destroy()
        self.no_streams.set_visible(not groups)
        for index, (key, streams) in enumerate(groups.items()):
            row = self.groups.get(key)
            if row is None:
                row = self.groups[key] = MixerRow(self)
                self.app_list.pack_start(row.box, False, False, 0)
                row.box.show_all()
            endpoints = self.state.outputs if key[1] == 'output' else self.state.inputs
            row.update(tuple(streams), endpoints)
            self.app_list.reorder_child(row.box, index + 1)

    def update_devices(self):
        self.endpoints = {f'{d.target.kind}:{d.target.index}': d for d in self.state.outputs + self.state.inputs}
        selected = self.endpoints.get(self.endpoint)
        self.selected = selected or next(iter(self.endpoints.values()), None)
        if selected != self.selected:
            self.cancel_balance()
        item = self.selected
        self.endpoint = f'{item.target.kind}:{item.target.index}' if item else ''
        options = ((key, f'{PAGES["output" if ep.target.kind == "sink" else "input"]} · {ep.description}')
                   for key, ep in self.endpoints.items())
        self.device_choice.update(options, self.endpoint or None)
        self.endpoint_box.set_visible(bool(item))
        self.device_volume.update((item,) if item else ())
        if item:
            fallback = 'audio-speakers-symbolic' if item.target.kind == 'sink' else 'audio-input-microphone-symbolic'
            self.set_icon(self.device_icon, item.icon, fallback)
            status = self.device_status(item)
            default = self.state.default('output' if item.target.kind == 'sink' else 'input')
            if item == default:
                status += ' · ' + _('Default')
            self.device_details.set_text(f'{status} · {item.rate} Hz' if item.rate else status)
            self.device_details.set_tooltip_text(item.name)
            self.port_box.set_visible(bool(item.ports))
            self.port.update(((p.name, p.description) for p in item.ports if p.available or p.name == item.port),
                             item.port or None)
            balance = stereo_balance(item.volumes, item.channels) if len(item.channels) == 2 else None
            self.stereo_box.set_visible(balance is not None)
            self.tests.set_visible(bool(item.target.kind == 'sink' and balance is not None))
            self.tests.set_sensitive(not item.muted and not (self.pending and self.pending.action == 'test'))
            if balance is not None and not self.balance_timer:
                self.balance.set_value(balance)

        self.cards = {str(card.target.index): card for card in self.state.cards}
        self.selected_card = self.cards.get(self.hardware)
        if not self.selected_card and item:
            self.selected_card = self.cards.get(str(item.card))
        self.selected_card = self.selected_card or next(iter(self.cards.values()), None)
        hardware = self.selected_card
        self.hardware = str(hardware.target.index) if hardware else ''
        self.profile_box.set_visible(bool(hardware))
        self.card_choice.update(((key, device.name) for key, device in self.cards.items()), self.hardware or None)
        self.profiles.update(((p.name, p.description) for p in hardware.profiles if p.available or p.name == hardware.profile)
                             if hardware else (), hardware.profile if hardware else None)
        self.bluetooth_help.set_visible(bool(hardware and hardware.bluetooth))

    def select_endpoint(self, key):
        self.cancel_balance()
        self.endpoint, self.hardware = key, ''
        self.update(self.state)

    def select_card(self, key):
        self.hardware = key
        self.update(self.state)

    def set_port(self, key):
        if self.selected and key != self.selected.port:
            self.send('port', (self.selected.target,), key)

    def set_profile(self, key):
        if self.selected_card and key != self.selected_card.profile:
            self.send('profile', (self.selected_card.target,), key)

    def toggle_amplify(self, widget):
        self.amplified = widget.get_active()
        self.update(self.state)

    def cancel_balance(self):
        if self.balance_timer:
            GLib.source_remove(self.balance_timer)
            self.balance_timer = 0

    def change_balance(self, widget):
        if not self.syncing and self.selected:
            self.cancel_balance()
            target, value = self.selected.target, widget.get_value()
            def do_set():
                self.balance_timer = 0
                self.send('balance', (target,), value)
                return False
            self.balance_timer = GLib.timeout_add(75, do_set)

    def tone(self, side):
        if self.selected and self.selected.target.kind == 'sink':
            self.send('test', (self.selected.target,), side)
            self.update(self.state)

    def toggle_meter(self, toggle):
        if self.syncing:
            return
        if toggle.get_active():
            source = self.state.default('input')
            if source and not source.muted and self.stack.get_visible_child_name() == 'input':
                self.meter_source = source.target
                self.send('meter', (source.target,))
        else:
            self.stop_meter()

    def stop_meter(self):
        if self.meter_source:
            self.meter_source = None
            self.backend.submit(Request(self.state.epoch, 'meter', ()))
        self.meter_switch.set_active(False)
        self.meter.set_fraction(0)

    def measure(self, epoch, source, level):
        if not self.closed and epoch == self.state.epoch and source == self.meter_source:
            self.meter.set_fraction(level)

    def key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.window.destroy()
            return True
        return False

    def present(self):
        self.position.present()

    def destroy(self, *_args):
        self.closed = True
        self.cancel_balance()
        self.position.close()
        self.backend.close()
        GLib.source_remove(self.palette_timer)
        Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)
