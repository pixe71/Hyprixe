# Bluetooth

Click the Bluetooth icon in Waybar, press **SUPER + B** or run
`hyprixe-bluetooth` from the graphical session. The panel opens one window
per session. Under Hyprland, it opens near the bar on the display where the
pointer is located. Use **Tab** and **Enter** to navigate and **Escape** to
cancel a request, return to the device list or close the panel.

## Using the panel

1. Select an adapter and turn on Bluetooth. You can configure discoverability
   and incoming pairing requests independently.
2. Click **Search for devices**. Discovery runs for twenty seconds and can be
   stopped early. The list updates as BlueZ reports changes.
3. Open a device's details to pair, connect, disconnect, trust or remove it.
   The panel asks for confirmation before removing a pairing. Pairing leaves
   the device's trust status unchanged.

The panel shows the device's MAC address, type, status, services, battery
level and signal strength when BlueZ supplies those values. Unknown services
are shown by UUID. The adapter may stop being discoverable when the timeout
configured by BlueZ expires.

## Pairing and permissions

Check that the numeric passkey matches on both devices before confirming.
Depending on the device, Hyprixe may ask for a PIN or passkey, display a code
to enter on the device, or ask you to authorize pairing or access to a service.
Hyprixe-managed requests expire after at most 45 seconds. BlueZ can cancel
them sooner.

Hyprixe registers its agent for the duration of a pairing or connection
operation. If no default agent is set, BlueZ can temporarily use the first
registered agent. The Hyprixe agent rejects requests unrelated to the
operation the user started. Discovery uses a dedicated session. Switching
adapters, stopping discovery or closing the panel releases only that session.
Closing the panel also unregisters the agent. The panel resynchronizes when
BlueZ restarts or an adapter disappears.

The panel runs as the user who owns the graphical session. On Debian, BlueZ
is a profile dependency. On NixOS, the host controls service activation
through `hardware.bluetooth.enable`. If the service is unavailable, an adapter
is blocked or permissions are insufficient, the panel shows the status
reported by the system.

## Audio

The services advertised by a headset, headphones or a speaker identify
profiles such as A2DP, HFP and HSP. The available profiles and the active
profile depend on the audio device that PipeWire creates and WirePlumber
manages. An integration could look up that device by its Bluetooth address,
read the PipeWire parameters `EnumProfile` and `Profile`, then apply the index
the user selects. `wpctl set-profile` already accepts a PipeWire device ID
and a profile index. Select the active profile in the session's audio controls.
[Managing profiles in WirePlumber](https://pipewire.pages.freedesktop.org/wireplumber/man/wpctl.html)
