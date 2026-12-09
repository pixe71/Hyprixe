"""Validate Zsh and transactionally change only the invoking desktop account."""

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parents[3] / "scripts"))
from source_layout import configure_imports
configure_imports()
from hyprixe_i18n import _
import os
from pathlib import Path
import pwd
import shutil
import subprocess

from shell_runtime import allowed_shell, dependencies, font_ready, startup


def plan(home):
    user = pwd.getpwuid(os.getuid())
    if user.pw_uid == 0 or Path(user.pw_dir).resolve() != home.resolve():
        raise ValueError(_('Login-shell migration requires the invoking non-root account and its real HOME'))
    errors = dependencies('debian')
    if errors:
        raise ValueError('; '.join(errors))
    binary = shutil.which('zsh')
    if not binary or not allowed_shell(str(Path(binary).resolve())):
        raise ValueError(_('The real Zsh executable must be executable and listed in /etc/shells'))
    if not allowed_shell(user.pw_shell):
        raise ValueError(_('The original shell must be valid and listed in /etc/shells to support restoration'))
    new = str(Path(binary).resolve())
    if Path(user.pw_shell).resolve() == Path(new):
        new = user.pw_shell
    return {'uid': user.pw_uid, 'username': user.pw_name, 'home': str(home),
            'before': user.pw_shell, 'after': new}


def preflight(record, home):
    user = pwd.getpwuid(os.getuid())
    if (user.pw_uid == 0 or record['uid'] != user.pw_uid or record['username'] != user.pw_name
            or record['home'] != str(home) or Path(user.pw_dir).resolve() != home.resolve()):
        raise ValueError(_('Login-shell backup belongs to a different account/HOME; nothing changed'))
    if user.pw_shell not in (record['before'], record['after']):
        raise ValueError(_('Login shell changed since installation; save that change before restore'))
    if not allowed_shell(record['before']):
        raise ValueError(_('Original login shell is no longer valid in /etc/shells'))
    return user


def change(record, home, restore=False):
    user = preflight(record, home)
    target = record['before' if restore else 'after']
    if not allowed_shell(target):
        raise ValueError(_('Requested login shell is not valid in /etc/shells'))
    if user.pw_shell == target:
        return
    binary = shutil.which('chsh', path='/usr/sbin:/usr/bin:/sbin:/bin')
    if not binary:
        raise ValueError(_('Debian chsh is unavailable; login shell unchanged'))
    print(_('Changing login shell for {user_pw_name}: {user_pw_shell} -> {target}').format(user_pw_name=user.pw_name, user_pw_shell=user.pw_shell, target=target), flush=True)
    subprocess.run(['sudo', binary, '-s', target, user.pw_name], check=True)
    if pwd.getpwuid(user.pw_uid).pw_shell != target:
        raise ValueError(_('chsh did not set the requested login shell'))
