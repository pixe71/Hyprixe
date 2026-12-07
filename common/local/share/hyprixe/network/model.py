"""Network and palette values shared by the GTK view and NetworkManager backend."""

from hyprixe_i18n import _

from dataclasses import dataclass
import os
from pathlib import Path
import re
import unicodedata
import sys

sys.path.insert(0, os.environ.get('HYPRIXE_PANEL_RESOURCES') or str(Path(__file__).parent.parent / 'panels'))
from hyprixe_panel import DEFAULT_COLOURS, application_id, palette, placement


IDENTITY = 'hyprixe-network'
OPEN, WPA2, WPA3, TRANSITION, OWE, ENTERPRISE, WEP, UNKNOWN = (
    'open', 'wpa-psk', 'sae', 'transition', 'owe', 'enterprise', 'wep', 'unknown',
)
SECURITY_LABELS = {
    OPEN: _('Open'), WPA2: 'WPA / WPA2', WPA3: 'WPA3', TRANSITION: 'WPA2 / WPA3',
    OWE: 'OWE', ENTERPRISE: _('Enterprise (802.1X)'), WEP: 'WEP', UNKNOWN: _('Unknown security'),
}
PERSONAL = (WPA2, WPA3, TRANSITION)
SUPPORTED = (OPEN, OWE, *PERSONAL)



@dataclass(frozen=True)
class AccessPoint:
    path: str
    ssid: bytes
    security: str
    signal: int
    frequency: int
    active: bool = False
    profile: str = ''


@dataclass(frozen=True)
class Network:
    strongest: AccessPoint
    target: AccessPoint

    @property
    def key(self):
        return self.strongest.ssid, self.strongest.security


@dataclass(frozen=True)
class Interface:
    path: str
    name: str
    wifi: bool
    managed: bool
    state: str
    mac: str
    ipv4: tuple = ()
    ipv6: tuple = ()
    carrier: bool = False
    profile: str = ''
    access_point: AccessPoint | None = None


@dataclass(frozen=True)
class Profile:
    uuid: str
    name: str
    ssid: bytes
    security: str
    hidden: bool
    autoconnect: bool
    devices: tuple
    active: bool = False


@dataclass(frozen=True)
class State:
    service: str = 'loading'
    wifi: bool = False
    hardware: bool = False
    interfaces: tuple = ()
    selected: str = ''
    networks: tuple = ()
    profiles: tuple = ()
    scanning: bool = False

    @property
    def device(self):
        return next((device for device in self.interfaces if device.path == self.selected), None)


def ssid_label(ssid):
    if not ssid:
        return _('Hidden network')
    text = ssid.decode('utf-8', 'replace')
    return ''.join('�' if unicodedata.category(char) in ('Cc', 'Cf') else char for char in text)


def ssid_bytes(text):
    ssid = text.encode('utf-8')
    if not 1 <= len(ssid) <= 32 or b'\0' in ssid:
        raise ValueError(_('The SSID must contain between 1 and 32 bytes.'))
    return ssid


def security_kind(privacy, psk, sae, owe, enterprise, protected):
    if sae and psk:
        return TRANSITION
    if sae:
        return WPA3
    if psk:
        return WPA2
    if enterprise:
        return ENTERPRISE
    if owe:
        return OWE
    if protected:
        return UNKNOWN
    return WEP if privacy else OPEN


def valid_password(security, password):
    if security not in PERSONAL:
        return not password
    size = len(password.encode('utf-8'))
    if security == WPA3:
        return 1 <= size <= 63
    return 8 <= size <= 63 or bool(re.fullmatch(r'[0-9a-fA-F]{64}', password))


def group_networks(access_points):
    groups = {}
    for ap in sorted(access_points, key=lambda ap: (not ap.active, -ap.signal, ap.path)):
        if ap.ssid:
            groups.setdefault((ap.ssid, ap.security), []).append(ap)
    networks = [Network(aps[0], next((ap for ap in aps if ap.profile), aps[0]))
                for aps in groups.values()]
    return tuple(sorted(networks, key=lambda network: (not network.strongest.active,
                        -network.strongest.signal, ssid_label(network.strongest.ssid).casefold(),
                        network.key)))
