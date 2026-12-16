"""Power service data and charge-control capabilities."""

from dataclasses import dataclass, field
import math
from pathlib import Path
import re

from power_thresholds import battery_name, valid_limits


PROFILES = ('power-saver', 'balanced', 'performance')


def number(properties, name, minimum=0, maximum=math.inf):
    value = properties.get(name)
    if type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum:
        return value
    return None


def battery(properties):
    return (properties.get('Type') == 2 and properties.get('PowerSupply') is True
            and properties.get('IsPresent', True))


def configured_limits(properties):
    supported = properties.get('ChargeThresholdSettingsSupported', 3)
    return tuple(number(properties, name, 0, 100) if supported & bit else None
                 for bit, name in ((1, 'ChargeStartThreshold'), (2, 'ChargeEndThreshold')))


def profile_ids(properties):
    available = {item.get('Profile') for item in properties.get('Profiles', ())}
    return tuple(profile for profile in PROFILES if profile in available)


def profile_driver(properties):
    drivers = {item.get('Driver', '').lower() for item in properties.get('Profiles', ())}
    known = drivers.intersection(('tuned', 'tlp'))
    return known.pop() if len(known) == 1 else ''


def tlp_device(properties):
    name = battery_name(properties.get('NativePath', ''))
    return name if name and re.fullmatch(r'(?:BAT|CMB)[0-9]+', name) else None


def tlp_values(start, end):
    return start is not None and end is not None and valid_limits((start, end))


def system_command(name):
    directories = ('/run/wrappers/bin', '/run/current-system/sw/bin', '/usr/sbin', '/usr/bin')
    if name == 'hyprixe-charge-thresholds':
        directories = ('/run/current-system/sw/bin', '/usr/local/libexec/hyprixe')
    for directory in directories:
        path = Path(directory) / name
        if path.is_file():
            return str(path)
    return None


@dataclass(frozen=True)
class State:
    connected: bool = False
    upower: dict | None = None
    display: dict = field(default_factory=dict)
    batteries: dict = field(default_factory=dict)
    profiles: dict = field(default_factory=dict)
    profile_conflict: bool = False
    tlp: bool = False
    tlp_known: bool = False
    native: bool = False
    limits: dict = field(default_factory=dict)
    observed_limits: dict = field(default_factory=dict)
    policy: dict = field(default_factory=dict)

    def charge_backend(self, path):
        device = self.batteries.get(path, {})
        if not self.tlp_known:
            return None
        if self.tlp:
            return 'tlp' if path in self.limits and not device.get('ChargeThresholdEnabled') else None
        if self.native and path in self.limits and not device.get('ChargeThresholdEnabled'):
            return 'native'
        return 'upower' if device.get('ChargeThresholdSupported') else None
