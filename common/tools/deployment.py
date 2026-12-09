"""Render and deploy shared files with durable backups and conflict checks."""

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import uuid

from catalogs import compiled
import dolphin_config
from hyprixe_i18n import _
import shell_assets
from source_layout import ROOT, mapped_files, shell_bytes, source_path
from wlogout_checks import validate as validate_wlogout


def locale_payload(data, repo=ROOT):
    root = data / 'hyprixe/locale'
    files = {root / name: ((repo / 'common/locale' / name).read_bytes(), 0o644)
             for name in ('hyprixe_i18n.py', 'surfaces.py')}
    files.update({root / relative: (content, 0o644) for relative, content in compiled()})
    return files


def waybar_service(home, hypr, runtime=None, repo=ROOT):
    local = home / '.local/bin/waybar'
    staged = runtime and (Path(runtime) / 'waybar').is_file()
    waybar = local if staged or local.is_file() else shutil.which('waybar') or '/usr/bin/waybar'
    relative = Path('systemd/user/waybar.service.d/hyprixe.conf')
    text = (repo / 'common/config' / relative).read_text(encoding='utf-8')
    paths = {'@HYPR_CONFIG@': hypr, '@WAYBAR_EXEC@': waybar,
             '@HYPRIXE_I18N_EXEC@': home / '.local/bin/hyprixe-i18n'}
    for token, path in paths.items():
        text = text.replace(token, str(path).replace('%', '%%').replace('\\', '\\\\').replace('"', '\\"'))
    return relative, (text.encode(), 0o644)


def digest(path):
    if path.is_symlink():
        return 'link:' + os.readlink(path)
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if path.exists():
        return 'directory'
    return None


def atomic(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.hyprixe-' + uuid.uuid4().hex)
    try:
        tmp.write_bytes(data)
        tmp.chmod(mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def locations():
    home = Path(os.environ['HOME']).absolute()
    if home.is_symlink() or home.resolve() != home:
        raise ValueError(_('HOME must be an absolute canonical path'))
    roots = {'config': Path(os.environ.get('XDG_CONFIG_HOME', home / '.config')),
             'cache': Path(os.environ.get('XDG_CACHE_HOME', home / '.cache')),
             'data': Path(os.environ.get('XDG_DATA_HOME', home / '.local/share')),
             'state': Path(os.environ.get('XDG_STATE_HOME', home / '.local/state'))}
    for name, path in roots.items():
        if not path.is_absolute() or (name != 'cache' and not path.is_relative_to(home)) or path == home:
            raise ValueError(_('XDG {name} must be an absolute subdirectory of HOME: {path}').format(name=name, path=path))
        # Reject traversal in XDG overrides before normalisation.
        if '..' in path.parts or any(c in str(path) for c in '\n\r\0'):
            raise ValueError(_('Unsupported XDG path: {path}').format(path=path))
    return home, roots


def guard(path, home, parents_only=False):
    if not path.is_absolute() or not path.is_relative_to(home) or path == home or '..' in path.parts:
        raise ValueError(_('Unsafe target: {path}').format(path=path))
    for parent in path.parents:
        if parent == home:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError(_('Parent is a symlink or not a directory: {parent}').format(parent=parent))
    if not parents_only and path.exists() and path.is_dir():
        raise ValueError(_('Expected a file, found a directory: {path}').format(path=path))


def merge_ini(old, updates):
    # Preserve unrelated groups and comments (KConfig uses nested [A][B] groups).
    lines = old.splitlines(keepends=True)
    for group, values in updates.items():
        header = f'[{group}]'
        start = next((i for i, line in enumerate(lines) if line.strip() == header), None)
        if start is None:
            lines.extend(['\n', header + '\n'])
            start = len(lines) - 1
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('[')), len(lines))
        block = lines[start + 1:end]
        trailing = []
        while block and not block[-1].strip():
            trailing.insert(0, block.pop())
        for key, value in values.items():
            block = [line for line in block if line.split('=', 1)[0].strip() != key]
            block.append(f'{key}={value}\n')
        lines[start + 1:end] = block + trailing
    return ''.join(lines)


def payload(roots, profile, runtime=None, dolphin_only=False, *, home, platform,
            repo=ROOT, scheme=dolphin_config.SCHEME_NAME):
    # Environment lookup belongs exclusively to locations(), at the CLI boundary.
    # Every renderer/helper below uses the explicit deployment target.
    home = Path(home)
    cache = roots.get('cache', home / '.cache') / 'hyprixe/theme/current'
    if dolphin_only:
        return dolphin_config.payload(repo, roots, merge_ini)
    for relative in ('configs/Frosted-Glass', 'style.css', 'style/Frosted-Glass.css'):
        source = source_path(repo, '.config/hypr/waybar') / relative
        if not source.is_file():
            raise FileNotFoundError(_('Required Waybar file missing: {source}').format(source=source))
    if not (source_path(repo, '.config/kitty/kitty.conf')).is_file():
        raise FileNotFoundError(_('Required Kitty configuration missing: .config/kitty/kitty.conf'))
    validate_wlogout(source_path(repo, '.config'))
    result = locale_payload(roots['data'], repo)
    destinations = dict(roots, home=home)
    for source, namespace, relative in mapped_files(repo, platform):
        target = destinations[namespace] / relative
        if namespace == 'config' and relative == Path('dolphinrc') and target.exists():
            continue  # Preserve existing personal Dolphin layout.
        if namespace == 'data' and relative == Path('kxmlgui5/dolphin/dolphinui.rc') and target.exists():
            continue
        data = shell_bytes(repo, relative.name, platform) if source.parent == repo / 'common/shell' else source.read_bytes()
        mode = 0o755 if (namespace == 'config' and source.suffix == '.sh') or namespace == 'home' and relative.parent == Path('.local/bin') else 0o644
        result[target] = (data, mode)
    result.update(shell_assets.payload(home, roots['data'], runtime))
    hypr = roots['config'] / 'hypr'
    for name in ('profile.lua', 'profile.env'):
        result[hypr / name] = (source_path(repo, 'profiles/' + profile + '/' + name).read_bytes(), 0o644)
    # Render application paths once; session scripts themselves honour XDG variables.
    for target, (data, mode) in list(result.items()):
        if target.suffix in ('.rasi', '.conf', '.service', '.target', '.css'):
            text = data.decode('utf-8')
            text = text.replace('~/.config/hypr', str(hypr))
            text = text.replace('$HOME/.config/hypr', str(hypr))
            text = text.replace('$HOME/.local/share/hyprixe', str(roots['data'] / 'hyprixe'))
            unit_path = str(hypr).replace('%', '%%').replace('\\', '\\\\').replace('"', '\\"')
            text = text.replace('@HYPR_CONFIG@', unit_path)
            text = text.replace('@HYPRIXE_THEME@', str(cache))
            result[target] = (text.encode(), mode)
    relative, unit = waybar_service(home, hypr, runtime, repo)
    result[roots['config'] / relative] = unit
    # Set directory MIME default while preserving all other associations.
    result[roots['config'] / 'mimeapps.list'] = (b'', 0o644)
    merged = {
        'mimeapps.list': {'Default Applications': {'inode/directory': 'org.kde.dolphin.desktop;'}},
        'hyprland-mimeapps.list': {'Default Applications': {'inode/directory': 'org.kde.dolphin.desktop;'}},
        'kdeglobals': {'General': {'TerminalApplication': 'kitty', 'TerminalService': 'kitty.desktop'}, 'Icons': {'Theme': 'breeze-dark'}, 'KDE': {'widgetStyle': 'kvantum'}},
        'qt6ct/qt6ct.conf': {'Appearance': {'style': 'kvantum', 'icon_theme': 'breeze-dark'}},
    }
    for name, values in merged.items():
        target = roots['config'] / name
        old = target.read_text() if target.is_file() else ''
        result[target] = (merge_ini(old, values).encode(), 0o644)
    # A stale legacy entrypoint may take precedence over Lua. Back it up and remove it.
    result[hypr / 'hyprland.conf'] = (None, None)
    if runtime:
        for name in ('rofi', 'awww', 'awww-daemon', 'waybar', 'wallust'):
            source = Path(runtime) / name
            if source.is_file():
                result[home / '.local/bin' / name] = (source.read_bytes(), 0o755)
    result.update(dolphin_config.payload(repo, roots, merge_ini, default_theme='Frosted-Glass', scheme=scheme))
    # Installation-time validated defaults survive later template corruption.
    sys.path.insert(0, str(repo / 'common/theme'))
    from engine import defaults, render
    resources = repo / 'common/theme'
    for name, text in render(resources, defaults(resources)).items():
        result[roots['data'] / 'hyprixe/theme/fallback' / name] = (text.encode(), 0o644)
    return result


def read_manifest(path):
    data = json.loads((path / 'manifest.json').read_text())
    if data.get('format') != 1 or data.get('id') != path.name:
        raise ValueError(_('Invalid backup manifest: {path}').format(path=path))
    return data


def restore(backup, home, dry=False, rollback=False, save_dolphin_changes=False, *,
            shell_adapter=None, system_theme=None):
    manifest = read_manifest(backup)
    if manifest.get('home') != str(home):
        raise ValueError(_('Backup belongs to a different HOME'))
    if manifest.get('restored'):
        raise ValueError(_('This backup has already been restored'))
    entries = manifest['files']
    conflicts, preserve, selective = [], [], {}
    color = manifest.get('dolphin_color_scheme')
    dolphin_targets = set(manifest.get('dolphin_targets', []))
    for entry in entries:
        p = Path(entry['target'])
        guard(p, home)
        current = digest(p)
        if current not in (entry['after'], entry['before']):
            if color and str(p) == color['path'] and p.is_file() and not p.is_symlink():
                current_color = dolphin_config.read_ini(p).get('UiSettings', 'ColorScheme', fallback=None)
                if current_color not in (color['before'], color['after']):
                    conflicts.append(str(p) + ' (ColorScheme changed)')
                else:
                    text = dolphin_config.remove_key(p.read_text(), 'UiSettings', 'ColorScheme')
                    if color['before'] is not None:
                        text = merge_ini(text, {'UiSettings': {'ColorScheme': color['before']}})
                    selective[p] = text.encode()
            elif save_dolphin_changes and str(p) in dolphin_targets and current != 'directory':
                preserve.append(p)
            else:
                conflicts.append(str(p))
        saved = entry.get('backup')
        if saved is not None:
            source = backup / 'files' / saved
            if Path(saved).name != saved or saved in ('.', '..') or digest(source) != entry['before']:
                raise ValueError(_('Backup is missing or corrupt: {saved}').format(saved=saved))
    view = manifest.get('dolphin_view_xattr')
    changed_view = None
    if view:
        directory = Path(view['path'])
        if str(directory / '.directory') not in dolphin_targets or view['name'] != dolphin_config.VIEW_XATTR:
            raise ValueError(_('Invalid Dolphin view-metadata record'))
        guard(directory / '.metadata-path-check', home)
        if view['before'] is not None:
            base64.b64decode(view['before'], validate=True)
        current_view = dolphin_config.view_metadata(directory)
        if not current_view['supported'] and view['before'] is not None:
            raise ValueError(_('Filesystem no longer supports the saved Dolphin view metadata'))
        if current_view['value'] not in (view['before'], view.get('after', view['before'])):
            if save_dolphin_changes:
                changed_view = {'path': str(directory), 'name': view['name'], 'value': current_view['value']}
            else:
                conflicts.append(str(directory) + ' (' + view['name'] + ')')
    if conflicts:
        raise ValueError(_('Files changed since installation; save your edits first. Nothing restored:\n') + '\n'.join(conflicts))
    account = manifest.get('login_shell')
    system_backup = manifest.get('sddm_backup')
    if (account and shell_adapter is None) or (system_backup and system_theme is None):
        raise ValueError(_('Restore this backup through its platform profile.'))
    if account:
        shell_adapter.preflight(account, home)
    if system_backup:
        # Check both transactions before either is changed. Root restoration is
        # resumable if a later user write fails or power is interrupted.
        system_theme('restore', '--backup', system_backup, '--dry-run')
    if preserve or changed_view:
        print(_('SAVE current Dolphin changes before restore:'), ', '.join(map(str, preserve)))
        if not dry:
            saved = backup / ('preserved-dolphin-' + uuid.uuid4().hex)
            saved.mkdir(mode=0o700)
            records = []
            for i, path in enumerate(preserve):
                record = {'path': str(path), 'sha256_or_link': digest(path), 'saved': None}
                if record['sha256_or_link'] is not None:
                    shutil.copy2(path, saved / str(i), follow_symlinks=False)
                    record['saved'] = str(i)
                records.append(record)
            atomic(saved / 'manifest.json', (json.dumps({'files': records, 'view_xattr': changed_view}, indent=2) + '\n').encode())
            print(_('Current Dolphin files/metadata preserved in:'), saved)
    if system_backup and not dry:
        system_theme('restore', '--backup', system_backup)
    if account:
        print(_('RESTORE login shell:'), account['before'])
        if not dry:
            shell_adapter.change(account, home, restore=True)
    for entry in reversed(entries):
        target = Path(entry['target'])
        print(_('RESTORE'), target)
        if dry:
            continue
        if target in selective:
            # Dolphin saves window preferences on exit. Revert only our color
            # selection while retaining every later interface preference.
            atomic(target, selective[target], stat.S_IMODE(target.stat().st_mode))
            continue
        if digest(target) == entry['before'] and (not target.is_file() or target.is_symlink()
                or stat.S_IMODE(target.stat().st_mode) == entry['mode']):
            continue
        saved = entry.get('backup')
        if saved is None:
            target.unlink(missing_ok=True)
        else:
            source = backup / 'files' / saved
            if not source.is_relative_to(backup / 'files') or '..' in Path(saved).parts:
                raise ValueError(_('Invalid backup path'))
            if source.is_symlink():
                target.unlink(missing_ok=True)
                target.symlink_to(os.readlink(source))
            else:
                atomic(target, source.read_bytes(), entry['mode'])
    if not dry:
        if view:
            dolphin_config.restore_view_metadata(Path(view['path']), view['before'])
        manifest['restored'] = True
        atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
        # Only empty directories created by this transaction can be removed.
        for name in reversed(manifest.get('directories', [])):
            p = Path(name)
            guard(p, home, parents_only=True)
            try:
                p.rmdir()
            except OSError:
                pass
        (backup / ('rolled-back' if rollback else 'restored')).touch()


def install(home, roots, profile, dry=False, dolphin_only=False, custom_files=None,
            view_xattr_after=None, scope=None, *, render_payload=None):
    # Refuse symlinked parents even during preview, before reading merge targets.
    for name, root in roots.items():
        if name != 'cache':  # No deployment file is written into the cache root.
            guard(root / '.hyprixe-path-check', home)
    content = custom_files if custom_files is not None else render_payload()
    view_directory = roots['data'] / 'dolphin/view_properties/global'
    if view_xattr_after is not None:
        guard(view_directory / '.metadata-path-check', home)
        view_before = dolphin_config.view_metadata(view_directory)['value']
    changes = []
    for path, (data, mode) in content.items():
        guard(path, home)
        before = digest(path)
        after = hashlib.sha256(data).hexdigest() if data is not None else None
        # Symlinks are replaced/backed up, even when they point at identical content.
        if before == after and (data is None or stat.S_IMODE(path.stat().st_mode) == mode):
            continue
        changes.append((path, data, mode))
    print(_('Profile {profile}: {len_changes} files to change').format(profile=profile, len_changes=len(changes)))
    if dry:
        for p, data, _mode in changes:
            print('REMOVE (backed up)' if data is None else 'INSTALL (backed up)', p)
        if view_xattr_after is not None and view_xattr_after['value'] != view_before:
            print(_('RESTORE (backed up) Dolphin view metadata:'), view_directory)
        return
    attribute_changed = view_xattr_after is not None and view_xattr_after['value'] != view_before
    if not changes and not attribute_changed:
        print(_('Already up to date; no additional backup created.'))
        return
    identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile + ('-' + scope if scope else '-dolphin' if dolphin_only else '')
    backup = roots['state'] / 'hyprixe/backups' / identifier
    backup.mkdir(parents=True, mode=0o700)
    manifest = {'format': 1, 'id': identifier, 'home': str(home), 'profile': profile, 'files': [], 'directories': []}
    manifest['scope'] = scope or ('dolphin-style' if dolphin_only else 'full')
    if dolphin_only:
        rc = roots['config'] / 'dolphinrc'
        previous = dolphin_config.read_ini(rc).get('UiSettings', 'ColorScheme', fallback=None) if rc.is_file() else None
        manifest['dolphin_color_scheme'] = {'path': str(rc), 'before': previous, 'after': dolphin_config.SCHEME_NAME}
    dolphin_candidates = set(custom_files) if custom_files is not None else {roots['config'] / name for name in dolphin_config.THEME_FILES}
    manifest['dolphin_targets'] = [str(path) for path, _, _ in changes if path in dolphin_candidates]
    if str(view_directory / '.directory') in manifest['dolphin_targets'] or view_xattr_after is not None:
        guard(view_directory / '.metadata-path-check', home)
        metadata = dolphin_config.view_metadata(view_directory)
        manifest['dolphin_view_xattr'] = {'path': str(view_directory), 'name': dolphin_config.VIEW_XATTR,
                                         'before': metadata['value']}
        if view_xattr_after is not None:
            manifest['dolphin_view_xattr']['after'] = view_xattr_after['value']
            if str(view_directory / '.directory') not in manifest['dolphin_targets']:
                manifest['dolphin_targets'].append(str(view_directory / '.directory'))
    # Back up EVERY target before the first mutation.
    for i, (target, data, mode) in enumerate(changes):
        old = digest(target)
        saved = str(i) if old is not None else None
        oldmode = stat.S_IMODE(target.lstat().st_mode) if old is not None else None
        if saved is not None:
            dst = backup / 'files' / saved
            dst.parent.mkdir(exist_ok=True)
            shutil.copy2(target, dst, follow_symlinks=False)
        manifest['files'].append({'target': str(target), 'backup': saved, 'mode': oldmode,
                                  'before': old, 'after': hashlib.sha256(data).hexdigest() if data is not None else None})
    def save():
        atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
    save()
    applied = []
    try:
        for entry, (target, data, mode) in zip(manifest['files'], changes):
            absent = []
            parent = target.parent
            while not parent.exists():
                absent.append(str(parent))
                parent = parent.parent
            for name in reversed(absent):
                if name not in manifest['directories']:
                    manifest['directories'].append(name)
            if data is None:
                target.unlink(missing_ok=True)
            else:
                atomic(target, data, mode)
            applied.append(entry)
            save()
            print(_('INSTALLED'), target)
        if view_xattr_after is not None:
            dolphin_config.restore_view_metadata(view_directory, view_xattr_after['value'])
    except BaseException:
        # Roll back only successful writes; never overwrite the failing target.
        manifest['files'] = applied
        save()
        restore(backup, home, rollback=True)
        raise
    (backup / 'complete').touch()
    print(_('Backup:'), backup)
    return backup
