# Calendar

Click the **date** in Waybar or run `hyprixe-calendar` to open the calendar
on Debian and NixOS. The date module opens a monthly panel in place of
the calendar tooltip. The separate Waybar time module still works as before.

The panel shows the current local time and date. The inner arrows move by
one month and the outer arrows by one year. **Today** returns to the
current date, highlighted in the grid. Days in adjoining months are
dimmed. Use **Tab** to move between controls, **Enter** to activate a
button and **Escape** to close the panel. Opening the command again
brings the existing calendar forward.

## Placement and theme

On Hyprland, clicking the date opens the layer-shell panel below Waybar
on the pointer's output. Placement and sizing use logical pixels for
scaled displays. On short outputs the panel scrolls. Without layer shell,
placement follows the window manager. Colours follow the active Wallust
palette and fall back to Frosted Glass when that palette is unavailable.

## Language and regional formats

The controls use Hyprixe's English, French, Spanish or German
translations. The clock, date order, month and weekday names, and first
day of the week follow the system's `LC_TIME` settings. For example, a
session with `en_US.UTF-8` starts the week on Sunday, while
`en_GB.UTF-8` starts it on Monday. The corresponding system locale needs
to be installed.

## Screenshots

| English | French |
| --- | --- |
| ![Calendar in English](../screenshots/calendar-en.png) | ![Calendar in French](../screenshots/calendar-fr.png) |

| Spanish | German |
| --- | --- |
| ![Calendar in Spanish](../screenshots/calendar-es.png) | ![Calendar in German](../screenshots/calendar-de.png) |
