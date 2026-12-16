# Power

The Debian and NixOS profiles include `hyprixe-power`. Click the **battery**
module in Waybar, press **SUPER + Y**, or run the command. The shortcut
and command also work on desktops without a battery. Press **Escape** to
close the panel. Reopening it brings the existing window forward.

![Hyprixe power panel showing a system battery and a 75–80% charge preset](../screenshots/power-overview.png)

## Power profiles

Choose **Power Saver**, **Balanced**, or **Performance** when the current
power profile provider offers it. The panel reads the active profile and
any performance restrictions from the provider. It uses the modern and
legacy Power Profiles Daemon D-Bus interfaces, which compatible services
can also provide. The panel watches the running providers. Conflicting
providers make profile selection read-only.

## Battery status

The panel reacts to UPower events for charger changes, battery additions
and removals, updated runtime estimates and service restarts. On systems
with several batteries, choose **All batteries** for UPower's aggregate
reading or select an individual battery for its details and protection
settings. Peripheral batteries are excluded.

Expand **Battery details** to inspect stored energy, full-charge and
design capacity, health, cycle count, chemistry, manufacturer, model and
temperature. Estimates, power draw and other readings depend on the
hardware and the fields supplied by UPower. A dash indicates missing
data. The panel highlights low and critical warnings reported by UPower.

![Battery details displayed in the Hyprixe power panel](../screenshots/power-details.png)

## Charge limits

- **UPower** advertises whether the battery supports a charge limit. It
  provides read-only start and end values and a Polkit-controlled method
  to enable or disable its configured preset. The panel offers **Limit
  to 80%** when the reported end threshold is 80%. Some firmware supplies
  its own limit. Disabling the preset returns threshold control to
  UPower and the firmware.
- **TLP** can apply custom start and end thresholds for batteries
  exposing both kernel threshold attributes. The panel recognizes the
  device by its UPower native path and supports TLP battery names such
  as `BAT0` and `BAT1`. Changes use the host's installed `tlp setcharge`
  command through Polkit with `pkexec`. An active UPower limit on the
  same battery disables the TLP controls. **Restore configured limits**
  reapplies the values defined by the host. The 80% shortcut preserves
  a start threshold under 80% and uses 75% when the current start
  threshold would be too high.

An eligible ThinkPad needs the kernel driver and firmware to expose its
threshold capabilities. Other machines can expose a preset, both
thresholds, or neither. TLP limits may persist in firmware until the
host reapplies its own settings. The panel opens a system authentication
dialog when required by the host and reports denied requests.

## Idle, lid and automatic policies

**System power actions** shows the idle and lid actions declared by
systemd-logind, including the values for AC and docked use when
available. Inhibitors can affect which action is taken. Hypridle
owns display blanking and the session's idle lock. The installed power
profile provider controls any automatic AC and battery policies. Hyprixe
shows battery warnings in the panel and keeps the existing system
critical-power and notification policies.

## Dependencies and troubleshooting

The client uses the GTK 3, PyGObject, Gio and GTK Layer Shell dependencies
already shared by the Hyprixe desktop panels. A session D-Bus connection
provides a single instance. GTK window placement is available when the
compositor lacks layer shell support.

- **Debian** provides UPower through the optional `upower` package.
  The host selects its profile provider and Polkit agent.
- **NixOS** deploys the panel with Home Manager. The host can enable
  `services.upower.enable` and select its own power profile provider and
  battery policy. The panel reads the running services and applies
  explicit user requests through their authorized interfaces.

For an unavailable battery service, check the host's UPower status.
For a missing profile, check which power profiles the provider offers.
For a denied change, check the session's Polkit agent and authorization
policy. A battery with an unavailable control can still report
information and estimates.

The screenshots show the running GTK panel with test battery data.
