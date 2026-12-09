"""File-level deployment with durable backups, conflict detection and rollback.

All modifications stay below HOME. Directories/symlinks owned by another setup
are refused rather than followed. The manifest records every file, including
merged MIME/KDE/Qt settings, so restore never recursively deletes config dirs.
"""

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parents[3] / "scripts"))
from source_layout import ROOT as REPOSITORY_ROOT, source_path, configure_imports, shell_bytes, mapped_files
configure_imports()
from hyprixe_i18n import _
import argparse
import base64
import configparser
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import uuid
import dolphin_config
from wlogout_checks import validate as validate_wlogout
import interactive_shell
import shell_assets
from catalogs import compiled

REPO = REPOSITORY_ROOT


def locale_payload(data):
    root = data / 'hyprixe/locale'
    files = {root / name: ((REPO / 'common/locale' / name).read_bytes(), 0o644)
             for name in ('hyprixe_i18n.py', 'surfaces.py')}
    files.update({root / relative: (content, 0o644) for relative, content in compiled()})
    return files


def waybar_service(home, hypr, runtime=None):
    local = home / '.local/bin/waybar'
    staged = runtime and (Path(runtime) / 'waybar').is_file()
    waybar = local if staged or local.is_file() else shutil.which('waybar') or '/usr/bin/waybar'
    relative = Path('systemd/user/waybar.service.d/hyprixe.conf')
    text = (REPO / 'common/config' / relative).read_text(encoding='utf-8')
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


def payload(roots, profile, runtime=None, dolphin_only=False, waybar_only=False, *, home, platform='debian'):
    # Environment lookup belongs exclusively to locations(), at the CLI boundary.
    # Every renderer/helper below uses the explicit deployment target.
    home = Path(home)
    cache = roots.get('cache', home / '.cache') / 'hyprixe/theme/current'
    if waybar_only:
        result = {}
        # Explicit source list: missing active assets fail before any write;
        # caches and unrelated files can never enter the deployment.
        for name in ('configs/Frosted-Glass', 'style.css', 'style/Frosted-Glass.css', 'scripts/temperature.py'):
            source = source_path(REPO, '.config/hypr/waybar') / name
            data = source.read_bytes()
            if name.endswith('.css'):
                if (cache / 'waybar.css').is_file():
                    data = data.replace(b'@HYPRIXE_THEME@', str(cache).encode())
                else:
                    # Scoped repair on v1.1 keeps its own fixed colour fragment;
                    # the full installation connects it to the dynamic engine.
                    data = data.replace(b'@HYPRIXE_THEME@/waybar.css', b'../colors.css')
                    import sys
                    sys.path.insert(0, str(REPO / 'common/theme'))
                    from engine import render, defaults
                    colours = render(REPO / 'common/theme', defaults(REPO / 'common/theme'))['waybar.css']
                    result[roots['config'] / 'hypr/waybar/colors.css'] = (colours.encode(), 0o644)
            result[roots['config'] / 'hypr/waybar' / name] = (data, 0o644)
        for name in ('HyprixeDebian.ttf', 'LICENSE.txt', 'README.md'):
            source = source_path(REPO, '.local/share/fonts/hyprixe') / name
            result[roots['data'] / 'fonts/hyprixe' / name] = (source.read_bytes(), 0o644)
        for name in ('hyprixe-brightness-popup', 'hyprixe-network', 'hyprixe-bluetooth', 'hyprixe-audio', 'hyprixe-i18n'):
            helper = '.local/bin/' + name
            result[home / helper] = (source_path(REPO, helper).read_bytes(), 0o755)
        for folder in ('network', 'bluetooth', 'audio', 'panels'):
            resource = Path('hyprixe') / folder
            directory = source_path(REPO, '.local/share/' + resource.as_posix())
            for source in sorted(directory.glob('*.py')):
                result[roots['data'] / resource / source.name] = (source.read_bytes(), 0o644)
        result.update(locale_payload(roots['data']))
        relative, unit = waybar_service(home, roots['config'] / 'hypr')
        result[roots['config'] / relative] = unit
        return result
    if dolphin_only:
        return dolphin_config.payload(REPO, roots, merge_ini)
    for relative in ('configs/Frosted-Glass', 'style.css', 'style/Frosted-Glass.css'):
        source = source_path(REPO, '.config/hypr/waybar') / relative
        if not source.is_file():
            raise FileNotFoundError(_('Required Waybar file missing: {source}').format(source=source))
    if not (source_path(REPO, '.config/kitty/kitty.conf')).is_file():
        raise FileNotFoundError(_('Required Kitty configuration missing: .config/kitty/kitty.conf'))
    validate_wlogout(source_path(REPO, '.config'))
    result = locale_payload(roots['data'])
    destinations = dict(roots, home=home)
    for source, namespace, relative in mapped_files(REPO, platform):
        target = destinations[namespace] / relative
        if namespace == 'config' and relative == Path('dolphinrc') and target.exists():
            continue  # Preserve existing personal Dolphin layout.
        if namespace == 'data' and relative == Path('kxmlgui5/dolphin/dolphinui.rc') and target.exists():
            continue
        data = shell_bytes(REPO, relative.name, platform) if source.parent == REPO / 'common/shell' else source.read_bytes()
        mode = 0o755 if (namespace == 'config' and source.suffix == '.sh') or namespace == 'home' and relative.parent == Path('.local/bin') else 0o644
        result[target] = (data, mode)
    result.update(shell_assets.payload(home, roots['data'], runtime))
    hypr = roots['config'] / 'hypr'
    for name in ('profile.lua', 'profile.env'):
        result[hypr / name] = (source_path(REPO, 'profiles/' + profile + '/' + name).read_bytes(), 0o644)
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
    relative, unit = waybar_service(home, hypr, runtime)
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
    scheme = dolphin_config.SCHEME_ID if platform == 'fedora' else dolphin_config.SCHEME_NAME
    result.update(dolphin_config.payload(REPO, roots, merge_ini, default_theme='Frosted-Glass', scheme=scheme))
    # Installation-time validated defaults survive later template corruption.
    import sys
    sys.path.insert(0, str(REPO / 'common/theme'))
    from engine import defaults, render
    resources = REPO / 'common/theme'
    for name, text in render(resources, defaults(resources)).items():
        result[roots['data'] / 'hyprixe/theme/fallback' / name] = (text.encode(), 0o644)
    return result


def read_manifest(path):
    data = json.loads((path / 'manifest.json').read_text())
    if data.get('format') != 1 or data.get('id') != path.name:
        raise ValueError(_('Invalid backup manifest: {path}').format(path=path))
    return data


def restore(backup, home, dry=False, rollback=False, save_dolphin_changes=False):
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
    if account:
        interactive_shell.preflight(account, home)
    system_backup = manifest.get('sddm_backup')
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
            interactive_shell.change(account, home, restore=True)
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


def install(home, roots, profile, dry=False, runtime=None, dolphin_only=False,
            custom_files=None, view_xattr_after=None, scope=None, waybar_only=False):
    # Refuse symlinked parents even during preview, before reading merge targets.
    for name, root in roots.items():
        if name != 'cache':  # No deployment file is written into the cache root.
            guard(root / '.hyprixe-path-check', home)
    content = custom_files if custom_files is not None else payload(roots, profile, runtime, dolphin_only=dolphin_only, waybar_only=waybar_only, home=home)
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
    identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile + ('-' + scope if scope else '-dolphin' if dolphin_only else '-waybar' if waybar_only else '')
    backup = roots['state'] / 'hyprixe/backups' / identifier
    backup.mkdir(parents=True, mode=0o700)
    manifest = {'format': 1, 'id': identifier, 'home': str(home), 'profile': profile, 'files': [], 'directories': []}
    manifest['scope'] = scope or ('dolphin-style' if dolphin_only else 'waybar' if waybar_only else 'full')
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


def system_theme(action, *arguments):
    command = [sys.executable, str(source_path(REPO, 'scripts/sddm_theme.py')), action, *arguments]
    # Preview/check never needs elevated privileges. Only system writes and
    # access to private root backups use sudo.
    if not (action in ('check', 'prerequisites') or
            (action == 'install' and '--dry-run' in arguments)) and os.geteuid() != 0:
        command.insert(0, 'sudo')
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, check=True)
    return result.stdout


def install_with_sddm(home, roots, profile, dry=False, runtime=None):
    if dry:
        install(home, roots, profile, dry=True, runtime=runtime)
        print(system_theme('install', '--dry-run'), end='')
        return
    system_theme('prerequisites')
    backup = install(home, roots, profile, runtime=runtime)
    system_backup = None
    try:
        system_backup = json.loads(system_theme('install'))['backup']
        if not system_backup:
            return backup
        if backup is None:
            # A system-only update still gets an ordinary user restore entry.
            identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile
            backup = roots['state'] / 'hyprixe/backups' / identifier
            backup.mkdir(parents=True, mode=0o700)
            manifest = {'format': 1, 'id': identifier, 'home': str(home),
                        'profile': profile, 'files': [], 'directories': []}
        else:
            manifest = read_manifest(backup)
        manifest['sddm_backup'] = system_backup
        atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
        (backup / 'complete').touch()
        print(_('SDDM system backup linked to user transaction:'), backup)
        return backup
    except BaseException:
        if system_backup:
            system_theme('restore', '--backup', system_backup)
        if backup and (backup / 'manifest.json').is_file():
            restore(backup, home, rollback=True)
        raise


def install_with_shell(home, roots, profile, runtime=None, sddm=True):
    account = interactive_shell.plan(home)
    print(_('Planned interactive shell for {account_username}: {account_before} -> {account_after}. Bash scripts remain Bash.').format(account_username=account["username"], account_before=account["before"], account_after=account["after"]))
    # All desktop/system installation and startup validation precede chsh.
    backup = (install_with_sddm if sddm else install)(home, roots, profile, runtime=runtime)
    try:
        theme_env = dict(os.environ, HOME=str(home), XDG_CACHE_HOME=str(roots.get('cache', home / '.cache')),
                         **{'XDG_' + key.upper() + '_HOME': str(roots[key]) for key in ('config', 'data', 'state')})
        subprocess.run([sys.executable, str(roots['data'] / 'hyprixe/theme/engine.py'), 'init'], check=True, env=theme_env)
        shell_assets.validate(roots['data'] / 'hyprixe/powerlevel10k')
        shell_assets.check_daemon(roots['data'] / 'hyprixe/powerlevel10k')
        subprocess.run(['fc-cache', '-f', str(roots['data'] / 'fonts/hyprixe-symbols')], check=True)
        interactive_shell.font_ready()
        interactive_shell.startup(home, roots)
        if account['before'] != account['after']:
            if backup is None:
                identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile + '-shell'
                backup = roots['state'] / 'hyprixe/backups' / identifier
                backup.mkdir(parents=True, mode=0o700)
                manifest = {'format': 1, 'id': identifier, 'home': str(home), 'profile': profile,
                            'scope': 'full', 'files': [], 'directories': []}
            else:
                manifest = read_manifest(backup)
            manifest['login_shell'] = account
            atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
            interactive_shell.change(account, home)
            (backup / 'complete').touch()
        print(_('Zsh + Powerlevel10k validated. Reconnect your desktop session to refresh SHELL before opening Kitty.'))
        return backup
    except BaseException:
        if backup:
            restore(backup, home, rollback=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    ins = sub.add_parser('install')
    ins.add_argument('--profile', choices=['native', 'vmware'], default='native')
    ins.add_argument('--dry-run', action='store_true')
    ins.add_argument('--runtime', help=_('Internal: directory containing staged runtime binaries'))
    ins.add_argument('--sddm', action='store_true', help=_('Also deploy the system SDDM theme through sudo'))
    ins.add_argument('--interactive-shell', action='store_true', help=_('Internal: validate staged Zsh setup and migrate the invoking login shell last'))
    ins.add_argument('--dolphin-only', action='store_true', help=_('Only deploy Dolphin-specific Kvantum paint, association and KDE color selection'))
    ins.add_argument('--waybar-only', action='store_true', help=_('Only deploy Waybar configuration, helper and Debian logo glyph'))
    interface = sub.add_parser('restore-dolphin-interface', help=_('Restore only interface changes introduced by 9259fa5 from an existing backup'))
    interface.add_argument('--backup')
    interface.add_argument('--dry-run', action='store_true')
    res = sub.add_parser('restore')
    res.add_argument('--backup', help=_('Backup ID (default: most recent unrestored transaction)'))
    res.add_argument('--list', action='store_true')
    res.add_argument('--dry-run', action='store_true')
    res.add_argument('--save-dolphin-changes', action='store_true', help=_('Preserve changed Dolphin files/view metadata before restoring their originals'))
    args = parser.parse_args()
    if args.action == 'install' and sum((args.dolphin_only, args.waybar_only, args.sddm)) > 1:
        raise ValueError(_('Component-only installation cannot deploy another component or SDDM'))
    if args.action == 'install' and args.interactive_shell and (args.dolphin_only or args.waybar_only):
        raise ValueError(_('Component-only installation must not change the login shell'))
    home, roots = locations()
    state = roots['state'] / 'hyprixe'
    guard(state / 'deployment.lock', home)
    if args.action == 'restore-dolphin-interface':
        import dolphin_interface
        if not args.dry_run:
            dolphin_config.ensure_closed()
        if args.dry_run:
            files, attribute = dolphin_interface.plan(REPO, roots, home, read_manifest, digest, guard, args.backup)
            install(home, roots, 'native', dry=True, custom_files=files, view_xattr_after=attribute, scope='dolphin-interface')
        else:
            state.mkdir(parents=True, exist_ok=True)
            with (state / 'deployment.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                files, attribute = dolphin_interface.plan(REPO, roots, home, read_manifest, digest, guard, args.backup)
                install(home, roots, 'native', custom_files=files, view_xattr_after=attribute, scope='dolphin-interface')
        return
    if args.action == 'install' and args.dry_run:
        function = install_with_sddm if args.sddm else install
        options = {'dolphin_only': True} if args.dolphin_only else {'waybar_only': True} if args.waybar_only else {}
        function(home, roots, args.profile, dry=True, runtime=args.runtime, **options)
        return
    if args.action == 'install' and not args.waybar_only:
        dolphin_config.ensure_closed()
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'deployment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'install':
            function = install_with_shell if args.interactive_shell else install_with_sddm if args.sddm else install
            options = ({'sddm': args.sddm} if args.interactive_shell else
                       {'dolphin_only': True} if args.dolphin_only else {'waybar_only': True} if args.waybar_only else {})
            function(home, roots, args.profile, runtime=args.runtime, **options)
        else:
            backups = sorted((state / 'backups').glob('*'), reverse=True)
            backups = [p for p in backups if (p / 'manifest.json').is_file()]
            for p in backups:
                guard(p / 'manifest.json', home)
            if args.list:
                for p in backups:
                    m = read_manifest(p)
                    print(p.name, 'restored' if m.get('restored') else 'available')
                return
            available = [p for p in backups if not read_manifest(p).get('restored')]
            if args.backup:
                if Path(args.backup).name != args.backup or args.backup in ('.', '..'):
                    raise ValueError(_('Use a backup ID from --list'))
                backup = state / 'backups' / args.backup
            elif available:
                backup = available[0]
            else:
                raise ValueError(_('No unrestored backup found'))
            if not args.dry_run and any(Path(e['target']).name in ('dolphinrc', 'dolphinstaterc') for e in read_manifest(backup)['files']):
                dolphin_config.ensure_closed()
            restore(backup, home, dry=args.dry_run, save_dolphin_changes=args.save_dolphin_changes)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, configparser.Error, subprocess.CalledProcessError) as exc:
        print(_('ERROR:'), exc, file=sys.stderr)
        sys.exit(1)
