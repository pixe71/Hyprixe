import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'common/local/bin/hyprixe-display'
loader = importlib.machinery.SourceFileLoader('hyprixe_display', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
display = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = display
loader.exec_module(display)


def head(name, mid, *, mode=(1920, 1080, 60), x=0, y=0, scale=1, transform=0,
         enabled=True, mirror='none', available=None, powered=True):
    width, height, hz = mode
    return dict(name=name, id=mid, description=f'Maker {name}', serial=mid,
                disabled=not enabled, mirrorOf=mirror, width=width, height=height,
                refreshRate=hz, x=x, y=y, scale=scale, transform=transform,
                dpmsStatus=powered,
                availableModes=available or [f'{width}x{height}@{hz:.2f}Hz'])


PANEL = head('eDP-5', 42, mode=(2880, 1800, 90), scale=1.5)
TV = head('HDMI-A-8', 3, x=1920, mode=(3840, 2160, 59.94), scale=2,
          available=['3840x2160@59.94Hz', '1920x1200@60.00Hz', '1920x1200@75.00Hz'])
PORTRAIT = head('DP-9', 7, x=-864, mode=(1920, 1080, 144), scale=1.25, transform=1)


class FakeIPC:
    def __init__(self, rows):
        self.rows = {row['name']: row.copy() for row in rows}
        self.base = {name: row.copy() for name, row in self.rows.items()}
        self.calls = []
        self.fail = False

    def outputs(self):
        return display.decode_outputs(list(self.rows.values()))

    def apply(self, changes, outputs):
        self.calls.append(tuple(changes))
        for name, setting in changes.items():
            row = self.rows[name]
            row['disabled'] = not setting.enabled
            if setting.enabled:
                row.update(x=setting.position[0], y=setting.position[1], scale=setting.scale,
                           transform=setting.transform,
                           mirrorOf=str(self.rows[setting.mirror]['id']) if setting.mirror else 'none')
                if setting.mode:
                    row.update(width=setting.mode.width, height=setting.mode.height, refreshRate=setting.mode.hz)
            if self.fail:
                self.fail = False
                raise display.DisplayError('Partial IPC failure')

    def ok(self, *args):
        self.calls.append(args)
        if args == ('reload',):
            self.rows = {name: self.base[name].copy() for name in self.rows}
        elif args[0] == 'dispatch':
            for name in self.rows:
                if f'"{name}"' in args[1]:
                    self.rows[name]['dpmsStatus'] = True

    def command(self, *args):
        return ''


class FakeMenu:
    root = Path('/fake/rofi')

    def __init__(self, *answers):
        self.answers = iter(answers)
        self.closed = 0

    def start(self, *_args, **_kwargs):
        self.answer = next(self.answers)

    def close(self):
        self.closed += 1

    def result(self):
        return self.answer


class ProjectionTests(unittest.TestCase):
    def plan(self, mode, outputs, source=None, target=None, previous=None):
        return display.projection(mode, outputs, source, target, previous or {})

    def test_single_internal_or_external_and_desktop_primary_selection(self):
        panel = display.decode_outputs([PANEL])
        external = display.decode_outputs([TV])
        self.assertEqual(display.current_mode(panel), 'pc')
        self.assertEqual(display.current_mode(external), 'second')
        self.assertTrue(display.matches(self.plan('pc', panel, PANEL['name']), panel))
        self.assertTrue(display.matches(self.plan('second', external, TV['name']), external))
        ipc = FakeIPC([TV, PORTRAIT])
        ui = FakeMenu(0, 1, 1)
        with patch.object(display, 'notify'):
            session = display.Session(ipc, ui)
            session.open()
        self.assertTrue(ipc.outputs()[PORTRAIT['name']].usable)
        self.assertFalse(ipc.outputs()[TV['name']].current.enabled)
        self.assertEqual(session.committed[0], 'pc')

    def test_extend_preserves_portrait_layout_and_appends_disabled_output(self):
        outputs = display.decode_outputs([PANEL, PORTRAIT, dict(TV, disabled=True, x=0)])
        result = self.plan('extend', outputs)
        self.assertEqual(result[PORTRAIT['name']].rectangle(), (-864, 0, 0, 1536))
        self.assertEqual(result[PANEL['name']].position, (0, 0))
        self.assertEqual(result[TV['name']].position, (1920, 0))

    def test_detects_mixed_and_overlapping_layouts(self):
        self.assertIsNone(display.current_mode(display.decode_outputs([PANEL, dict(TV, x=0)])))
        self.assertEqual(display.current_mode(display.decode_outputs([PANEL, TV, PORTRAIT])), 'extend')
        self.assertEqual(display.current_mode(display.decode_outputs([PANEL, dict(TV, mirrorOf='42')])), 'duplicate')
        self.assertIsNone(display.current_mode(display.decode_outputs(
            [PANEL, TV, dict(PORTRAIT, mirrorOf='42')])))

    def test_mirror_selects_aspect_and_independent_refreshes(self):
        outputs = display.decode_outputs([PANEL, TV, PORTRAIT])
        result = self.plan('duplicate', outputs, PANEL['name'], TV['name'])
        self.assertEqual(result[PANEL['name']].mode.hz, 90)
        self.assertEqual(result[TV['name']].mode, display.Mode(1920, 1200, 60))
        self.assertEqual(result[TV['name']].mirror, PANEL['name'])
        self.assertFalse(result[PORTRAIT['name']].enabled)

    def test_rounded_fractional_scale(self):
        output = display.decode_outputs([head('DP-7', 7, scale=1.33)])['DP-7']
        self.assertAlmostEqual(output.current.scale, 4 / 3)
        self.assertEqual(output.current.rectangle(), (0, 0, 1440, 810))

    def test_uses_physical_size_for_portrait_and_never_uses_fallback(self):
        outputs = display.decode_outputs([PORTRAIT, head('FALLBACK', 123)])
        self.assertEqual(list(outputs), [PORTRAIT['name']])
        self.assertEqual(outputs[PORTRAIT['name']].current.rectangle(), (-864, 0, 0, 1536))


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.ipc = FakeIPC([PANEL, dict(TV, disabled=True, dpmsStatus=False)])
        self.notifications = patch.object(display, 'notify')
        self.notifications.start()
        self.addCleanup(self.notifications.stop)

    def test_external_activated_and_woken_before_internal_disabled(self):
        ui = FakeMenu(3, 1)
        session = display.Session(self.ipc, ui)
        session.open()
        self.assertEqual(self.ipc.calls[0], (TV['name'],))
        self.assertEqual(self.ipc.calls[1][0], 'dispatch')
        self.assertEqual(self.ipc.calls[2], (PANEL['name'],))
        self.assertTrue(self.ipc.outputs()[TV['name']].usable)
        self.assertEqual(session.committed[0], 'second')

    def test_unplug_sole_external_releases_temporary_rules(self):
        session = display.Session(self.ipc, FakeMenu(3, 1))
        session.open()
        del self.ipc.rows[TV['name']]
        session.hotplug()
        self.assertTrue(self.ipc.outputs()[PANEL['name']].usable)
        self.assertIsNone(session.committed)
        self.assertIn(('reload',), self.ipc.calls)

    def test_confirmation_timeout_and_menu_cancel_restore(self):
        original = self.ipc.outputs()
        for seconds, answer in ((0, None), (15, -1), (15, 0)):
            with self.subTest(seconds=seconds, answer=answer), patch.object(display, 'CONFIRM_SECONDS', seconds):
                menu = FakeMenu(3, answer)
                display.Session(self.ipc, menu).open()
                self.assertTrue(display.matches(display.layout(original), self.ipc.outputs()))
                self.assertEqual(menu.closed, 2)

    def test_partial_ipc_failure_restores_snapshot(self):
        original = self.ipc.outputs()
        self.ipc.fail = True
        with self.assertRaisesRegex(display.DisplayError, 'Partial IPC'):
            display.Session(self.ipc, FakeMenu(3)).open()
        self.assertTrue(display.matches(display.layout(original), self.ipc.outputs()))

    def test_topology_change_while_waiting_for_confirmation(self):
        ipc = self.ipc

        class UnplugMenu(FakeMenu):
            def start(self, *args, **kwargs):
                super().start(*args, **kwargs)
                if self.answer == 1:
                    del ipc.rows[TV['name']]

        session = display.Session(ipc, UnplugMenu(3, 1))
        session.open()
        self.assertTrue(ipc.outputs()[PANEL['name']].usable)
        self.assertIsNone(session.committed)

    def test_successive_projections_restore_independent_settings(self):
        ipc = FakeIPC([PANEL, TV, PORTRAIT])
        # PC, second, duplicate (select TV), and extend.
        session = display.Session(ipc, FakeMenu(0, 1, 3, 0, 1, 1, 0, 1, 2, 1))
        original = ipc.outputs()
        for mode in ('pc', 'second', 'duplicate', 'extend'):
            session.open()
            self.assertEqual(session.committed[0], mode)
        self.assertTrue(display.matches(display.layout(original), ipc.outputs()))

    def test_no_transition_can_disable_every_monitor(self):
        session = display.Session(self.ipc, FakeMenu())
        with self.assertRaisesRegex(display.DisplayError, 'At least one'):
            session.apply({name: display.Setting(False) for name in self.ipc.rows}, self.ipc.outputs())
        self.assertFalse(self.ipc.calls)

    def test_rapid_external_change_invalidates_selection(self):
        ipc = self.ipc

        class StaleMenu(FakeMenu):
            def result(self):
                ipc.rows[PANEL['name']]['y'] = 35
                return super().result()

        with self.assertRaisesRegex(display.DisplayError, 'layout changed'):
            display.Session(ipc, StaleMenu(3)).open()
        self.assertFalse(ipc.calls)

    def test_hyprctl_success_exit_with_error_reply_is_rejected(self):
        process = subprocess.CompletedProcess([], 0, 'Lua error', '')
        with patch.object(subprocess, 'run', return_value=process):
            with self.assertRaisesRegex(display.DisplayError, 'Lua error'):
                display.Hyprland().ok('eval', 'hello()')

    def test_existing_worker_receives_open_without_starting_another_service(self):
        with patch.object(display.socket, 'socket') as sock, patch.object(subprocess, 'run') as run:
            display.request(Path('/runtime/display.sock'), 'hyprixe-display-instance')
        sock.return_value.__enter__.return_value.sendto.assert_called_once()
        run.assert_not_called()


class MenuTests(unittest.TestCase):
    def test_original_icons_rows_and_active_marker(self):
        root = ROOT / 'common/config/hypr/rofi/display-icons'
        rows = display.mode_rows(display.decode_outputs([PANEL, TV]), 'pc', root)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum('Active' in row for row in rows), 1)
        for key, row in zip(display.MODES, rows):
            self.assertIn('&#10;', row)
            icon = Path(row.split('\x1f')[-1])
            self.assertEqual(icon.name, key + '.svg')
            self.assertEqual(ElementTree.parse(icon).getroot().attrib['viewBox'], '0 0 48 48')

    def test_palette_switch_and_rofi_input_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            static = home / 'data/hyprixe/theme/fallback/rofi.rasi'
            dynamic = home / 'cache/hyprixe/theme/current/rofi.rasi'
            static.parent.mkdir(parents=True)
            dynamic.parent.mkdir(parents=True)
            static.touch()
            with patch.dict(display.os.environ, {
                'XDG_CONFIG_HOME': str(home / 'config'), 'XDG_CACHE_HOME': str(home / 'cache'),
                'XDG_DATA_HOME': str(home / 'data'),
            }, clear=True), patch.object(subprocess, 'Popen') as popen:
                menu = display.Menu()
                for palette in (static, dynamic):
                    palette.touch()
                    menu.start([display.row('Extend', 'Description')], 'Display projection', icons=True)
                    args = popen.call_args.args[0]
                    self.assertIn(str(palette), args[args.index('-theme-str') + 1])
                    self.assertIn('-markup-rows', args)
                    self.assertIn('-show-icons', args)
                    popen.return_value.stdin.write.assert_called_with(b'<b>Extend</b>&#10;<small>Description</small>\n')


if __name__ == '__main__':
    unittest.main()

