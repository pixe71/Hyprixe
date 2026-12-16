"""Power service data and charge-control capabilities."""

from dataclasses import dataclass, field
import math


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
    policy: dict = field(default_factory=dict)

    def can_set_charge_limit(self, path):
        device = self.batteries.get(path, {})
        return self.tlp_known and not self.tlp and device.get('ChargeThresholdSupported') is True
