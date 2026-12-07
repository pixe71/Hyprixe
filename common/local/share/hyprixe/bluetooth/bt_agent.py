"""BlueZ Agent1 requests scoped to a user-initiated operation."""

from dataclasses import dataclass
import re


AGENT = 'org.bluez.Agent1'
MANAGER = 'org.bluez.AgentManager1'
AGENT_PATH = '/org/hyprixe/Bluetooth/Agent'
XML = """
<node><interface name="org.bluez.Agent1">
  <method name="Release"/>
  <method name="Cancel"/>
  <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
  <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
  <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
  <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
  <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
  <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>
"""

KINDS = {
    'RequestPinCode': 'pin', 'RequestPasskey': 'passkey',
    'DisplayPinCode': 'display', 'DisplayPasskey': 'display',
    'RequestConfirmation': 'confirm', 'RequestAuthorization': 'authorize',
    'AuthorizeService': 'service',
}


@dataclass(frozen=True)
class Prompt:
    kind: str
    path: str
    code: str = ''
    entered: int | None = None
    service: str = ''


def valid_answer(kind, text):
    if kind == 'pin':
        return 1 <= len(text.encode('utf-8')) <= 16 and text.isprintable()
    if kind == 'passkey':
        return re.fullmatch(r'[0-9]{1,6}', text) is not None
    return True


class PairingAgent:
    def __init__(self, Gio, GLib, context, show, expired, released, timeout=45):
        self.GLib = GLib
        self.context, self.show, self.expired, self.released = context, show, expired, released
        self.timeout = timeout
        self.info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.prompt = self.invocation = None
        self.timer = 0

    def export(self, connection):
        return connection.register_object(AGENT_PATH, self.info.interfaces[0], self.dispatch, None, None)

    def dispatch(self, _conn, sender, _path, _interface, method, parameters, invocation):
        owner, active = self.context()
        if not owner or sender != owner:
            invocation.return_dbus_error('org.bluez.Error.Rejected', 'Unexpected caller')
            return
        if method in ('Release', 'Cancel'):
            self.dismiss()
            invocation.return_value(None)
            if method == 'Release':
                self.released()
            return
        path, *values = parameters.unpack()
        if path != active or (self.invocation is not None):
            invocation.return_dbus_error('org.bluez.Error.Rejected', 'No matching user request')
            return
        kind = KINDS[method]
        code = str(values[0]) if method == 'DisplayPinCode' else (
            f'{values[0]:06d}' if method in ('DisplayPasskey', 'RequestConfirmation') else '')
        repeated = self.prompt is not None and self.prompt.kind == kind == 'display'
        if not repeated:
            self.dismiss()
            self.timer = self.GLib.timeout_add_seconds(self.timeout, self.expire)
        self.prompt = Prompt(kind, path, code, values[1] if method == 'DisplayPasskey' else None,
                             values[0] if kind == 'service' else '')
        if kind == 'display':
            # BlueZ requires an immediate acknowledgement of display-only requests.
            invocation.return_value(None)
        else:
            self.invocation = invocation
        self.show(self.prompt)

    def answer(self, accepted, text=''):
        if self.invocation is None or self.prompt is None:
            return False
        kind = self.prompt.kind
        if accepted and not valid_answer(kind, text):
            return False
        invocation, self.invocation = self.invocation, None
        if accepted:
            reply = {'pin': lambda: self.GLib.Variant('(s)', (text,)),
                     'passkey': lambda: self.GLib.Variant('(u)', (int(text),))}
            invocation.return_value(reply[kind]() if kind in reply else None)
        else:
            invocation.return_dbus_error('org.bluez.Error.Rejected', 'User declined the request')
        self.dismiss()
        return True

    def dismiss(self):
        if self.timer:
            self.GLib.source_remove(self.timer)
            self.timer = 0
        if self.invocation is not None:
            self.invocation.return_dbus_error('org.bluez.Error.Canceled', 'Request canceled')
            self.invocation = None
        if self.prompt is not None:
            self.prompt = None
            self.show(None)

    def expire(self):
        self.timer = 0
        self.dismiss()
        self.expired()
        return False
