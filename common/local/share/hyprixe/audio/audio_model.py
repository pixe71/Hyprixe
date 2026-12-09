"""Typed view of the session audio graph exposed by the Pulse protocol."""

from dataclasses import dataclass
import math


INVALID_INDEX = 2**32 - 1
DIRECTIONS = {'sink': 'output', 'source': 'input',
              'sink_input': 'output', 'source_output': 'input'}
TECHNICAL_ROLES = frozenset(('filter', 'dsp'))
INTERNAL_METER = 'org.hyprixe.Audio.Peak'
NORMAL_LIMIT = 100
AMPLIFIED_LIMIT = 150


def property_value(obj, name):
    return (getattr(obj, 'proplist', None) or {}).get(name) or ''


@dataclass(frozen=True)
class Target:
    kind: str
    index: int
    identity: str


def target_for(kind, obj):
    serial = property_value(obj, 'object.serial')
    return Target(kind, obj.index, serial or str(getattr(obj, 'client', '')) + '\0' + obj.name)


@dataclass(frozen=True)
class Choice:
    name: str
    description: str
    available: bool = True


@dataclass(frozen=True)
class Endpoint:
    target: Target
    name: str
    description: str
    icon: str
    volumes: tuple
    channels: tuple
    muted: bool
    active: bool
    ports: tuple = ()
    port: str = ''
    card: int = INVALID_INDEX
    rate: int = 0

    @property
    def stereo(self):
        return 'front-left' in self.channels and 'front-right' in self.channels


@dataclass(frozen=True)
class Stream:
    target: Target
    application: str
    group: str
    name: str
    icon: str
    device: int
    volumes: tuple
    muted: bool
    active: bool

    @property
    def direction(self):
        return DIRECTIONS[self.target.kind]


@dataclass(frozen=True)
class Card:
    target: Target
    name: str
    profiles: tuple
    profile: str
    bluetooth: bool = False


@dataclass(frozen=True)
class State:
    status: str = 'loading'
    epoch: int = 0
    outputs: tuple = ()
    inputs: tuple = ()
    streams: tuple = ()
    cards: tuple = ()
    default_output: str = ''
    default_input: str = ''

    def default(self, direction):
        endpoints, name = (self.outputs, self.default_output) if direction == 'output' else (
            self.inputs, self.default_input)
        return next((endpoint for endpoint in endpoints if endpoint.name == name), None)


def port_choice(port):
    return Choice(port.name, port.description or port.name, port.available != 'no')


def is_monitor(source):
    return getattr(source, 'monitor_of_sink', INVALID_INDEX) not in (INVALID_INDEX, None, -1)


def endpoint_icon(kind, obj):
    device_icon = property_value(obj, 'device.icon_name')
    if device_icon:
        return device_icon
    port = getattr(obj, 'port_active', None)
    if kind == 'source':
        return 'audio-input-microphone-symbolic'
    if port and 'headphone' in port.name:
        return 'audio-headphones-symbolic'
    return 'audio-speakers-symbolic'


def endpoint(kind, device):
    port = getattr(device, 'port_active', None)
    rate = property_value(device, 'audio.rate')
    return Endpoint(target_for(kind, device), device.name, device.description or device.name,
                    endpoint_icon(kind, device), tuple(device.volume.values), tuple(device.channel_list),
                    bool(device.mute), device.state == 'running',
                    tuple(map(port_choice, device.port_list)), port.name if port else '',
                    device.card, int(rate) if rate.isascii() and rate.isdecimal() else 0)


def stream(kind, obj):
    app_id = property_value(obj, 'application.id')
    role = property_value(obj, 'media.role')
    if (app_id == INTERNAL_METER or role in TECHNICAL_ROLES or obj.name in ('peak detect', 'Hyprixe speaker test')
            or getattr(obj, 'client', INVALID_INDEX) == INVALID_INDEX):
        return None
    app = property_value(obj, 'application.name')
    binary = property_value(obj, 'application.process.binary')
    name = property_value(obj, 'media.name') or obj.name
    group = app_id or (app + '\0' + binary if app or binary else f'{kind}:{obj.client}')
    icon = (property_value(obj, 'application.icon_name') or property_value(obj, 'media.icon_name')
            or 'applications-multimedia-symbolic')
    return Stream(target_for(kind, obj), app or binary or name, group, name, icon,
                  obj.sink if kind == 'sink_input' else obj.source, tuple(obj.volume.values),
                  bool(obj.mute), not obj.corked)


def card_entry(card):
    name = property_value(card, 'device.description') or property_value(card, 'device.nick') or card.name
    profiles = tuple(Choice(p.name, p.description or p.name, bool(p.available)) for p in card.profile_list)
    bluetooth = (property_value(card, 'device.bus') == 'bluetooth' or card.name.startswith('bluez_card.'))
    return Card(target_for('card', card), name, profiles, getattr(card.profile_active, 'name', ''), bluetooth)


def snapshot(pulse, epoch):
    info = pulse.server_info()
    outputs = (endpoint('sink', obj) for obj in pulse.sink_list())
    inputs = (endpoint('source', obj) for obj in pulse.source_list() if not is_monitor(obj))
    streams = [stream('sink_input', obj) for obj in pulse.sink_input_list()]
    streams.extend(stream('source_output', obj) for obj in pulse.source_output_list())
    cards = map(card_entry, pulse.card_list())
    return State('ready', epoch,
                 tuple(sorted(outputs, key=lambda item: item.description.casefold())),
                 tuple(sorted(inputs, key=lambda item: item.description.casefold())),
                 tuple(sorted(filter(None, streams), key=lambda item: (
                     item.application.casefold(), item.target.kind, item.target.index))),
                 tuple(sorted(cards, key=lambda item: item.name.casefold())),
                 info.default_sink_name or '', info.default_source_name or '')


def limit_for(amplified):
    return AMPLIFIED_LIMIT if amplified else NORMAL_LIMIT


def volume_percent(values):
    return round(max(values, default=0.0) * 100)


def scaled_volume(values, percent, amplified):
    if not values or not math.isfinite(percent):
        raise ValueError('volume')
    peak = max(values)
    result = min(limit_for(amplified), max(0, percent)) / 100
    return [result * v / peak if peak else result for v in values]


def stereo_balance(values, channels):
    if 'front-left' not in channels or 'front-right' not in channels or len(values) != len(channels):
        return None
    left = values[channels.index('front-left')]
    right = values[channels.index('front-right')]
    return (right - left) / max(left, right) if max(left, right) else 0


def balanced_volume(values, channels, position, amplified):
    # Other channels keep their levels. Balance is offered only for stereo maps.
    if len(channels) != 2 or stereo_balance(values, channels) is None or not math.isfinite(position):
        raise ValueError('balance')
    peak = min(max(values), limit_for(amplified) / 100)
    position = min(1.0, max(-1.0, position))
    factors = {'front-left': 1 - max(0, position), 'front-right': 1 + min(0, position)}
    return [peak * factors[channel] for channel in channels]
