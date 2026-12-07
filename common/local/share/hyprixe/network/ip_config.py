"""Editable IP fields and their translation to existing libnm profiles."""

from hyprixe_i18n import _

from dataclasses import dataclass, replace
import ipaddress
import re
import socket


@dataclass(frozen=True)
class Family:
    method: str
    addresses: tuple = ()
    gateway: str = ''
    dns: tuple = ()
    ignore_auto_dns: bool = False


@dataclass(frozen=True)
class IPProfile:
    ipv4: Family
    ipv6: Family
    autoconnect: bool


@dataclass(frozen=True)
class EditableProfile:
    uuid: str
    name: str
    path: str
    version: int
    settings: IPProfile


def parse_address(value, family, field):
    try:
        address = ipaddress.ip_address(value.strip())
        if address.version != family or getattr(address, 'scope_id', None):
            raise ValueError
    except ValueError:
        raise ValueError(_('IPv{family} · {field}: invalid address.').format(family=family, field=field)) from None
    return str(address)


def parse_prefix(value, family):
    text = value.strip().removeprefix('/')
    try:
        if re.fullmatch(r'[0-9]{1,3}', text):
            prefix = int(text)
            if prefix <= (32 if family == 4 else 128):
                return prefix
        elif family == 4:
            mask = int(ipaddress.IPv4Address(text))
            prefix = mask.bit_count()
            if mask == ((1 << prefix) - 1) << (32 - prefix):
                return prefix
    except ValueError:
        pass
    raise ValueError(_('IPv{family} · Invalid netmask or prefix.').format(family=family))


def parse_dns(text, family):
    return tuple(dict.fromkeys(parse_address(value, family, 'DNS')
                               for value in re.split(r'[\s,;]+', text.strip()) if value))


def family_from_form(family, original, method, address, prefix, gateway, dns, ignore_auto_dns):
    if method not in ('auto', 'manual', 'disabled'):
        # Preserve modes managed elsewhere unless the user chooses an editable mode.
        return original
    if method == 'disabled':
        return original if original.method == method else Family(method)
    servers = original.dns if dns.strip() == ', '.join(original.dns) else parse_dns(dns, family)
    if method == 'auto':
        base = original if original.method == 'auto' else Family('auto')
        return replace(base, dns=servers, ignore_auto_dns=ignore_auto_dns)
    address, separator, inline_prefix = address.strip().partition('/')
    primary = (parse_address(address, family, _('Address')), parse_prefix(inline_prefix if separator else prefix, family))
    addresses = (primary, *original.addresses[1:]) if original.method == 'manual' else (primary,)
    gateway = parse_address(gateway, family, _('Gateway')) if gateway.strip() else ''
    return Family(method, addresses, gateway, servers, original.ignore_auto_dns if original.method == method else False)


def read_family(setting):
    if setting is None:
        return Family('auto')
    return Family(setting.get_method() or 'auto',
                  tuple((setting.get_address(index).get_address(), setting.get_address(index).get_prefix())
                        for index in range(setting.get_num_addresses())),
                  setting.get_gateway() or '',
                  tuple(setting.get_dns(index) for index in range(setting.get_num_dns())),
                  setting.get_ignore_auto_dns())


def read_profile(connection):
    return IPProfile(read_family(connection.get_setting_ip4_config()), read_family(connection.get_setting_ip6_config()),
                     connection.get_setting_connection().get_autoconnect())


def patch_connection(nm, connection, original, requested, *, autoconnect):
    """Clone the profile and change only fields the editor changed.

    Applying a patch to the live connection also preserves differences between
    the activated settings and the saved profile that the editor did not touch.
    """
    updated = nm.SimpleConnection.new_clone(connection)
    for family, before, after, get_setting, setting_type in (
        (socket.AF_INET, original.ipv4, requested.ipv4, updated.get_setting_ip4_config, nm.SettingIP4Config),
        (socket.AF_INET6, original.ipv6, requested.ipv6, updated.get_setting_ip6_config, nm.SettingIP6Config),
    ):
        if before == after:
            continue
        setting = get_setting()
        if setting is None:
            setting = setting_type.new()
            setting.props.method = after.method
            updated.add_setting(setting)
        change_mode = before.method != after.method
        if change_mode:
            setting.props.method = after.method
        if change_mode or before.addresses != after.addresses:
            existing = {(address.get_address(), address.get_prefix()): address.dup()
                        for address in (setting.get_address(i) for i in range(setting.get_num_addresses()))}
            setting.clear_addresses()
            for value, prefix in after.addresses:
                address = existing.get((value, prefix)) or nm.IPAddress.new(family, value, prefix)
                setting.add_address(address)
        if change_mode or before.gateway != after.gateway:
            setting.props.gateway = after.gateway or None
        if change_mode or before.dns != after.dns:
            setting.clear_dns()
            for server in after.dns:
                if not setting.add_dns(server):
                    raise ValueError(_('A DNS server is not recognized by NetworkManager.'))
        if change_mode or before.ignore_auto_dns != after.ignore_auto_dns:
            setting.props.ignore_auto_dns = after.ignore_auto_dns
    if autoconnect and original.autoconnect != requested.autoconnect:
        updated.get_setting_connection().props.autoconnect = requested.autoconnect
    return updated
