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

Hyprixe keeps the displays' available timings separate. In Duplicate it
prefers a timing with the source's aspect ratio when the destination offers
one at its current scale. Otherwise Hyprland's native mirror renderer
handles the differing geometries. Extend takes rotation and scale into
account and remembers independent positions while the helper is active.

## Confirmation and recovery

The helper reads a fresh monitor snapshot before each change and verifies
the result through Hyprland. Select **Keep changes** within 15 seconds.
Escape, closing or losing the prompt, a timeout or an IPC failure restores
the previous configuration. The user service owns the timer independently
of Rofi. Open requests share one service per compositor.

If displays are added or removed after confirmation, Hyprixe releases the
temporary rules and reloads the configured Hyprland rules. If the sole
external output disappears and no display remains usable, the helper
tries to bring back a connected output, preferring the built-in panel.
During a preview, Hyprixe restores surviving displays from the snapshot
where possible.

The changes use the Lua monitor API available on Hyprland 0.55.2 and 0.56.2.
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
5. Apply a wallpaper that generates a different Wallust palette and
   reopen the menu. Repeat in static mode with `hyprixe-theme disable`
   and restore your previous theme mode afterwards.

Virtual outputs can exercise IPC, layout transitions and the Rofi surface.
A physical run is needed to validate DRM timing changes, real connector
events, dock behaviour and the displayed image on a mixed-resolution mirror.
