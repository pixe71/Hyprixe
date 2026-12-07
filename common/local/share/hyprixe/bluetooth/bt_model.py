"""BlueZ object snapshots and Bluetooth service names."""

from dataclasses import dataclass

from hyprixe_i18n import _


ADAPTER = 'org.bluez.Adapter1'
DEVICE = 'org.bluez.Device1'
BATTERY = 'org.bluez.Battery1'
BASE_UUID = '-0000-1000-8000-00805f9b34fb'
SERVICES = {
    '00001108': _('Headset (HSP)'),
    '0000110a': _('Audio source (A2DP)'),
    '0000110b': _('Audio sink (A2DP)'),
    '0000110c': _('Audio remote control (AVRCP)'),
    '0000110e': _('Audio remote control (AVRCP)'),
    '0000110f': _('Audio remote control (AVRCP)'),
    '00001112': _('Headset gateway (HSP)'),
    '00001115': _('Personal area network'),
    '00001116': _('Personal area network'),
    '00001117': _('Personal area network'),
    '0000111e': _('Hands-free audio (HFP)'),
    '0000111f': _('Hands-free gateway (HFP)'),
    '00001124': _('Human interface device'),
    '00001132': _('Message access'),
    '00001200': _('Device identification'),
    '00001800': _('Generic access'),
    '00001801': _('Generic attribute service'),
    '0000180a': _('Device information'),
    '0000180f': _('Battery service'),
    '00001812': _('Human interface device'),
}
AUDIO = frozenset(('00001108', '0000110a', '0000110b', '00001112', '0000111e', '0000111f'))
ICONS = {
    'audio-headset': ('audio-headset-symbolic', _('Headset')),
    'audio-headphones': ('audio-headphones-symbolic', _('Headphones')),
    'audio-speakers': ('audio-speakers-symbolic', _('Speaker')),
    'audio-card': ('audio-speakers-symbolic', _('Audio device')),
    'input-keyboard': ('input-keyboard-symbolic', _('Keyboard')),
    'input-mouse': ('input-mouse-symbolic', _('Mouse')),
    'input-gaming': ('input-gaming-symbolic', _('Game controller')),
    'phone': ('phone-symbolic', _('Phone')),
    'computer': ('computer-symbolic', _('Computer')),
    'printer': ('printer-symbolic', _('Printer')),
    'camera-photo': ('camera-photo-symbolic', _('Camera')),
}


def service_id(uuid):
    return uuid.lower().removesuffix(BASE_UUID)


def service_name(uuid):
    return SERVICES.get(service_id(uuid), uuid)


def device_icon(props):
    reported = props.get('Icon')
    if reported in ICONS:
        return reported
    appearance = props.get('Appearance', 0)
    if appearance in (0x03c1, 0x03c2, 0x03c3, 0x03c4):
        return {0x03c1: 'input-keyboard', 0x03c2: 'input-mouse',
                0x03c3: 'input-gaming', 0x03c4: 'input-gaming'}[appearance]
    device_class = props.get('Class', 0)
    major, minor = (device_class >> 8) & 31, (device_class >> 2) & 63
    if major == 4:
        return {1: 'audio-headset', 2: 'audio-headset', 5: 'audio-speakers',
                6: 'audio-headphones'}.get(minor, 'audio-card')
    if major == 5:
        return 'input-keyboard' if minor & 16 else 'input-mouse' if minor & 32 else ''
    return {1: 'computer', 2: 'phone'}.get(major, '')


@dataclass(frozen=True)
class Adapter:
    path: str
    name: str
    address: str
    powered: bool
    discovering: bool
    discoverable: bool
    pairable: bool


@dataclass(frozen=True)
class Device:
    path: str
    adapter: str
    name: str
    address: str
    icon: str
    connected: bool
    paired: bool
    trusted: bool
    battery: int | None
    rssi: int | None
    uuids: tuple

    @property
    def saved(self):
        return self.paired or self.trusted

    @property
    def audio(self):
        return tuple(sorted({service_name(uuid) for uuid in self.uuids if service_id(uuid) in AUDIO}))

    @property
    def appearance(self):
        if self.icon in ICONS:
            return ICONS[self.icon]
        if self.audio:
            return ICONS['audio-card']
        return 'bluetooth-symbolic', _('Bluetooth device')


@dataclass(frozen=True)
class State:
    status: str = 'loading'
    adapters: tuple = ()
    devices: tuple = ()


def snapshot(objects):
    adapters, devices = [], []
    for path, interfaces in objects.items():
        if ADAPTER in interfaces:
            props = interfaces[ADAPTER]
            address = props.get('Address', '')
            adapters.append(Adapter(path, props.get('Alias') or props.get('Name') or address or path,
                                    address, props.get('Powered', False), props.get('Discovering', False),
                                    props.get('Discoverable', False), props.get('Pairable', False)))
        if DEVICE in interfaces:
            props = interfaces[DEVICE]
            address = props.get('Address', '')
            battery = interfaces.get(BATTERY, {}).get('Percentage')
            devices.append(Device(path, props.get('Adapter', ''), props.get('Alias') or props.get('Name')
                                  or address or _('Unknown device'), address, device_icon(props),
                                  props.get('Connected', False), props.get('Paired', False) or
                                  props.get('Bonded', False), props.get('Trusted', False),
                                  battery if isinstance(battery, int) and 0 <= battery <= 100 else None,
                                  props.get('RSSI'), tuple(sorted(props.get('UUIDs', ())))))
    paths = {adapter.path for adapter in adapters}
    return State('ready', tuple(sorted(adapters, key=lambda a: (a.name.casefold(), a.path))),
                 tuple(sorted((device for device in devices if device.adapter in paths),
                              key=lambda d: (d.name.casefold(), d.path))))


def sections(devices, adapter):
    """Keep connected, saved and nearby devices mutually exclusive."""
    groups = ([], [], [])
    for device in devices:
        if device.adapter == adapter:
            groups[0 if device.connected else 1 if device.saved else 2].append(device)
    return groups
