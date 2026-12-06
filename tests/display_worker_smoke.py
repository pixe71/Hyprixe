#!/usr/bin/env python3
"""Exercise worker updates with the real systemd user manager and simulated displays."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'common/local/bin/hyprixe-display'

HYPRCTL = """
import json, os, sys, time
from pathlib import Path
root = Path(os.environ['XDG_CONFIG_HOME'])
displays = root / 'monitors.json'
rows = json.loads(displays.read_text())
if sys.argv[1:] == ['-j', 'monitors', 'all']:
    print(json.dumps(rows))
elif sys.argv[1] == 'eval':
    disabled = 'disabled=true' in sys.argv[2]
    if not disabled:
        time.sleep(0.35)
    rows[1]['disabled'] = disabled
    change = root / 'monitor-change.json'
    change.write_text(json.dumps(rows))
    change.replace(displays)
    print('ok')
elif sys.argv[1] != 'configerrors':
    raise SystemExit(2)
"""

ROFI = """
import json, os, sys, time
from pathlib import Path
root = Path(os.environ['XDG_CONFIG_HOME'])
sys.stdin.read()
message = sys.argv[sys.argv.index('-mesg') + 1]
if message.startswith('Keep this display layout?'):
    (root / 'confirming').touch()
    time.sleep(60)
elif (root / 'preview').exists():
    (root / 'preview').unlink()
    print(0)
else:
    rows = json.loads((root / 'monitors.json').read_text())
    with (root / 'opens').open('a') as log:
        log.write(str(rows[1]['disabled']) + '\\n')
    raise SystemExit(1)
"""


def command(*args, **kwargs):
    return subprocess.run(args, text=True, capture_output=True, timeout=60, **kwargs)


def until(condition):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError('The worker did not reach the expected state.')


def install(path, data, nix):
    temporary = path.with_suffix('.new')
    temporary.write_bytes(data)
    temporary.replace(path)
    if nix:
        return Path(command(nix, '--extra-experimental-features', 'nix-command', 'store', 'add-file',
                            str(path), check=True).stdout.strip())
    return path


def test_updates(root, ipc_dir, runtime, old_script, nix):
    unit = 'hyprixe-display-' + sha256(ipc_dir.name.encode()).hexdigest()[:16]
    service = unit + '.service'
    endpoint = runtime / (unit + '.sock')
    program = root / 'hyprixe-display'
    palette = root / 'rofi.rasi'
    palette.touch()
    tools = root / 'bin'
    tools.mkdir()
    for name, body in (('hyprctl', HYPRCTL), ('rofi', ROFI), ('notify-send', 'pass')):
        tool = tools / name
        tool.write_text(f'#!{sys.executable}\n' + body, encoding='utf-8')
        tool.chmod(0o700)
    env = dict(os.environ, XDG_CONFIG_HOME=str(root), XDG_CACHE_HOME=str(root),
               HYPRIXE_DISPLAY_STATIC_PALETTE=str(palette), HYPRLAND_INSTANCE_SIGNATURE=ipc_dir.name,
               PATH=str(tools) + os.pathsep + os.environ['PATH'])
    monitors = root / 'monitors.json'
    monitors.write_text(json.dumps([
        dict(name=name, id=index, description=name, disabled=False, mirrorOf='none',
             width=1600, height=900, refreshRate=60, scale=1, transform=0,
             x=index * 1600, y=0, dpmsStatus=True, availableModes=['1600x900@60.00Hz'])
        for index, name in enumerate(('eDP-test', 'HDMI-test'))
    ]), encoding='utf-8')

    def show(property_name):
        return command('systemctl', '--user', 'show', '-P', property_name, service).stdout.strip()

    def launch(path):
        result = command(sys.executable, str(path), env=env)
        assert result.returncode == 0, (result.stderr, result.stdout)

    def begin_preview():
        (root / 'confirming').unlink(missing_ok=True)
        (root / 'preview').touch()

    def check_rollback():
        opened = root / 'opens'
        until(lambda: opened.is_file() and opened.read_text().strip())
        assert not json.loads(monitors.read_text())[1]['disabled']
        assert set(opened.read_text().splitlines()) == {'False'}
        opened.unlink()

    previous = old_script.read_bytes() if old_script else SOURCE.read_bytes() + b'\n# first generation\n'
    first = install(program, previous, nix)
    begin_preview()
    launch(first)
    until(lambda: (root / 'confirming').exists())
    assert json.loads(monitors.read_text())[1]['disabled']
    first_pid = show('MainPID')

    current = install(program, SOURCE.read_bytes(), nix)
    callers = [subprocess.Popen([sys.executable, str(current)], env=env) for _ in range(2)]
    assert [caller.wait(timeout=60) for caller in callers] == [0, 0]
    check_rollback()
    next_pid = show('MainPID')
    assert next_pid not in (first_pid, '0', '')
    assert show('Description').endswith(sha256(SOURCE.read_bytes()).hexdigest())

    begin_preview()

    def request_preview():
        if (root / 'confirming').exists():
            return True
        # A request queued while the first menu closes can be coalesced.
        launch(current)
        return False

    until(request_preview)
    assert show('MainPID') == next_pid
    command('systemctl', '--user', 'kill', '--signal=KILL', '--kill-whom=main', service, check=True)
    until(lambda: show('LoadState') == 'not-found')
    assert endpoint.is_socket()
    launch(current)
    check_rollback()
    assert show('MainPID') not in (next_pid, '0', '')
    command('systemctl', '--user', 'stop', service, check=True)
    assert not endpoint.exists()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nix', help='Nix executable for testing two immutable store paths')
    parser.add_argument('--legacy', type=Path, help='Previous hyprixe-display executable to replace')
    args = parser.parse_args()
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    (runtime / 'hypr').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as work, \
            tempfile.TemporaryDirectory(prefix='hyprixe-smoke-', dir=runtime / 'hypr') as compositor, \
            socket.socket(socket.AF_UNIX) as ipc:
        ipc_dir = Path(compositor)
        ipc.bind(str(ipc_dir / '.socket.sock'))
        unit = 'hyprixe-display-' + sha256(ipc_dir.name.encode()).hexdigest()[:16]
        try:
            test_updates(Path(work), ipc_dir, runtime, args.legacy, args.nix)
        finally:
            command('systemctl', '--user', 'stop', unit + '.service')
            for suffix in ('.sock', '.lock', '.json'):
                (runtime / (unit + suffix)).unlink(missing_ok=True)
    print('Worker replacement, preview rollback, concurrent launch and stale socket recovery passed.')


if __name__ == '__main__':
    main()
