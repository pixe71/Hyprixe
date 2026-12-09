"""Validate the deployed Zsh configuration and fonts."""

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from hyprixe_i18n import _
from source_layout import profile_metadata


PROBE = '''[[ -o interactive && -o login ]] || exit 21
(( $+functions[p10k] && $+functions[compdef] && $+functions[_zsh_autosuggest_start] && $+functions[_zsh_highlight] )) || exit 22
(( ${#POWERLEVEL9K_LEFT_PROMPT_ELEMENTS} )) || exit 23
[[ $HISTFILE == "${XDG_STATE_HOME:-$HOME/.local/state}/hyprixe/zsh/history" ]] || exit 24
print -r -- HYPRIXE_ZSH_OK
'''


def dependencies(platform):
    errors = []
    binary = shutil.which('zsh')
    if not binary:
        errors.append('Zsh missing; install the zsh package')
    else:
        result = subprocess.run([binary, '--version'], capture_output=True, text=True, timeout=15)
        if result.returncode or not result.stdout.startswith('zsh '):
            errors.append('zsh --version failed')
    for name in profile_metadata(platform)['zsh_plugins'].values():
        if not Path(name).is_file():
            errors.append('Zsh plugin missing: ' + name)
    return errors


def startup(home, roots, terminal=False):
    env = dict(os.environ, HOME=str(home), XDG_CACHE_HOME=str(roots.get('cache', home / '.cache')), XDG_CONFIG_HOME=str(roots['config']),
               XDG_DATA_HOME=str(roots['data']), XDG_STATE_HOME=str(roots['state']), TERM='xterm-256color')
    command = [shutil.which('zsh') or '/usr/bin/zsh', '-lic', PROBE]
    if terminal:
        # A controlling terminal preserves job control for interactive Zsh and gitstatus.
        command = ['script', '-qefc', shlex.join(command), '/dev/null']
    result = subprocess.run(command, env=env,
                            cwd=home, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    output = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', result.stdout) if terminal else result.stdout
    if result.returncode or output.strip() != 'HYPRIXE_ZSH_OK' or result.stderr.strip():
        raise ValueError(_('Zsh startup failed; login shell unchanged. Check .zshenv/.zprofile/ZDOTDIR and plugins: ') +
                         (result.stderr or result.stdout or f'exit {result.returncode}').strip())


def font_ready():
    result = subprocess.run(['fc-match', '-f', '%{family}', 'Symbols Nerd Font Mono:charset=f306,f418,e73c'],
                            capture_output=True, text=True, timeout=15)
    if result.returncode or 'Symbols Nerd Font Mono' not in result.stdout.split(','):
        raise ValueError(_('The installed Nerd symbol font is not selected by fontconfig; check fc-cache/XDG_DATA_HOME'))


def allowed_shell(path):
    allowed = [line.split('#', 1)[0].strip() for line in Path('/etc/shells').read_text().splitlines()]
    return bool(path and path in allowed and Path(path).is_file() and os.access(path, os.X_OK))
