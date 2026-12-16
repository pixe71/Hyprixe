#!/usr/bin/python3 -I
"""Detect and apply charge thresholds through the Linux power supply ABI."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


SYSFS = Path('/sys/class/power_supply')
ATTRIBUTES = ('charge_control_start_threshold', 'charge_control_end_threshold')
BOUNDS = ((0, 99), (1, 100))
TLP_SERVICES = ('tlp.service', 'tlp-pd.service')
UPOWER = 'org.freedesktop.UPower'
DEVICE = UPOWER + '.Device'
SYSTEM_BIN = ('/run/wrappers/bin', '/run/current-system/sw/bin', '/usr/sbin', '/usr/bin')
MISMATCH, ROLLBACK_FAILED, CONFLICT = 3, 4, 5


def battery_name(native_path):
    name = Path(native_path).name
    return name if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name) else None


def valid_limits(values):
    start, end = values
    return (any(value is not None for value in values)
            and all(value is None or (type(value) is int and low <= value <= high)
                    for value, (low, high) in zip(values, BOUNDS))
            and (start is None or end is None or start < end))


def read_limits(node, *, writable=False):
    values = []
    for attribute, (low, high) in zip(ATTRIBUTES, BOUNDS):
        path = node / attribute
        try:
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode) or (writable and not mode & stat.S_IWUSR):
                values.append(None)
                continue
            value = int(path.read_text())
        except (OSError, ValueError):
            value = None
        values.append(value if value is not None and low <= value <= high else None)
    return tuple(values)


def disable_values(values):
    return tuple(target if current is not None else None
                 for current, target in zip(values, (99, 100)))


def set_values(node, before, requested):
    if not valid_limits(requested) or any(
            (value is None) != (old is None) for old, value in zip(before, requested)):
        return CONFLICT

    def write(previous, target):
        # Raise the end threshold first if the new start would exceed it.
        end_first = target[0] is not None and previous[1] is not None and target[0] >= previous[1]
        order = (1, 0) if end_first else (0, 1)
        for index in order:
            value = target[index]
            if value is not None and value != previous[index]:
                fd = os.open(node / ATTRIBUTES[index], os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
                with os.fdopen(fd, 'w', encoding='ascii') as stream:
                    stream.write(f'{value}\n')

    try:
        write(before, requested)
        actual = read_limits(node, writable=True)
        if actual == requested:
            return 0
    except OSError:
        actual = read_limits(node, writable=True)
    try:
        write(actual, before)
    except OSError:
        return ROLLBACK_FAILED
    return MISMATCH if read_limits(node, writable=True) == before else ROLLBACK_FAILED


def bus_call(*args):
    busctl = next((Path(directory) / 'busctl' for directory in SYSTEM_BIN
                   if (Path(directory) / 'busctl').is_file()), None)
    if busctl is None:
        raise OSError
    result = subprocess.run([busctl, '--system', '--auto-start=no', '--json=short', 'call', *args],
                            check=True, capture_output=True, timeout=4, env={})
    return json.loads(result.stdout)['data'][0]


def native_owner(path, name):
    # TLP can run through hooks even when its service is inactive.
    if any((Path(directory) / 'tlp').is_file() for directory in SYSTEM_BIN):
        return False
    units = bus_call('org.freedesktop.systemd1', '/org/freedesktop/systemd1',
                     'org.freedesktop.systemd1.Manager', 'ListUnitsByNames', 'as', '2', *TLP_SERVICES)
    if any(unit[3] not in ('inactive', 'failed') for unit in units):
        return False
    fields = bus_call(UPOWER, path, 'org.freedesktop.DBus.Properties', 'GetAll', 's', DEVICE)
    props = {key: value['data'] for key, value in fields.items()}
    return (props.get('NativePath') is not None and battery_name(props['NativePath']) == name
            and props.get('Type') == 2 and props.get('PowerSupply') is True
            and props.get('IsPresent') is True and not props.get('ChargeThresholdEnabled'))


def main(args):
    import fcntl

    if os.geteuid() != 0 or len(args) != 4:
        return CONFLICT
    path, name, *values = args
    if not re.fullmatch(r'/org/freedesktop/UPower/devices/battery_[A-Za-z0-9_]+', path) or battery_name(name) != name:
        return CONFLICT
    if any(not re.fullmatch(r'(?:[0-9]{1,3}|-)', field) for field in values):
        return CONFLICT
    values = tuple(None if field == '-' else int(field) for field in values)
    if not valid_limits(values):
        return CONFLICT
    try:
        # Fixed, root-owned lock and sysfs paths. Never authorize a user-provided path.
        lock = os.open('/run/hyprixe-charge-thresholds.lock',
                       os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock, 'rb') as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not native_owner(path, name):
                return CONFLICT
            node = (SYSFS / name).resolve(strict=True)
            if not node.is_relative_to('/sys/devices') or (node / 'type').read_text().strip() != 'Battery':
                return CONFLICT
            before = read_limits(node, writable=True)
            return set_values(node, before, values)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError):
        return CONFLICT


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
