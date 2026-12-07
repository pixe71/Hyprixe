"""Palette, placement and session identity for Hyprixe GTK panels."""

import hashlib
import json
import os
from pathlib import Path
import re


DEFAULT_COLOURS = {
    'background': '#122434', 'surface': '#284d5b', 'surface_alt': '#345461',
    'foreground': '#e6f1f4', 'foreground_muted': '#cbe2e8', 'accent': '#7ed6ff',
    'border': '#4d7a8a', 'error': '#ff6b81', 'selection': '#457081',
}


def application_id(environ, application='Network'):
    runtime = environ.get('XDG_RUNTIME_DIR', '')
    wayland = environ.get('WAYLAND_DISPLAY')
    display = os.path.join(runtime, wayland) if wayland else environ.get('DISPLAY', '')
    seat = '\0'.join((runtime, display))
    digest = hashlib.sha256(os.fsencode(seat)).hexdigest()[:16]
    return f'org.hyprixe.{application}.Session{digest}'


def palette(environ, home):
    cache = Path(environ.get('XDG_CACHE_HOME') or home / '.cache')
    data = Path(environ.get('XDG_DATA_HOME') or home / '.local/share')
    for path in (cache / 'hyprixe/theme/current/palette.json',
                 data / 'hyprixe/theme/defaults/frosted-glass.json'):
        try:
            values = json.loads(path.read_text(encoding='utf-8'))
            colours = {role: values[role] for role in DEFAULT_COLOURS}
            if all(re.fullmatch(r'#[0-9a-fA-F]{6}', value) for value in colours.values()):
                return colours
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return DEFAULT_COLOURS


def placement(monitors, x, y, width=400):
    """Pick the pointer's output and a right margin below that output's top bar."""
    for monitor, bounds in monitors:
        if bounds.x <= x < bounds.x + bounds.width and bounds.y <= y < bounds.y + bounds.height:
            right = bounds.width - (x - bounds.x) - width // 2 if y - bounds.y < 65 else 85
            return monitor, max(10, min(right, bounds.width - width - 10))
    return None, 10


def css(colours, identity='hyprixe-network', panel_id='network-panel'):
    return '''
    window.{identity} {{ background: transparent; }}
    #{panel_id} {{
      color: {foreground};
      background: alpha({background}, 0.94);
      border: 1px solid alpha({border}, 0.85);
      border-radius: 17px;
      padding: 14px;
      font-size: 13px;
    }}
    #{panel_id} label {{ color: {foreground}; }}
    #{panel_id} image {{ color: {foreground}; -gtk-icon-style: symbolic; }}
    #{panel_id} .muted {{ color: {foreground_muted}; font-size: 0.91em; }}
    #{panel_id} .accent {{ color: {accent}; }}
    #{panel_id} .signal-stem {{ background: alpha({accent}, 0.25); border-radius: 1px; }}
    #{panel_id} .signal-stem.on {{ background: {accent}; }}
    #{panel_id} .error {{ color: {error}; }}
    #{panel_id} .title {{ font-size: 1.28em; font-weight: bold; }}
    #{panel_id} .section {{ font-size: 0.94em; font-weight: bold; }}
    #{panel_id} .card {{ background: alpha({surface}, 0.62); padding: 9px; border-radius: 11px; }}
    #{panel_id} list, #{panel_id} viewport, #{panel_id} scrolledwindow {{ background: transparent; }}
    #{panel_id} row {{ padding: 7px 8px; border-radius: 9px; }}
    #{panel_id} row:hover, #{panel_id} row:focus {{ background: {surface_alt}; }}
    #{panel_id} button, #{panel_id} entry, #{panel_id} combobox button {{
      color: {foreground}; background: {surface}; border: 1px solid alpha({border}, 0.60);
      border-radius: 8px; padding: 4px 8px; min-height: 23px; box-shadow: none; text-shadow: none;
    }}
    #{panel_id} button:hover, #{panel_id} button:focus, #{panel_id} entry:focus {{
      background: {surface_alt}; border-color: {accent};
    }}
    #{panel_id} button.primary {{ background: {selection}; }}
    #{panel_id} button:disabled {{ opacity: 0.48; }}
    #{panel_id} checkbutton check {{ color: {foreground}; background: {surface}; border-color: {border}; }}
    #{panel_id} switch {{ background: {surface_alt}; border: 1px solid {border}; border-radius: 99px; }}
    #{panel_id} switch:checked {{ background: {selection}; border-color: {accent}; }}
    #{panel_id} switch slider {{ background: {foreground}; min-width: 16px; min-height: 16px; }}
    #{panel_id} switch:focus {{ outline-color: {accent}; }}
    #{panel_id} progressbar trough, #{panel_id} progressbar progress {{
      min-height: 5px; border: 0; border-radius: 4px; box-shadow: none;
    }}
    #{panel_id} progressbar trough {{ background: {surface_alt}; }}
    #{panel_id} progressbar progress {{ background: {accent}; }}
    '''.format(identity=identity, panel_id=panel_id, **colours).encode()

