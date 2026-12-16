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

Select an individual battery. The panel fills the editable thresholds with
the current hardware values. For example, enter **70%** to start charging and
**85%** to stop, then select **Apply thresholds**. When both values are
available, the start must be lower than the end. The panel reads the values
back after applying them. Firmware can restrict the range or round values.
The native helper attempts to restore the previous settings if a write fails
or the hardware reports a different value.

- **Limit to 80%** sets the end threshold and preserves a start threshold
  below 80%. If the current start is 80% or higher, it uses 75%.
- **Disable charge limit** asks UPower to turn off its preset, uses TLP's
  `fullcharge` operation, or sets the supported native thresholds to a
  99% start and 100% end. Firmware may reject the native values. The native
  action leaves the driver's usual charging hysteresis in effect. Connect
  AC power if the installed TLP version requires it for `fullcharge`.
- **Restore configured limits** is available with TLP and reapplies the
  host's TLP configuration.

The controls depend on the battery, kernel driver and active provider:

| Provider | Available controls |
| --- | --- |
| UPower | Toggle the system preset when supported. The 80% shortcut is shown if the configured preset ends at 80%. |
| TLP | Edit both thresholds on supported batteries through the host's `tlp` command and Polkit. An active UPower preset prevents TLP edits on that battery. |
| Native Linux thresholds | Edit whichever thresholds the driver exposes as writable. TLP must be absent and the UPower preset must be off for the selected battery. |

### Enable native charge threshold editing

The optional native helper authorizes individual requests with Polkit and
writes only the selected battery's kernel threshold attributes. Enable it
only when the host does not already manage those thresholds through a
vendor tool, service, or declarative policy. Changes are immediate.
The firmware may retain them, and host policy can reapply its own values.

On **Debian**, an administrator may install the helper from a trusted Hyprixe
checkout. It uses system Python, `busctl`, UPower and `pkexec` with the
session's Polkit agent.

```bash
sudo install -Dm755 common/local/share/hyprixe/power/power_thresholds.py \
  /usr/local/libexec/hyprixe/hyprixe-charge-thresholds
```

Reinstall that copy when updating Hyprixe. Remove it to withdraw native
editing support.

On **NixOS**, enable the option in the host's system configuration alongside
the Hyprixe NixOS module. Home Manager continues to manage the panel.

```nix
programs.hyprixe.enable = true;
programs.hyprixe.power.nativeChargeThresholds = true;
services.upower.enable = true;
```

Apply the host configuration once to install the helper. Changes made in the
panel then apply at runtime. The option defaults to disabled. The host still
controls Polkit, UPower and any persistent charge policy.

The panel explains when custom controls are unavailable or authentication
is denied. Some batteries expose only an end threshold, a firmware preset,
or battery status. Check the kernel driver's capabilities before expecting
both threshold fields.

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
