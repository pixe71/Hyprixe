# Display projection

Press **Super + P** or run `hyprixe-display` from the Hyprland session.
Use the arrow keys and Enter, or click a row. Escape closes the menu.
The menu marks the detected mode as **Active**. An arrangement that combines
mirroring and extension may have no active preset.

| Mode | Result |
| --- | --- |
| **PC screen only** | Keep the built-in panel on and disable the other displays. On a desktop, pick the display to keep. |
| **Duplicate** | Use Hyprland mirroring between the built-in panel and a chosen external display. On a desktop, choose a source and a destination. Other displays are disabled. |
| **Extend** | Enable all connected displays. Keep independent, non-overlapping positions and place new displays to their right. |
| **Second screen only** | Enable and verify the chosen external display before disabling the other displays. |

Hyprixe opens a display picker when several connected outputs can fill a role.
It distinguishes built-in panels by the reported connector type, including
eDP, LVDS, DSI and DPI. A single external display can be the only screen in
either single-display preset on a desktop. With no prior selection, the menu
labels that arrangement **Second screen only**.

## Duplicate resolution and scaling

Hyprixe compares advertised pixel resolutions after rotation. It chooses
the largest common resolution with the source's aspect ratio when possible.
Each display uses one of its own advertised refresh rates, preferring the
rate closest to its independent setting. A 59.94 Hz display can mirror a
60 Hz display.

When EDID physical dimensions agree with advertised modes, Hyprixe uses them
to avoid a timing that could make the monitor stretch the image. If no suitable
resolution is shared, Hyprixe keeps the source timing and prefers the largest
destination mode with the same aspect ratio and a suitable panel shape.
With different known panel ratios, the destination keeps or selects a mode
that fits its own panel. Hyprland centers a uniformly scaled copy of the
source in the destination, which can leave bands and soften the image. For
example, a 16:10 source on a 16:9 destination may have side bands. The
destination can still apply its own scaling when EDID dimensions are absent
or inaccurate. [Hyprland monitor modes](https://wiki.hypr.land/configuring/core/monitors/modes/#mirrored-displays)

The source's scale determines the logical desktop size. The destination's
scale does not change the mirror fit, which uses physical output pixels.
Hyprixe keeps each scale when it yields whole logical pixels at the selected
resolution and uses 1× when a new resolution makes the previous scale
incompatible. Switching out of Duplicate restores both displays' independent
timings and scales as they are re-enabled. The running helper keeps that
snapshot. Extend also accounts for rotation and remembers independent positions.

## Confirmation and recovery

The helper reads a fresh monitor snapshot before each change and verifies
the result through Hyprland. Select **Keep changes** within 15 seconds.
The confirmation shows the remaining seconds and a shrinking progress bar
in the same window. Both follow the worker's restoration deadline.
Escape, closing or losing the prompt, a timeout or an IPC failure restores
the previous configuration. The user service owns the timer independently
of Rofi. Open requests share one service per compositor.

After a Debian redeploy or a NixOS activation, the next **Super + P** or
`hyprixe-display` checks the worker's program fingerprint. A changed
program replaces that compositor's worker through systemd. The old worker
cancels any pending preview before it exits, and its replacement can finish
an interrupted rollback from the snapshot in the user's runtime directory.
The same snapshot also preserves confirmed layouts and their independent
timings across worker updates. A worker from before runtime snapshots held
its saved timings only in memory. In that case, reloading Hyprland restores
the configured host rules.

If displays are added or removed after confirmation, Hyprixe releases the
temporary rules and reloads the configured Hyprland rules. If the sole
external output disappears and no display remains usable, the helper
tries to bring back a connected output, preferring the built-in panel.
During a preview, Hyprixe restores surviving displays from the snapshot
where possible.

The changes use the Lua monitor API from Hyprland 0.55.2 onward. The pinned
NixOS package uses 0.55.4.
They live in the current compositor session. Reload the compositor
configuration with `hyprctl reload` to return to the host rules.
Monitor rules supplied by another output manager can take precedence
over the preview. In that case the verification can reject the change.
Workspaces may move when Hyprland disables an output.

## Test on a physical machine

1. Deploy the updated [Debian profile](Installation.md) or activate the
   updated [NixOS profile](../../profiles/nixos/README.md), then start the
   Hyprland session. Open the menu with both **Super + P** and
   `hyprixe-display`. Check the icons, the active marker and mouse navigation.
2. Connect an external display and run `hyprctl -j monitors all`.
   Try all four modes. Compare enabled outputs, positions, refresh rates,
   scale and transform against the JSON. Repeat Extend with a rotated or
   scaled display and Duplicate with two different aspect ratios.
3. During a preview, wait 15 seconds without confirming, then repeat
   with Escape. Check that the preceding layout returns both times.
4. Confirm **Second screen only**, then unplug that screen. Verify that
   the built-in panel or another connected display comes back. With
   three displays, verify that the expected output picker appears.
   Repeat the unplug test in Duplicate and compare the surviving screen's
   resolution, refresh rate and scale with its values before Duplicate.
5. Apply a wallpaper that generates a different Wallust palette and
   reopen the menu. Repeat in static mode with `hyprixe-theme disable`
   and restore your previous theme mode afterwards.

Virtual outputs can exercise IPC, layout transitions and the Rofi surface.
A physical run is needed to validate DRM timing changes, real connector
events, dock behaviour and the displayed image on a mixed-resolution mirror.

Run `python3 tests/display_worker_smoke.py` from a Linux session with an active
systemd user manager to exercise an update at the same install path. Add
`--nix "$(command -v nix)"` to exercise two immutable Nix store paths. This test
uses simulated displays and an isolated transient service.
