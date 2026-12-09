"""Install/restore the Hyprixe SDDM theme/input method, with root-owned backups.

No display-manager restart, PAM change, autologin change or session-file write.
"""

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parents[3] / "scripts"))
from source_layout import ROOT as REPOSITORY_ROOT, source_path, configure_imports, shell_bytes
configure_imports()
from hyprixe_i18n import _
import argparse
import configparser
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import stat
import sys
import uuid
import pwd
import subprocess
import tempfile
from catalogs import compile_greeter
from deploy import atomic, digest, merge_ini

REPO = REPOSITORY_ROOT
THEME = 'hyprixe-frosted'
THEME_DIR = '/usr/share/sddm/themes/' + THEME
CONFIG = '/etc/sddm.conf.d/zz-hyprixe-theme.conf'
BACKUPS = '/var/lib/hyprixe/sddm/backups'
SESSION = '/usr/share/wayland-sessions/hyprland-uwsm.desktop'
FILES = ('Main.qml', 'metadata.desktop', 'theme.conf', 'components/GlassPane.qml',
         'components/GlassButton.qml', 'components/GlassComboBox.qml',
         'components/DynamicTheme.qml', 'assets/user.svg')
SYNC_FILES = ('/usr/libexec/hyprixe/sddm_sync.py',
              '/etc/systemd/system/hyprixe-sddm-sync.socket',
              '/etc/systemd/system/hyprixe-sddm-sync.service')
SYNC_USERS = '/etc/hyprixe/sddm-sync-users.json'
SYNC_PALETTE = 'file:///var/lib/hyprixe/theme/current/Palette.qml'
QML_PACKAGES = ('qml6-module-qtquick', 'qml6-module-qtquick-window',
                'qml6-module-qtquick-controls', 'qml6-module-qtquick-templates',
                'qml6-module-qtquick-layouts', 'qml6-module-qtquick-effects',
                'qml6-module-qtqml-workerscript', 'libqt6svg6')
MANAGED_SETTINGS = {'Theme': {'Current': THEME, 'ThemeDir': '/usr/share/sddm/themes'},
                    'General': {'InputMethod': ''}}


def qt_lrelease():
    system_tool = Path('/usr/lib/qt6/bin/lrelease')
    return str(system_tool) if system_tool.is_file() else shutil.which('lrelease6')


def virtual_keyboard_sources(theme):
    """Reject a theme-side panel or explicit request to show a virtual keyboard."""
    pattern = re.compile(r'QtQuick\.VirtualKeyboard|\b(?:InputPanel|VirtualKeyboard|InputPanelLoader)\b|Qt\.inputMethod\.show\s*\(')
    hits = []
    for path in theme.rglob('*.qml'):
        source = re.sub(r'/\*.*?\*/|//[^\n]*', '', path.read_text(), flags=re.S)
        if pattern.search(source):
            hits.append(str(path.relative_to(theme)))
    return hits


def source_payload(repo=REPO, lrelease=None):
    source = source_path(repo, 'sddm/themes') / THEME
    forced = virtual_keyboard_sources(source)
    if forced:
        raise ValueError(_('Theme must not force a virtual keyboard: ') + ', '.join(forced))
    result = {}
    for name in FILES:
        path = source / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(_('Missing or symlinked SDDM theme source: {path}').format(path=path))
        result[THEME_DIR + '/' + name] = path.read_bytes()
    if tool := (lrelease or qt_lrelease()):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)
            compile_greeter(source / 'Main.qml', output, tool)
            result.update({THEME_DIR + '/translations/' + path.name: path.read_bytes()
                           for path in output.glob('*.qm')})
    result[THEME_DIR + '/theme.conf'] = result[THEME_DIR + '/theme.conf'].replace(b'dynamicPalette=', ('dynamicPalette=' + SYNC_PALETTE).encode())
    result[THEME_DIR + '/min_forest.jpg'] = (source_path(repo, 'wallpapers/min_forest.jpg')).read_bytes()
    result[SYNC_FILES[0]] = source_path(repo, 'sddm/sddm_sync.py').read_bytes()
    for name in SYNC_FILES[1:]:
        result[name] = (repo / 'common/sddm/systemd' / Path(name).name).read_bytes()
    return result


def session_error(path):
    try:
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(path.read_text())
        entry = parser['Desktop Entry']
        if (entry.get('Name') != 'Hyprland (uwsm-managed)' or
                shlex.split(entry.get('Exec', '')) != ['uwsm', 'start', '-e', '-D', 'Hyprland', 'hyprland.desktop'] or
                entry.get('Hidden', 'false').lower() == 'true'):
            return 'Hyprland (uwsm-managed) desktop entry is hidden or has unexpected Name/Exec values'
    except (OSError, KeyError, ValueError, configparser.Error) as exc:
        return f'Hyprland (uwsm-managed) session entry is missing/invalid: {exc}'
    return None


def prerequisites():
    if not shutil.which('sddm') or not shutil.which('sddm-greeter-qt6'):
        raise ValueError(_('SDDM with its Qt 6 greeter must already be installed. This installer does not replace your display manager.'))
    if not qt_lrelease():
        raise ValueError(_('Install qt6-l10n-tools to build the Hyprixe SDDM translations.'))
    problem = session_error(Path(SESSION))
    if problem:
        raise ValueError(problem)
    import subprocess
    missing = []
    for package in QML_PACKAGES:
        result = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status}', package], capture_output=True, text=True)
        if result.returncode or result.stdout.strip() != 'installed':
            missing.append(package)
    if missing:
        raise ValueError(_('Missing SDDM Qt 6 dependencies: ') + ', '.join(missing))


def neutralize_managed_keys(text):
    # Move only theme selection and the desktop input-method choice to our
    # snippet. Preserve DisplayServer, Autologin and session configuration.
    section = ''
    output = []
    for line in text.splitlines(keepends=True):
        header = re.match(r'^\s*\[([^]]+)\]', line)
        if header:
            section = header.group(1)
        key = line.split('=', 1)[0].strip() if '=' in line else None
        if key in MANAGED_SETTINGS.get(section, {}):
            output.append('# Hyprixe: ' + section + '.' + key + ' is managed by zz-hyprixe-theme.conf\n')
        else:
            output.append(line)
    return ''.join(output)


class SystemRoot:
    """Map virtual absolute paths, and bound host-path checks to one root.

    Real system objects require UID 0. An unprivileged image/fixture root uses
    the invoking UID to represent that same owner, with identical mode checks.
    No pathname (including /tmp) exempts an object from validation.
    """
    def __init__(self, root):
        root = Path(root)
        if not root.is_absolute() or root.anchor != '/' or '..' in root.parts:
            raise ValueError(_('System root must be an absolute canonical path'))
        if root.is_symlink():
            raise ValueError(_('Symlinked system root: ') + str(root))
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError(_('System root must be a directory'))
        self.owner_uid = 0 if self.root == Path('/') else os.getuid()

    def path(self, absolute):
        virtual = Path(absolute)
        if not virtual.is_absolute() or virtual.anchor != '/' or '..' in virtual.parts:
            raise ValueError(_('Expected an absolute system path without traversal'))
        return self.root.joinpath(*virtual.parts[1:])

    def relative(self, path):
        path = Path(path)
        if not path.is_absolute() or '..' in path.parts or not path.is_relative_to(self.root):
            raise ValueError(_('Path outside system root or containing traversal: ') + str(path))
        return path.relative_to(self.root)

    def parents(self, path):
        path = Path(path)
        self.relative(path)
        if path == self.root:
            return
        for parent in path.parents:
            yield parent
            if parent == self.root:
                break

    def require_owner_and_mode(self, path, label):
        info = path.stat()
        if info.st_uid != self.owner_uid or info.st_mode & 0o022:
            raise ValueError(label + ': ' + str(path))

    def guard_parents(self, path):
        # Check from the anchor down, before following any child of a symlink.
        for parent in reversed(list(self.parents(path))):
            if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                raise ValueError(_('Symlinked/non-directory SDDM parent: {parent}').format(parent=parent))


class SystemTheme:
    def __init__(self, root=Path('/'), repo=REPO, actor_uid=None):
        self.filesystem = SystemRoot(root)
        self.root = self.filesystem.root
        self.repo = repo
        self.actor_uid = os.getuid() if actor_uid is None else actor_uid

    def path(self, absolute):
        return self.filesystem.path(absolute)

    def theme_sources(self):
        return source_payload(self.repo)

    def session_problem(self):
        return session_error(self.path(SESSION))

    def relabel(self, paths):
        """Platform hook for applicable file labels."""

    def guard(self, path, directory=False):
        relative = self.filesystem.relative(path).as_posix()
        allowed = (relative == 'etc/sddm.conf' or
                   '/' + relative in (*SYNC_FILES, SYNC_USERS) or
                   (path.parent == self.path('/etc/sddm.conf.d') and path.suffix == '.conf') or
                   relative.startswith(THEME_DIR.lstrip('/') + '/'))
        if directory:
            allowed = relative in ('etc/sddm.conf.d', THEME_DIR.lstrip('/'), 'usr/libexec',
                                  'usr/libexec/hyprixe', 'etc/hyprixe', 'etc/systemd', 'etc/systemd/system') or relative.startswith(THEME_DIR.lstrip('/') + '/')
        if not allowed:
            raise ValueError(_('Refusing SDDM target outside the allowed paths: {path}').format(path=path))
        self.filesystem.guard_parents(path)
        for parent in self.filesystem.parents(path):
            if '/' + relative in (*SYNC_FILES, SYNC_USERS) and parent.exists():
                self.filesystem.require_owner_and_mode(parent, 'Unsafe synchronization integration parent')
        if path.is_symlink() or (not directory and path.exists() and not path.is_file()):
            raise ValueError(_('SDDM target must be a regular file: {path}').format(path=path))

    def guard_state(self, path):
        self.filesystem.relative(path)
        if not path.is_relative_to(self.path('/var/lib/hyprixe/sddm')):
            raise ValueError(_('Invalid SDDM state path'))
        for parent in (*reversed(list(self.filesystem.parents(path))), path):
            if parent.is_symlink():
                raise ValueError(_('Symlinked SDDM backup/state path: {parent}').format(parent=parent))
            if parent.exists():
                if not parent.is_dir() and (parent != path or not parent.is_file()):
                    raise ValueError(_('Invalid SDDM backup/state object: ') + str(parent))
                if parent.is_dir():
                    self.filesystem.require_owner_and_mode(parent, 'Unsafe SDDM backup/state owner or permissions')
                elif parent.stat().st_uid != self.filesystem.owner_uid:
                    raise ValueError(_('Unsafe SDDM backup/state owner: ') + str(parent))
                # Saved files retain original modes for legacy backup support;
                # their checked, private ancestors protect their contents.

    def mkdir_state(self, path):
        """Create only missing state ancestors with explicit, safe modes."""
        self.guard_state(path)
        missing = []
        parent = path
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for directory in reversed(missing):
            private = directory.is_relative_to(self.path('/var/lib/hyprixe/sddm'))
            mode = 0o700 if private else 0o755
            try:
                directory.mkdir(mode=mode)
            except FileExistsError:
                self.guard_state(path)  # A concurrent installer may have created it.
            else:
                directory.chmod(mode)

    def config_files(self):
        directories = [self.path('/usr/lib/sddm/sddm.conf.d'), self.path('/etc/sddm.conf.d')]
        for directory in directories:
            self.filesystem.guard_parents(directory / '.config-path-check')
        paths = [p for directory in directories for p in sorted(directory.glob('*.conf'))]
        paths.append(self.path('/etc/sddm.conf'))
        for path in paths:
            self.filesystem.guard_parents(path)
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(_('Symlinked/non-regular SDDM configuration: ') + str(path))
        return paths

    def configuration(self):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        for path in self.config_files():
            if path.exists():
                parser.read_string(path.read_text(), source=str(path))
        return parser

    def effective_theme(self):
        parser = self.configuration()
        return (parser.get('Theme', 'Current', fallback=''),
                parser.get('Theme', 'ThemeDir', fallback='/usr/share/sddm/themes'))

    def payload(self):
        directories = self.configuration().get('Wayland', 'SessionDir', fallback='/usr/local/share/wayland-sessions,/usr/share/wayland-sessions')
        if '/usr/share/wayland-sessions' not in [item.strip().rstrip('/') for item in directories.split(',')]:
            raise ValueError(_('SDDM [Wayland] SessionDir excludes the Debian UWSM session directory. Keep /usr/share/wayland-sessions available.'))
        content = {self.path(name): data for name, data in self.theme_sources().items()}
        authorization = self.path(SYNC_USERS)
        self.guard(authorization)
        users = {'format': 1, 'uids': []}
        if authorization.exists():
            self.filesystem.require_owner_and_mode(authorization, 'Unsafe SDDM sync authorization permissions')
            users = json.loads(authorization.read_text())
            if (set(users) != {'format', 'uids'} or users['format'] != 1 or
                    not isinstance(users['uids'], list) or any(type(uid) is not int or uid <= 0 for uid in users['uids'])):
                raise ValueError(_('Invalid SDDM sync authorization'))
        if self.actor_uid > 0:
            users['uids'] = sorted(set([*users['uids'], self.actor_uid]))
        content[authorization] = (json.dumps(users, indent=2) + '\n').encode()
        config = self.path(CONFIG)
        self.guard(config)
        content[config] = merge_ini(config.read_text() if config.exists() else '', MANAGED_SETTINGS).encode()
        # /etc/sddm.conf is read last by SDDM, regardless of snippet names.
        higher = [p for p in self.path('/etc/sddm.conf.d').glob('*.conf') if p.name > config.name]
        higher.append(self.path('/etc/sddm.conf'))
        for path in higher:
            self.guard(path)
            if path.exists():
                before = path.read_text()
                after = neutralize_managed_keys(before)
                if before != after:
                    content[path] = after.encode()
        for path in content:
            self.guard(path)
            if path.is_relative_to(self.path(THEME_DIR)):
                for parent in self.filesystem.parents(path):
                    if parent == self.root:
                        continue
                    if parent.exists() and parent.stat().st_mode & 0o001 == 0:
                        raise ValueError(_('SDDM theme directory must be traversable by the greeter: {parent}').format(parent=parent))
        return content

    def socket_command(self, *arguments, check=True):
        # Isolated filesystem tests never operate on the host's systemd.
        if self.root == Path('/'):
            return subprocess.run(['systemctl', *arguments], check=check, capture_output=True, text=True)

    def ensure_receiver_account(self):
        if self.root != Path('/'):
            return
        try:
            account = pwd.getpwnam('hyprixe-theme')
        except KeyError:
            subprocess.run(['useradd', '--system', '--user-group', '--no-create-home',
                            '--home-dir', '/nonexistent', '--shell', '/usr/sbin/nologin', 'hyprixe-theme'], check=True)
            account = pwd.getpwnam('hyprixe-theme')
        if not 0 < account.pw_uid < 1000 or account.pw_dir != '/nonexistent' or account.pw_shell != '/usr/sbin/nologin':
            raise ValueError(_('Existing hyprixe-theme account is not the dedicated non-login receiver'))
        # The public snapshot and private root backups have separate leaves.
        # An installer's restrictive umask must not hide both from the greeter.
        parent = self.path('/var/lib/hyprixe')
        self.guard_state(parent / 'sddm')
        if parent.exists() and (not parent.is_dir() or parent.stat().st_uid != 0 or parent.stat().st_mode & 0o022):
            raise ValueError(_('Unsafe Hyprixe system state parent'))
        parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        parent.chmod(0o755)

    def install(self, dry=False):
        content = self.payload()
        changes = [(path, data) for path, data in content.items()
                   if digest(path) != hashlib.sha256(data).hexdigest() or
                   ((path.is_relative_to(self.path(THEME_DIR)) or path in [self.path(p) for p in (*SYNC_FILES, SYNC_USERS)])
                    and stat.S_IMODE(path.stat().st_mode) != 0o644)]
        if dry:
            for path, _content in changes:
                print(_('SDDM INSTALL (backed up)'), path)
            return None
        if not changes:
            self.socket_command('daemon-reload')
            self.socket_command('enable', '--now', 'hyprixe-sddm-sync.socket')
            return None
        identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-sddm-' + uuid.uuid4().hex[:8]
        backup = self.path(BACKUPS) / identifier
        self.mkdir_state(backup)
        (backup / 'files').mkdir(mode=0o700)
        manifest = {'format': 1, 'kind': 'sddm', 'id': identifier, 'root': str(self.root),
                    'actor_uid': self.actor_uid, 'files': [], 'directories': []}
        prior = self.socket_command('is-enabled', 'hyprixe-sddm-sync.socket', check=False)
        manifest['sync_was_enabled'] = bool(prior and prior.returncode == 0)
        for i, (path, data) in enumerate(changes):
            old = path.stat() if path.exists() else None
            if old:
                shutil.copy2(path, backup / 'files' / str(i))
            manifest['files'].append({'target': str(path), 'before': digest(path),
                                      'after': hashlib.sha256(data).hexdigest(),
                                      'backup': str(i) if old else None,
                                      'mode': stat.S_IMODE(old.st_mode) if old else 0o644,
                                      'uid': old.st_uid if old else os.getuid(),
                                      'gid': old.st_gid if old else os.getgid()})
        def save():
            atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
        save()
        applied = []
        try:
            for entry, (path, data) in zip(manifest['files'], changes):
                parent = path.parent
                absent = []
                while not parent.exists() and parent != self.root:
                    if (parent == self.path('/etc/sddm.conf.d') or parent == self.path(THEME_DIR) or
                            parent.is_relative_to(self.path(THEME_DIR)) or
                            parent in [self.path(p) for p in ('/etc/hyprixe', '/usr/libexec', '/usr/libexec/hyprixe', '/etc/systemd', '/etc/systemd/system')]):
                        absent.append(str(parent))
                    parent = parent.parent
                for name in reversed(absent):
                    if name not in manifest['directories']:
                        manifest['directories'].append(name)
                    Path(name).mkdir(parents=True, exist_ok=True, mode=0o755)
                    Path(name).chmod(0o755)
                mode = entry['mode'] if path.is_relative_to(self.path('/etc')) else 0o644
                if path in [self.path(p) for p in (*SYNC_FILES, SYNC_USERS)]:
                    mode = 0o644
                atomic(path, data, mode)
                applied.append(entry)
                save()
            self.relabel([path for path, _ in changes])
            if self.effective_theme() != (THEME, '/usr/share/sddm/themes'):
                raise ValueError(_('A higher-priority SDDM setting prevents Hyprixe theme selection'))
            if self.configuration().get('General', 'InputMethod', fallback=None) != '':
                raise ValueError(_('A higher-priority SDDM setting prevents InputMethod from being disabled'))
            self.socket_command('stop', 'hyprixe-sddm-sync.service', check=False)
            self.socket_command('daemon-reload')
            self.socket_command('enable', '--now', 'hyprixe-sddm-sync.socket')
        except BaseException:
            manifest['files'] = applied
            save()
            self.restore(identifier)
            raise
        (backup / 'complete').touch()
        print(_('SDDM theme installed. System backup: {backup}').format(backup=backup), file=sys.stderr)
        return identifier

    def read(self, identifier):
        if not re.fullmatch(r'\d{8}T\d{6}\.\d{6}Z-sddm-[0-9a-f]{8}', identifier):
            raise ValueError(_('Use an SDDM backup ID from --list'))
        backup = self.path(BACKUPS) / identifier
        self.guard_state(backup / 'manifest.json')
        manifest = json.loads((backup / 'manifest.json').read_text())
        if (manifest.get('format') != 1 or manifest.get('kind') != 'sddm' or
                manifest.get('id') != identifier or manifest.get('root') != str(self.root)):
            raise ValueError(_('Invalid SDDM backup manifest'))
        if self.actor_uid not in (0, manifest.get('actor_uid')):
            raise ValueError(_('This SDDM backup belongs to another installing user'))
        return backup, manifest

    def list_backups(self):
        result = []
        for path in sorted(self.path(BACKUPS).glob('*'), reverse=True):
            if (path / 'manifest.json').is_file():
                try:
                    _backup, manifest = self.read(path.name)
                    result.append((path.name, manifest.get('restored', False)))
                except ValueError:
                    continue
        return result

    def restore(self, identifier, dry=False):
        backup, manifest = self.read(identifier)
        if manifest.get('restored'):
            return
        for entry in manifest['files']:
            path = Path(entry['target'])
            self.guard(path)
            if digest(path) not in (entry['before'], entry['after']):
                raise ValueError(_('SDDM file changed since installation; save your edits first. Nothing restored: {path}').format(path=path))
            if entry['backup'] is not None:
                name = entry['backup']
                self.guard_state(backup / 'files' / str(name))
                if not str(name).isdigit() or digest(backup / 'files' / name) != entry['before']:
                    raise ValueError(_('Missing/corrupt SDDM backup file: {name}').format(name=name))
        for name in manifest['directories']:
            self.guard(Path(name), directory=True)
        if not dry and any(entry['target'] == str(self.path(SYNC_FILES[1])) for entry in manifest['files']):
            self.socket_command('disable', '--now', 'hyprixe-sddm-sync.socket', check=False)
            self.socket_command('stop', 'hyprixe-sddm-sync.service', check=False)
        for entry in reversed(manifest['files']):
            path = Path(entry['target'])
            print(_('SDDM RESTORE'), path, file=sys.stderr)
            if dry:
                continue
            if entry['backup'] is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, (backup / 'files' / entry['backup']).read_bytes(), entry['mode'])
                if os.geteuid() == 0:
                    os.chown(path, entry['uid'], entry['gid'])
        if not dry:
            self.relabel([Path(entry['target']) for entry in manifest['files'] if entry['backup'] is not None])
            self.socket_command('daemon-reload')
            if manifest.get('sync_was_enabled'):
                self.socket_command('enable', '--now', 'hyprixe-sddm-sync.socket')
            manifest['restored'] = True
            atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
            for name in reversed(manifest['directories']):
                path = Path(name)
                self.guard(path, directory=True)
                try:
                    path.rmdir()
                except OSError:
                    pass

    def check_installed(self):
        failures = []
        for absolute, data in self.theme_sources().items():
            path = self.path(absolute)
            try:
                self.guard(path)
            except ValueError as exc:
                failures.append(str(exc))
                continue
            if not path.is_file() or path.is_symlink() or path.read_bytes() != data:
                failures.append(f'Missing/changed SDDM file: {absolute}')
            elif path.stat().st_mode & 0o444 != 0o444:
                failures.append(f'SDDM theme file is not readable by the greeter: {absolute}')
            if any(p.exists() and p.stat().st_mode & 0o001 == 0 for p in self.filesystem.parents(path) if p != self.root):
                failures.append(f'SDDM theme parent directory is not traversable by the greeter: {absolute}')
        if self.effective_theme() != (THEME, '/usr/share/sddm/themes'):
            failures.append('Effective SDDM configuration does not select hyprixe-frosted from /usr/share/sddm/themes')
        if not self.path(CONFIG).is_file():
            failures.append(f'Missing dedicated SDDM configuration: {CONFIG}')
        if self.configuration().get('General', 'InputMethod', fallback=None) != '':
            failures.append('Effective SDDM [General] InputMethod must be explicitly empty (virtual keyboard disabled)')
        problem = self.session_problem()
        if problem:
            failures.append(problem)
        directories = self.configuration().get('Wayland', 'SessionDir', fallback='/usr/local/share/wayland-sessions,/usr/share/wayland-sessions')
        if '/usr/share/wayland-sessions' not in [item.strip().rstrip('/') for item in directories.split(',')]:
            failures.append('SDDM [Wayland] SessionDir excludes the Debian UWSM session directory')
        authorization = self.path(SYNC_USERS)
        try:
            self.guard(authorization)
            users = json.loads(authorization.read_text())
            expected_uid = self.filesystem.owner_uid
            if (authorization.stat().st_uid != expected_uid or authorization.stat().st_mode & 0o022 or
                    set(users) != {'format', 'uids'} or users['format'] != 1 or
                    any(type(uid) is not int or uid <= 0 for uid in users['uids'])):
                raise ValueError(_('Invalid root-owned SDDM sync authorization'))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            failures.append('SDDM sync authorization: ' + str(exc))
        active = self.socket_command('is-active', 'hyprixe-sddm-sync.socket', check=False)
        if active and active.returncode:
            failures.append('SDDM synchronization socket is not active; rerun ./install.sh native')
        return failures

    def dynamic_errors(self):
        """A missing snapshot is normal: the QML retains its bundled fallback."""
        from sddm_sync import palette_valid, palette_qml
        state = self.path('/var/lib/hyprixe/theme')
        current = state / 'current'
        try:
            if not current.exists() and not current.is_symlink():
                return []
            if not current.is_symlink() or not re.fullmatch('generations/[0-9a-f]{32}', os.readlink(current)):
                raise ValueError(_('Unexpected system theme pointer'))
            generation = state / os.readlink(current)
            expected_uid = pwd.getpwnam('hyprixe-theme').pw_uid if self.root == Path('/') else state.stat().st_uid
            if current.lstat().st_uid != expected_uid:
                raise ValueError(_('Unexpected system snapshot owner'))
            for directory in (state, state / 'generations', generation):
                if (directory.is_symlink() or stat.S_IMODE(directory.stat().st_mode) != 0o755 or
                        directory.stat().st_uid != expected_uid):
                    raise ValueError(_('Unsafe system snapshot directory'))
            files = ('wallpaper.png', 'palette.json', 'Palette.qml', 'manifest.json')
            for name in files:
                path = generation / name
                if (path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o644 or
                        path.stat().st_uid != expected_uid):
                    raise ValueError(_('Unsafe/missing copied SDDM file: ') + name)
            manifest = json.loads((generation / 'manifest.json').read_text())
            if (manifest['format'] != 1 or set(manifest['files']) != set(files) - {'manifest.json'} or
                    any(digest(generation / name) != expected for name, expected in manifest['files'].items())):
                raise ValueError(_('System snapshot checksum mismatch'))
            palette = palette_valid(json.loads((generation / 'palette.json').read_text()))
            if (generation / 'Palette.qml').read_bytes() != palette_qml(palette, (generation / 'wallpaper.png').as_uri()):
                raise ValueError(_('System palette configuration mismatch'))
            from PIL import Image
            with Image.open(generation / 'wallpaper.png') as image:
                image.verify()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return [str(exc)]
        return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'restore', 'check', 'prerequisites'))
    parser.add_argument('--backup')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.action == 'prerequisites':
        prerequisites()
        return
    theme = SystemTheme(actor_uid=int(os.environ.get('SUDO_UID', os.getuid())))
    if args.action == 'check':
        failures = theme.check_installed()
        for failure in failures:
            print(_('FAIL:'), failure)
        if failures:
            raise ValueError(_('SDDM installation validation failed'))
        print(_('PASS: installed SDDM theme, exact wallpaper, disabled InputMethod and UWSM session entry'))
        return
    if args.action == 'install' and args.dry_run:
        theme.install(dry=True)
        return
    if os.geteuid() != 0:
        raise ValueError(_('Only SDDM system installation/restoration requires sudo'))
    state = theme.path('/var/lib/hyprixe/sddm')
    theme.guard_state(state / 'deployment.lock')
    theme.mkdir_state(state)
    state.chmod(0o700)
    with (state / 'deployment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'install':
            prerequisites()
            theme.ensure_receiver_account()
            print(json.dumps({'backup': theme.install()}))
        else:
            available = theme.list_backups()
            if args.list:
                for identifier, restored in available:
                    print(identifier, 'restored' if restored else 'available')
                return
            identifier = args.backup or next((name for name, restored in available if not restored), None)
            if not identifier:
                raise ValueError(_('No unrestored SDDM backup found'))
            theme.restore(identifier, dry=args.dry_run)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, configparser.Error) as exc:
        print(_('ERROR:'), exc, file=sys.stderr)
        sys.exit(1)
