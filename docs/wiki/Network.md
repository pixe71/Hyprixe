# Network

Click the network icon in Waybar, press **SUPER + N** or run
`hyprixe-network`. The panel opens one window per graphical session. With
layer-shell, it opens below the bar on the display where the pointer is
located. Use **Tab**, the arrow keys and **Enter** to navigate. Press
**Escape** to close the panel.

- The **Wi-Fi** switch controls the radio through NetworkManager. If you have
  several adapters, use the selector to choose the interface for scanning and
  connecting. The refresh button starts a new scan.
- The list groups access points that advertise the same SSID and security
  type. It shows the strongest signal in each group and prefers a compatible
  access point when a matching profile exists. The active network appears
  above the list.
- Select a network to join it. For a hidden network, also enter its SSID and
  security type. The password field is masked by default. The panel reuses
  existing profiles, and NetworkManager supplies their secrets.
- Use **Saved** to view, reactivate or forget a Wi-Fi profile. NetworkManager
  manages automatic reconnection according to each profile. Select
  **Save for future connections** to retain a new profile after a successful
  connection. If authentication fails with an existing personal Wi-Fi profile,
  **Try again** lets you make a temporary connection attempt with a different
  password.
- **Details** shows each interface's state, IPv4 and IPv6 addresses, MAC
  address and, where applicable, Wi-Fi signal strength or Ethernet link status.

## Editing an IP profile

In **Details**, click **Edit** next to a Wi-Fi or Ethernet interface managed
by NetworkManager. If several profiles are available, select one. The editor
shows the saved settings. **Details** shows the addresses currently in use.

- **IPv4** supports DHCP and manual addressing. In manual mode, enter the
  address, a CIDR prefix length or dotted-decimal subnet mask, and the gateway
  if needed. The panel shows the equivalent mask or prefix length.
- In automatic mode, you can enter custom DNS servers while continuing to use
  DHCP. **Ignore automatic DNS** uses only the servers you specify for that
  address family. Leave it unchecked to use the custom servers alongside the
  ones supplied by the network.
- **IPv6** supports automatic, manual and disabled modes. In manual mode,
  enter the address, prefix length, gateway and DNS servers as required by the
  network. The profile keeps its secondary addresses if you stay in manual mode.
- **Connect automatically** controls whether the profile is used for automatic
  connections. **Cancel** exits the editor and discards your entries.

For an active profile, **Apply** tests the IP changes on its interface.
Select **Keep changes** within the 30 seconds shown to save them. Selecting
**Restore**, closing the window or letting the timer expire reverts the
preview. NetworkManager owns the checkpoint and rolls back the changes even
if the panel has exited. The countdown also works on an isolated local
network and does not check internet access. Changes to autoconnect alone
and edits to inactive profiles are saved immediately.

The operation may require Polkit authorization. The editor is available for
persistent NetworkManager profiles. To test a profile active on multiple
interfaces, use the NetworkManager tools appropriate for that configuration.

## Backend and installation

The panel uses libnm and follows NetworkManager and Polkit permissions.
NetworkManager receives passwords over D-Bus and manages their storage.
You can add open, WPA/WPA2 Personal, WPA3 Personal and OWE networks from
the panel. For WEP or 802.1X, use an existing profile configured in
NetworkManager. Profiles that delegate storage of their secrets to a
keyring use the session's secret agent.

On Debian, installing the profile provides NetworkManager and the
`gir1.2-nm-1.0` library. The Fedora preview uses the
`NetworkManager-libnm` and `NetworkManager-wifi` RPMs alongside
NetworkManager. On NixOS, the Home Manager profile provides the graphical
client and libnm. The host chooses its network manager and can set
`networking.networkmanager.enable` as appropriate. The panel shows
a status message if NetworkManager is unavailable or no Wi-Fi adapter
is present. Interfaces managed by another service remain under its control.

The panel reloads Wallust colours while the window is open. It falls back to
the Frosted Glass palette when dynamic theming is disabled or unavailable.

From the repository, `python3 -B -m unittest discover -s tests -p test_network.py`
runs the model and backend tests. In a Wayland session,
`python3 -B tests/network_gui_smoke.py` tests the GTK panel with simulated
networks without changing the machine's connections.
