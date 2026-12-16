"""GTK power profiles and battery controls."""

import os
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk

from hyprixe_gtk import PanelPosition, button, icon, init_layer, label, scroll, vertical
from hyprixe_i18n import _
from hyprixe_panel import css, palette
from power_backend import PowerBackend
from power_model import State, configured_limits, number, profile_driver, profile_ids
from power_thresholds import valid_limits


IDENTITY = 'hyprixe-power'
PANEL_ID = 'power-panel'
PROFILE_NAMES = {'power-saver': _('Power Saver'), 'balanced': _('Balanced'), 'performance': _('Performance')}
STATES = {1: _('Charging'), 2: _('Discharging'), 3: _('Empty'), 4: _('Fully charged'),
          5: _('Pending charge'), 6: _('Pending discharge')}
TECHNOLOGY = {1: _('Lithium-ion'), 2: _('Lithium-polymer'), 3: _('Lithium iron phosphate'),
              4: _('Lead-acid'), 5: _('Nickel-cadmium'), 6: _('Nickel-metal hydride')}
ACTIONS = {'ignore': _('Do nothing'), 'suspend': _('Suspend'), 'hibernate': _('Hibernate'),
           'hybrid-sleep': _('Hybrid sleep'), 'suspend-then-hibernate': _('Suspend then hibernate'),
           'lock': _('Lock'), 'poweroff': _('Power off'), 'sleep': _('Sleep')}


def card(title):
    box = vertical(6)
    box.get_style_context().add_class('card')
    box.pack_start(label(title, 'section', wrap=True), False, False, 0)
    return box


def choices(title):
    widget = Gtk.ComboBoxText()
    widget.get_accessible().set_name(title)
    return widget


def duration(seconds):
    hours, minutes = divmod(max(1, int(seconds) // 60), 60)
    if hours:
        return _('{hours} h {minutes} min').format(hours=hours, minutes=minutes)
    return _('{minutes} min').format(minutes=minutes)


def percent(value):
    return _('{value}%').format(value=round(value)) if value is not None else '—'


class Panel:
    def __init__(self, app, shell, backend_factory=PowerBackend):
        self.state = State()
        self.selected = 'overview'
        self.device_key = self.edit_key = None
        self.profile_keys = ()
        self.syncing = self.closed = False
        self.colours = {}
        self.backend = backend_factory(self.update, self.report)
        self.window = Gtk.ApplicationWindow(application=app, title=_('Hyprixe Power'), resizable=False)
        display = self.window.get_display()
        areas = [display.get_monitor(index).get_geometry() for index in range(display.get_n_monitors())]
        width = min(390, max(250, min((area.width - 22 for area in areas), default=390)))
        height = min(450, max(120, min((area.height - 145 for area in areas), default=450)))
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

        outer = vertical(8)
        outer.set_name(PANEL_ID)
        self.window.add(outer)
        header = Gtk.Box(spacing=8)
        header.pack_start(icon('battery-good-symbolic', True), False, False, 0)
        header.pack_start(label(_('Power'), 'title', wrap=True), True, True, 0)
        header.pack_end(button(_('Close'), self.window.destroy, glyph='window-close-symbolic'), False, False, 0)
        outer.pack_start(header, False, False, 0)
        self.error = label(style='error', wrap=True)
        outer.pack_start(self.error, False, False, 0)

        body = vertical()
        outer.pack_start(scroll(body, minimum=90, maximum=height), False, True, 0)
        profiles = card(_('Power profile'))
        self.profile = choices(_('Power profile'))
        self.profile.connect('changed', self.change_profile)
        self.profile_hint = label(style='muted', wrap=True)
        profiles.pack_start(self.profile, False, False, 0)
        profiles.pack_start(self.profile_hint, False, False, 0)
        body.pack_start(profiles, False, False, 0)

        self.battery_box = card(_('Battery'))
        self.source = label(style='muted', wrap=True)
        self.battery_box.pack_start(self.source, False, False, 0)
        self.device = choices(_('Battery'))
        self.device.connect('changed', self.change_battery)
        self.battery_box.pack_start(self.device, False, False, 0)
        self.charge = label(style='section', wrap=True)
        self.battery_box.pack_start(self.charge, False, False, 0)
        self.meter = Gtk.ProgressBar()
        self.meter.get_accessible().set_name(_('Battery charge'))
        self.battery_box.pack_start(self.meter, False, False, 0)
        self.estimate = label(style='muted', wrap=True)
        self.battery_box.pack_start(self.estimate, False, False, 0)
        self.details = Gtk.Expander(label=_('Battery details'))
        self.details.add(self.build_details())
        self.battery_box.pack_start(self.details, False, False, 0)
        body.pack_start(self.battery_box, False, False, 0)

        self.protection = card(_('Battery protection'))
        self.protection_hint = label(style='muted', wrap=True)
        self.protection.pack_start(self.protection_hint, False, False, 0)
        self.thresholds = vertical(5)
        self.start = self.threshold_entry(_('Start threshold'), 0, 99)
        self.end = self.threshold_entry(_('End threshold'), 1, 100)
        self.protection.pack_start(self.thresholds, False, False, 0)
        self.apply = button(_('Apply thresholds'), self.apply_limits, style='primary')
        self.preset = button(_('Enable charge limit'), self.enable_limit)
        self.disable = button(_('Disable charge limit'), self.disable_limit)
        self.reset = button(_('Restore configured limits'), self.reset_limits)
        self.changing_charge = False
        for action in (self.apply, self.preset, self.disable, self.reset):
            self.protection.pack_start(action, False, False, 0)
        body.pack_start(self.protection, False, False, 0)

        self.policy = Gtk.Expander(label=_('System power actions'))
        self.policy_text = label(style='muted', wrap=True)
        self.policy.add(self.policy_text)
        body.pack_start(self.policy, False, False, 0)

        self.window.show_all()
        self.error.hide()
        self.update(self.state)
        self.backend.start()

    def build_details(self):
        details = vertical(4)
        self.values = {}
        for key, title in (
            ('Energy', _('Stored energy')), ('EnergyFull', _('Full-charge capacity')),
            ('EnergyFullDesign', _('Design capacity')), ('Capacity', _('Battery health')),
            ('ChargeCycles', _('Charge cycles')), ('Technology', _('Technology')),
            ('Vendor', _('Manufacturer')), ('Model', _('Model')), ('Temperature', _('Temperature')),
        ):
            row = Gtk.Box(spacing=10)
            row.pack_start(label(title, 'muted', wrap=True), True, True, 0)
            self.values[key] = label(wrap=True)
            self.values[key].set_xalign(1)
            self.values[key].set_max_width_chars(20)
            row.pack_end(self.values[key], True, True, 0)
            details.pack_start(row, False, False, 0)
        return details

    def threshold_entry(self, title, lower, upper):
        row = Gtk.Box(spacing=6)
        caption = label(title, wrap=True)
        field = Gtk.SpinButton.new_with_range(lower, upper, 1)
        field.set_numeric(True)
        field.set_update_policy(Gtk.SpinButtonUpdatePolicy.IF_VALID)
        field.get_style_context().add_class('charge-threshold')
        caption.set_mnemonic_widget(field)
        field.get_accessible().set_name(title)
        row.pack_start(caption, True, True, 0)
        row.pack_start(field, False, False, 0)
        row.pack_start(label('%'), False, False, 0)
        self.thresholds.pack_start(row, False, False, 0)
        return field

    def paint(self):
        colours = palette(os.environ, Path.home())
        if colours != self.colours:
            self.colours = colours
            threshold_style = f'''
            #{PANEL_ID} spinbutton.charge-threshold {{
              color: {colours['foreground']}; background: transparent;
              border: 0; box-shadow: none; caret-color: {colours['foreground']};
            }}
            '''.encode()
            self.provider.load_from_data(css(colours, IDENTITY, PANEL_ID) + threshold_style)
        return GLib.SOURCE_CONTINUE

    def present(self):
        self.backend.refresh()
        self.position.present()

    def key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.window.destroy()
            return True
        return False

    def destroy(self, _window):
        if not self.closed:
            self.closed = True
            self.position.close()
            GLib.source_remove(self.palette_timer)
            Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)
            self.backend.close()

    def update(self, state):
        self.state = state
        available = profile_ids(state.profiles)
        self.syncing = True
        if available != self.profile_keys:
            self.profile_keys = available
            self.profile.remove_all()
            for key in available:
                self.profile.append(key, PROFILE_NAMES[key])
        if not self.profile.set_active_id(state.profiles.get('ActiveProfile', '')):
            self.profile.set_active(-1)
        self.profile.set_visible(bool(available))
        if state.profile_conflict:
            hint = _('Multiple power managers detected. Profile changes are unavailable.')
        elif not available:
            hint = (_('TLP manages power on this system.') if state.tlp
                    else _('No compatible power profile service is running.'))
        else:
            driver = profile_driver(state.profiles)
            hint = {'tlp': 'TLP', 'tuned': 'TuneD'}.get(driver, _('Power Profiles Daemon'))
            if state.profiles.get('PerformanceInhibited') or state.profiles.get('PerformanceDegraded'):
                hint += ' · ' + _('Performance is currently limited.')
            if state.profiles.get('BatteryAware') is True:
                hint += ' · ' + _('Battery-aware mode')
        self.profile_hint.set_text(hint)
        idle = state.policy.get('IdleAction')
        lid = state.policy.get('HandleLidSwitch')
        ac = state.policy.get('HandleLidSwitchExternalPower')
        docked = state.policy.get('HandleLidSwitchDocked')
        rows = []
        if idle:
            action = ACTIONS.get(idle, idle)
            seconds = number(state.policy, 'IdleActionUSec', 1)
            rows.append(_('System idle action · {action}').format(action=action)
                        if idle == 'ignore' or not seconds else
                        _('System idle action · {action} after {duration}').format(
                            action=action, duration=duration(seconds // 1000000)))
        if state.upower and state.upower.get('LidIsPresent'):
            for value, text in ((lid, _('Close lid on battery · {action}')),
                                (ac, _('Close lid on AC · {action}')),
                                (docked, _('Close lid while docked · {action}'))):
                if value:
                    rows.append(text.format(action=ACTIONS.get(value, value)))
        self.policy_text.set_text('\n'.join(rows))
        self.policy.set_visible(bool(rows))
        options = [(path, properties.get('Model') or path.rsplit('/', 1)[-1])
                   for path, properties in state.batteries.items()]
        if len(options) > 1:
            options = [('overview', _('All batteries')), *((path, f'{name} · {path.rsplit("/", 1)[-1]}')
                                                            for path, name in options)]
        if options != self.device_key:
            self.device_key = options
            self.device.remove_all()
            for path, title in options:
                self.device.append(path, title)
            if self.selected not in dict(options):
                self.selected = options[0][0] if options else 'overview'
            self.device.set_active_id(self.selected)
        self.device.set_visible(len(options) > 1)
        self.syncing = False
        self.battery_values()

    def battery_values(self):
        state = self.state
        device = state.batteries.get(self.selected)
        display = state.display if self.selected == 'overview' and state.batteries else device
        properties = display or {}
        if state.upower is None:
            source = _('Battery service unavailable.') if state.connected else _('Connecting to power services…')
        elif state.upower.get('OnBattery') is True:
            source = _('On battery')
        else:
            source = _('Plugged in') if state.upower.get('OnBattery') is False else _('Power source unknown')
        if state.upower and state.upower.get('LidIsPresent'):
            source += ' · ' + (_('Lid closed') if state.upower.get('LidIsClosed') else _('Lid open'))
        self.source.set_text(source)
        charge = number(properties, 'Percentage', 0, 100)
        state_text = STATES.get(properties.get('State'), _('State unknown'))
        if not state.batteries:
            state_text = _('No system battery detected.') if state.upower is not None else ''
        elif charge is not None:
            state_text = f'{percent(charge)} · {state_text}'
        self.charge.set_text(state_text)
        self.charge.set_visible(bool(state_text))
        self.meter.set_visible(charge is not None)
        self.meter.set_fraction((charge or 0) / 100)
        estimates = []
        if properties.get('State') == 2 and (remaining := number(properties, 'TimeToEmpty', 1)):
            estimates.append(_('{duration} remaining').format(duration=duration(remaining)))
        if properties.get('State') == 1 and (remaining := number(properties, 'TimeToFull', 1)):
            estimates.append(_('{duration} until fully charged').format(duration=duration(remaining)))
        if rate := number(properties, 'EnergyRate', .01):
            estimates.append(_('{value} W').format(value=f'{rate:.1f}'))
        warning = max(properties.get('WarningLevel', 0), state.display.get('WarningLevel', 0))
        if warning >= 3:
            estimates.append(_('Critical battery') if warning >= 4 else _('Low battery'))
        self.estimate.set_text(' · '.join(estimates))
        self.estimate.set_visible(bool(estimates))
        self.details.set_visible(device is not None)
        if device is not None:
            self.detail_values(device)
        self.protection_values(device)
        self.profile.set_sensitive(self.backend.can_change() and not state.profile_conflict and bool(self.profile_keys))

    def detail_values(self, device):
        for key in ('Energy', 'EnergyFull', 'EnergyFullDesign'):
            value = number(device, key, .01 if key != 'Energy' else 0)
            self.values[key].set_text(_('{value} Wh').format(value=f'{value:.1f}') if value is not None else '—')
        self.values['Capacity'].set_text(percent(number(device, 'Capacity', .01, 100)))
        cycles = number(device, 'ChargeCycles')
        self.values['ChargeCycles'].set_text(str(cycles) if cycles is not None else '—')
        self.values['Technology'].set_text(TECHNOLOGY.get(device.get('Technology'), '—'))
        for key in ('Vendor', 'Model'):
            self.values[key].set_text(device.get(key) or '—')
        temperature = number(device, 'Temperature', -100, 150)
        self.values['Temperature'].set_text(_('{value} °C').format(value=f'{temperature:.1f}') if temperature else '—')

    def protection_values(self, device):
        self.protection.set_visible(device is not None)
        mode = self.state.charge_backend(self.selected)
        enabled = device and device.get('ChargeThresholdEnabled')
        if device is None:
            return
        custom = mode in ('tlp', 'native')
        configured = configured_limits(device)
        if custom:
            start, end = self.state.limits[self.selected]
        else:
            observed = self.state.observed_limits.get(self.selected, (None, None))
            start, end = (default if actual is None else actual for actual, default in zip(observed, configured))
        if mode == 'tlp':
            hint = _('TLP applies temporary limits. The host can restore its configured values.')
        elif mode == 'native':
            hint = _('Changes apply to this battery. System policies may reapply their own limits.')
        elif mode == 'upower':
            if enabled and self.state.native and self.selected in self.state.limits:
                hint = _('Disable the UPower preset to edit custom thresholds.')
            else:
                hint = _('UPower can toggle the system preset. Custom thresholds are unavailable.')
        elif self.state.tlp and enabled:
            hint = _('An active UPower limit must be resolved by the host before using TLP controls.')
        elif self.state.tlp:
            hint = _('TLP charge controls are unavailable for this battery.')
        else:
            hint = _('This battery or system does not provide editable charge thresholds.')
        if not custom and start is not None:
            hint += '\n' + _('Start threshold {value}').format(value=percent(start))
        if not custom and end is not None:
            hint += '\n' + _('End threshold {value}').format(value=percent(end))
        self.protection_hint.set_text(hint)
        self.thresholds.set_visible(custom)
        self.start.get_parent().set_visible(custom and start is not None)
        self.end.get_parent().set_visible(custom and end is not None)
        self.apply.set_visible(custom)
        self.preset.set_visible((custom and end is not None) or (mode == 'upower' and not enabled))
        self.disable.set_visible(custom or (mode == 'upower' and bool(enabled)))
        self.reset.set_visible(mode == 'tlp')
        self.preset.set_label(_('Limit to 80%') if custom or configured[1] == 80 else _('Enable charge limit'))
        edit_key = (mode, self.selected, start, end)
        if custom and edit_key != self.edit_key:
            for entry, value in ((self.start, start), (self.end, end)):
                if value is not None:
                    entry.set_value(value)
        self.edit_key = edit_key
        self.protection.set_sensitive(self.backend.can_change())

    def change_profile(self, combo):
        if not self.syncing and (profile := combo.get_active_id()) and profile != self.state.profiles.get('ActiveProfile'):
            self.error.hide()
            self.backend.select_profile(profile)
            self.update(self.state)

    def change_battery(self, combo):
        if not self.syncing and (selected := combo.get_active_id()):
            self.selected = selected
            self.battery_values()

    def apply_limits(self):
        try:
            limits = tuple(int(entry.get_text()) if entry.get_parent().get_visible() else None
                           for entry in (self.start, self.end))
        except ValueError:
            self.report(_('Enter valid charge thresholds for this battery.'))
            return
        if all(value is not None for value in limits) and limits[0] >= limits[1]:
            self.report(_('The start threshold must be lower than the end threshold.'))
            return
        if not valid_limits(limits):
            self.report(_('Enter valid charge thresholds for this battery.'))
            return
        self.write_charge(self.backend.set_limits, self.selected, limits)

    def enable_limit(self):
        if self.state.charge_backend(self.selected) in ('tlp', 'native'):
            start, _end = self.state.limits[self.selected]
            if start is not None and start >= 80:
                start = 75
            self.write_charge(self.backend.set_limits, self.selected, (start, 80))
        else:
            self.write_charge(self.backend.set_preset, self.selected, True)

    def disable_limit(self):
        self.write_charge(self.backend.disable_limit, self.selected)

    def reset_limits(self):
        self.write_charge(self.backend.set_limits, self.selected)

    def write_charge(self, action, *arguments):
        self.error.hide()
        self.changing_charge = True
        action(*arguments)
        self.changing_charge = self.backend.busy
        self.battery_values()

    def report(self, message):
        if self.changing_charge:
            self.edit_key = None
            self.changing_charge = False
        self.error.set_text(message or '')
        self.error.set_visible(bool(message))
        self.battery_values()
