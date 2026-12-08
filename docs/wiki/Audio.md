# Audio

Click the volume icon in Waybar, press **SUPER + A**, or run `hyprixe-audio`
from the graphical session. The panel reuses its window on the current
graphical display. Under Hyprland, it opens near Waybar on the monitor under
the pointer. Use **Tab** to move between controls, the arrow keys to adjust
sliders, and **Escape** to close the panel.

| Output | Input |
| --- | --- |
| ![Default output and volume controls](../screenshots/audio-output.png) | ![Default microphone and level meter](../screenshots/audio-input.png) |

| Applications | Devices |
| --- | --- |
| ![Playback and recording mixer](../screenshots/audio-applications.png) | ![Device controls and active Bluetooth profile](../screenshots/audio-devices.png) |

The screenshots show the GTK panel with example devices and application
streams.

## Controls

| Tab | Controls |
| --- | --- |
| **Output** | Select the default speakers or headphones, adjust the output volume, and mute or unmute it. |
| **Input** | Select the default microphone, adjust its gain and mute state, and see applications recording from it. Enable **Show microphone level** to check the input signal. |
| **Applications** | Adjust volume, mute or route playback and recording by application. Expand **Individual streams** when an application has multiple streams. |
| **Devices** | Adjust each device independently, select a port or hardware profile, and check its status. Stereo outputs offer left and right test tones and a balance control. |

The panel follows changes made by Waybar, multimedia keys and other audio
clients. Scrolling over the Waybar icon adjusts the default output. The
volume keys adjust it in 5% steps, with volume up capped at 100%. The
output and microphone mute keys toggle the corresponding default device.
Hyprixe shows the resulting value in the volume notification.

Enable **Allow volume above 100% (up to 150%)** in **Devices** to raise the
panel's volume limit. This permission lasts until the panel closes. The
audio server controls any persistence of volume changes. Amplifying a
signal can cause clipping or distortion.

## Bluetooth audio

Pair and connect the device in the [Bluetooth panel](Bluetooth.md). In
**Devices**, select the headset under **Audio hardware** and choose one of
the profiles offered by the audio server. Where WirePlumber exposes codec
variants as profiles, the picker shows them as well. Hyprixe only changes
the profile when you select one.

A2DP commonly provides higher-quality playback. HFP and HSP commonly
provide a microphone and playback at lower audio quality. The available
combinations depend on the device, codec and host configuration. A profile
change can recreate the playback and capture devices. If a call is still
using another microphone, check its recording route in **Applications**.

## Dependencies and architecture

The panel runs as the graphical session user. The shared GTK 3 UI and audio
client live in `common/`. Debian 13 installs `python3-pulsectl` alongside
the existing GTK, PipeWire and WirePlumber dependencies. The NixOS wrapper
includes the Python and native libraries and uses the audio services enabled
by the host. Both profiles use gtk-layer-shell and the shared Wallust
palette reader with its built-in fallback. Changes go through the running
audio services, which control session policy and persistence.

| Interface evaluated | Result |
| --- | --- |
| Native PipeWire API | Exposes the graph and SPA parameters. A client would also need to track object permissions and implement more session-control operations. |
| Native WirePlumber API and `wpctl` | Suitable for the existing multimedia-key actions. The pinned releases lack some newer inspection commands and `wpctl` alone does not provide the required stream mixer. |
| PipeWire's PulseAudio interface | Provides structured device, port, profile and stream controls through libpulse, with subscriptions for changes. This is the panel backend. |

Debian 13 uses PipeWire 1.4.2 and WirePlumber 0.5.8. The NixOS profile
currently pins PipeWire 1.6.6 and WirePlumber 0.5.14. Both provide pulsectl
24.12.0. A background client receives libpulse events, sends asynchronous
requests from GTK and reconnects when the server restarts. WirePlumber
retains the session's routing and device policy.
[PipeWire PulseAudio protocol](https://docs.pipewire.org/page_module_protocol_pulse.html)
[libpulse introspection API](https://www.freedesktop.org/software/pulseaudio/doxygen/introspect.html)
[WirePlumber releases](https://pipewire.pages.freedesktop.org/wireplumber/resources/releases.html#wireplumber-0-5-19)

The microphone level uses libpulse's peak-detection mode and receives only
numeric peak magnitudes. It runs only when enabled on the **Input** tab
and stops when you leave the tab, mute or change the microphone, or close
the panel. Hyprixe uses each peak only to update the indicator.

## Troubleshooting

- **Audio service unavailable.** Check the graphical user's services with
  `systemctl --user status pipewire pipewire-pulse wireplumber`. On NixOS,
  check the host's PipeWire, PulseAudio compatibility and WirePlumber options.
  The panel reconnects after the service returns.
- **A device is missing.** Reconnect it or select another profile under
  **Devices**. For a Bluetooth device, verify its connection in the
  [Bluetooth panel](Bluetooth.md). The panel lists the endpoints, ports and
  profiles made available by the audio server.
- **An application or stream is missing.** Start playback or recording. Some
  clients create streams only when they use audio, and Hyprixe filters
  internal streams. The server may reject a move of a particular stream.
- **There is no balance or port control.** The balance slider requires a
  two-channel device with separate left and right channels. Port controls
  appear when the audio server reports selectable ports.

## Validation

Run the model and backend tests from the repository root.

```bash
python3 -B -m unittest discover -s tests -p test_audio.py
python3 -B scripts/i18n.py check
```

Run the following command as a regular user with PipeWire, WirePlumber,
`pactl` and `pacat` installed. It starts isolated audio services and creates
virtual outputs and inputs for routing, level detection and restart tests.

```bash
dbus-run-session -- python3 -B tests/audio_pipewire_smoke.py
```

For the GTK layout check, use a Wayland session with layer-shell support,
`grim` and the target locale installed. Choose `en`, `fr`, `es` or `de` for
the final argument. The checker displays simulated audio devices in the
real panel and writes captures to the specified validation directory.

```bash
LC_ALL=en_US.UTF-8 LANGUAGE=de_DE python3 -B tests/audio_gui_smoke.py .validation/audio/de_DE de
```

Physical speakers, microphones, Bluetooth profiles and codecs, hot-plug
behavior on hardware and positioning on multiple physical displays require
testing in a desktop session. On a target machine, open the panel from the
keyboard and Waybar, change the output and microphone, play both speaker
test tones, move an active stream and switch a Bluetooth headset profile.
Compare the values in the panel, Waybar and the volume notification.
