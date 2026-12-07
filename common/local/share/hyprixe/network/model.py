"""Network and palette values shared by the GTK view and NetworkManager backend."""

from hyprixe_i18n import _

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata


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
DEFAULT_COLOURS = {
    'background': '#122434', 'surface': '#284d5b', 'surface_alt': '#345461',
    'foreground': '#e6f1f4', 'foreground_muted': '#cbe2e8', 'accent': '#7ed6ff',
    'border': '#4d7a8a', 'error': '#ff6b81', 'selection': '#457081',
}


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


def application_id(environ):
    runtime = environ.get('XDG_RUNTIME_DIR', '')
    wayland = environ.get('WAYLAND_DISPLAY')
    display = os.path.join(runtime, wayland) if wayland else environ.get('DISPLAY', '')
    seat = '\0'.join((runtime, display))
    digest = hashlib.sha256(os.fsencode(seat)).hexdigest()[:16]
    return 'org.hyprixe.Network.Session' + digest


def palette(environ, home):
    cache = Path(environ.get('XDG_CACHE_HOME') or home / '.cache')
    data = Path(environ.get('XDG_DATA_HOME') or home / '.local/share')
    for path in (cache / 'hyprixe/theme/current/palette.json',
                 data / 'hyprixe/theme/defaults/frosted-glass.json'):
        try:
            values = json.loads(path.read_text(encoding='utf-8'))
            colours = {role: values[role] for role in DEFAULT_COLOURS}
            if all(re.fullmatch(r'#[0-9a-fA-F]{6}', value) for value in colours.values()):
                return colours
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return DEFAULT_COLOURS


def placement(monitors, x, y, width=400):
    """Pick the pointer's output and a right margin below that output's top bar."""
    for monitor, bounds in monitors:
        if bounds.x <= x < bounds.x + bounds.width and bounds.y <= y < bounds.y + bounds.height:
            right = bounds.width - (x - bounds.x) - width // 2 if y - bounds.y < 65 else 85
            return monitor, max(10, min(right, bounds.width - width - 10))
    return None, 10
