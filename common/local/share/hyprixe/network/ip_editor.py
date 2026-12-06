"""GTK controls for editing the IP properties of a NetworkManager profile."""

import ipaddress

from gi.repository import Gtk

from ip_config import IPProfile, family_from_form, parse_prefix


class FamilyEditor:
    def __init__(self, number, original, label):
        self.number, self.original = number, original
        self.widget = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.widget.get_style_context().add_class('card')
        self.widget.attach(label(f'IPv{number}', 'section'), 0, 0, 2, 1)
        options = {
            'auto': 'Automatique (DHCP)' if number == 4 else 'Automatique',
            'manual': 'Manuel',
        }
        if number == 6:
            options['disabled'] = 'Désactivé'
        if original.method not in options:
            options[original.method] = f'Mode existant ({original.method})'
        self.mode = Gtk.ComboBoxText(hexpand=True)
        self.mode.get_accessible().set_name(f'Mode IPv{number}')
        for key, title in options.items():
            self.mode.append(key, title)
        self.mode.set_active_id(original.method)
        self.widget.attach(label('Mode'), 0, 1, 1, 1)
        self.widget.attach(self.mode, 1, 1, 1, 1)
        address, prefix = original.addresses[0] if original.addresses else ('', '')
        self.address = self.field(2, 'Adresse', address, '192.0.2.10' if number == 4 else '2001:db8::10', label)
        self.prefix = self.field(3, 'Masque / préfixe' if number == 4 else 'Préfixe',
                                 str(prefix), '/24 ou 255.255.255.0' if number == 4 else '/64', label)
        self.hint = label(style='muted')
        self.widget.attach(self.hint, 1, 4, 1, 1)
        self.gateway = self.field(5, 'Passerelle', original.gateway,
                                  '192.0.2.1' if number == 4 else 'fe80::1', label)
        self.dns = self.field(6, 'Serveurs DNS', ', '.join(original.dns), 'Adresses séparées par une virgule', label)
        self.ignore = Gtk.CheckButton(label='Ignorer les DNS automatiques', active=original.ignore_auto_dns)
        self.widget.attach(self.ignore, 0, 7, 2, 1)
        self.extra = label('Les adresses secondaires sont conservées.', 'muted', wrap=True)
        self.widget.attach(self.extra, 0, 8, 2, 1)
        self.mode.connect('changed', lambda *_: self.refresh())
        self.prefix[1].connect('changed', lambda *_: self.refresh())
        self.prefix[1].connect('focus-out-event', self.normalize_prefix)
        self.address[1].connect('focus-out-event', self.split_address)

    def field(self, row, name, value, placeholder, label):
        title = label(name)
        entry = Gtk.Entry(text=value, placeholder_text=placeholder, width_chars=14, hexpand=True)
        entry.get_accessible().set_name(f'IPv{self.number} · {name}')
        self.widget.attach(title, 0, row, 1, 1)
        self.widget.attach(entry, 1, row, 1, 1)
        return title, entry

    def refresh(self):
        method = self.mode.get_active_id()
        manual = method == 'manual'
        for title, entry in (self.address, self.prefix, self.gateway):
            title.set_visible(manual)
            entry.set_visible(manual)
        for widget in self.dns:
            widget.set_visible(method in ('auto', 'manual'))
        self.ignore.set_visible(method == 'auto')
        self.extra.set_visible(manual and self.original.method == 'manual' and len(self.original.addresses) > 1)
        hint = ''
        if self.number == 4 and manual and self.prefix[1].get_text():
            try:
                prefix = parse_prefix(self.prefix[1].get_text(), 4)
                hint = f'/{prefix}  ·  {ipaddress.IPv4Network((0, prefix)).netmask}'
            except ValueError:
                pass
        self.hint.set_text(hint)
        self.hint.set_visible(bool(hint))

    def split_address(self, *_):
        value, sep, prefix = self.address[1].get_text().partition('/')
        if sep:
            try:
                parsed = parse_prefix(prefix, self.number)
            except ValueError:
                return False
            self.address[1].set_text(value.strip())
            self.prefix[1].set_text(f'/{parsed}')
        return False

    def normalize_prefix(self, *_):
        try:
            prefix = parse_prefix(self.prefix[1].get_text(), self.number)
        except ValueError:
            return False
        self.prefix[1].set_text(f'/{prefix}')
        return False

    def settings(self):
        return family_from_form(self.number, self.original, self.mode.get_active_id(),
                                self.address[1].get_text(), self.prefix[1].get_text(),
                                self.gateway[1].get_text(), self.dns[1].get_text(), self.ignore.get_active())


class IPEditor:
    def __init__(self, profile, body, label, vertical, scroll, button, cancel, apply):
        self.profile = profile
        self.ipv4 = FamilyEditor(4, profile.settings.ipv4, label)
        self.ipv6 = FamilyEditor(6, profile.settings.ipv6, label)
        self.autoconnect = Gtk.CheckButton(label='Connexion automatique', active=profile.settings.autoconnect)
        fields = vertical()
        fields.pack_start(self.ipv4.widget, False, False, 0)
        fields.pack_start(self.ipv6.widget, False, False, 0)
        body.pack_start(label(profile.name, 'section'), False, False, 0)
        body.pack_start(scroll(fields, maximum=408), False, False, 0)
        body.pack_start(self.autoconnect, False, False, 0)
        footer = Gtk.Box(spacing=6)
        footer.pack_start(button('Annuler', cancel), True, True, 0)
        footer.pack_start(button('Appliquer', apply, style='primary'), True, True, 0)
        body.pack_start(footer, False, False, 0)
        body.show_all()
        self.ipv4.refresh()
        self.ipv6.refresh()

    def settings(self):
        return IPProfile(self.ipv4.settings(), self.ipv6.settings(), self.autoconnect.get_active())
