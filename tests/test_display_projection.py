from dataclasses import replace
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'common/local/bin/hyprixe-display'
loader = importlib.machinery.SourceFileLoader('hyprixe_display', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
display = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = display
loader.exec_module(display)


def head(name, mid, *, mode=(1920, 1080, 60), x=0, y=0, scale=1, transform=0,
         enabled=True, mirror='none', available=None, powered=True, physical=(0, 0)):
    width, height, hz = mode
    return dict(name=name, id=mid, description=f'Maker {name}', serial=mid,
                disabled=not enabled, mirrorOf=mirror, width=width, height=height,
                refreshRate=hz, x=x, y=y, scale=scale, transform=transform,
                dpmsStatus=powered, physicalWidth=physical[0], physicalHeight=physical[1],
                availableModes=[f'{width}x{height}@{hz:.2f}Hz'] if available is None else available)


PANEL = head('eDP-5', 42, mode=(2880, 1800, 90), scale=1.5)
TV = head('HDMI-A-8', 3, x=1920, mode=(3840, 2160, 59.94), scale=2,
          available=['3840x2160@59.94Hz', '1920x1200@60.00Hz', '1920x1200@75.00Hz'])
PORTRAIT = head('DP-9', 7, x=-864, mode=(1920, 1080, 144), scale=1.25, transform=1)
# The 4K scale is valid there but cannot divide the common Full HD height.
FULL_HD = head('eDP-1', 0, mode=(1920, 1080, 60.003), scale=1.5)
UHD = head('HDMI-A-1', 3, x=1280, mode=(3840, 2160, 75), scale=3.2,
           available=['3840x2160@75.00Hz', '1920x1080@59.94Hz'])
HI_DPI = dict(UHD, name='eDP-1', id=0, serial=0, x=0)
QHD = head('HDMI-A-1', 3, x=1200, mode=(2560, 1440, 100), scale=1.25,
           available=['2560x1440@100.00Hz', '1920x1080@60.00Hz'])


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

    def test_reported_nixos_pair_keeps_highest_supported_16_10_timing(self):
        source = head('eDP-1', 0, mode=(1920, 1200, 60.003), scale=1.5)
        # Only the active HDMI refresh was supplied. The remaining timings
        # here represent the listed geometries and are used for aspect tests.
        target = head('HDMI-A-1', 1, mode=(1680, 1050, 59.883), mirror='0', available=[
            '1920x1080@60.00Hz', '1600x1200@60.00Hz', '1680x1050@59.88Hz',
            '1440x900@60.00Hz', '1280x1024@60.00Hz', '1280x960@60.00Hz',
            '1280x720@60.00Hz', '1152x720@60.00Hz', '1024x768@60.00Hz',
        ])
        outputs = display.decode_outputs([source, target])
        result = self.plan('duplicate', outputs, source['name'], target['name'])
        self.assertEqual(result[source['name']].mode, display.Mode(1920, 1200, 60.003))
        self.assertEqual(result[source['name']].logical_size(), (1280, 800))
        self.assertEqual(result[target['name']].mode, display.Mode(1680, 1050, 59.88))
        self.assertEqual(result[target['name']].logical_size(), (1680, 1050))
        self.assertTrue(display.matches(result, outputs))

    def test_highest_shared_resolution_preserves_each_refresh_and_valid_scale(self):
        source = head('DP-2', 0, mode=(2560, 1440, 144), scale=2,
                      available=['2560x1440@60.00Hz', '1920x1080@144.00Hz', '2560x1440@144.00Hz'])
        target = head('HDMI-A-3', 1, mode=(1920, 1080, 59.94), x=1280, scale=1.25,
                      available=['1920x1080@59.94Hz', '2560x1440@59.94Hz', '2560x1440@75.00Hz'])
        outputs = display.decode_outputs([source, target])
        result = self.plan('duplicate', outputs, source['name'], target['name'])
        self.assertEqual(result[source['name']].mode, display.Mode(2560, 1440, 144))
        self.assertEqual(result[target['name']].mode, display.Mode(2560, 1440, 59.94))
        self.assertEqual(result[source['name']].logical_size(), (1280, 720))
        self.assertEqual(result[target['name']].logical_size(), (2048, 1152))

    def test_full_hd_and_uhd_use_common_physical_pixels_with_independent_clocks(self):
        outputs = display.decode_outputs([FULL_HD, UHD])
        result = self.plan('duplicate', outputs, FULL_HD['name'], UHD['name'])
        self.assertEqual(result[FULL_HD['name']].mode, display.Mode(1920, 1080, 60))
        self.assertEqual(result[UHD['name']].mode, display.Mode(1920, 1080, 59.94))
        self.assertEqual(result[FULL_HD['name']].scale, 1.5)
        self.assertEqual(result[UHD['name']].scale, 1)

    def test_same_resolution_and_different_scales_need_no_mode_change(self):
        target = head('HDMI-A-3', 1, mode=(1920, 1080, 59.94), x=1280)
        outputs = display.decode_outputs([FULL_HD, target])
        result = self.plan('duplicate', outputs, FULL_HD['name'], target['name'])
        self.assertTrue(result[FULL_HD['name']].matches(outputs[FULL_HD['name']].current))
        self.assertTrue(replace(result[target['name']], mirror='').matches(outputs[target['name']].current))

    def test_physical_16_9_panel_uses_16_9_timing_with_a_16_10_source(self):
        target = head('HDMI-A-3', 1, mode=(1680, 1050, 59.883), physical=(531, 299),
                      available=['1920x1080@60.00Hz', '1680x1050@59.88Hz'])
        outputs = display.decode_outputs([PANEL, target])
        result = self.plan('duplicate', outputs, PANEL['name'], target['name'])
        self.assertEqual(result[PANEL['name']].mode, display.Mode(2880, 1800, 90))
        self.assertEqual(result[target['name']].mode, display.Mode(1920, 1080, 60))

    def test_known_panel_aspect_prevents_a_common_timing_that_the_panel_could_stretch(self):
        source = dict(PANEL, physicalWidth=302, physicalHeight=189,
                      availableModes=[*PANEL['availableModes'], '1920x1080@60.00Hz'])
        target = head('HDMI-A-3', 1, x=1920, physical=(531, 299))
        outputs = display.decode_outputs([source, target])
        result = self.plan('duplicate', outputs, source['name'], target['name'])
        self.assertEqual(result[source['name']].mode, display.Mode(2880, 1800, 90))
        self.assertEqual(result[target['name']].mode, display.Mode(1920, 1080, 60))

    def test_no_common_resolution_or_aspect_retains_available_timings(self):
        target = head('HDMI-A-3', 1, mode=(1600, 1200, 60.01))
        for available in (target['availableModes'], [], ['1920x0@60.00Hz', '1600x1200@0.00Hz']):
            with self.subTest(available=available):
                outputs = display.decode_outputs([PANEL, dict(target, availableModes=available)])
                result = self.plan('duplicate', outputs, PANEL['name'], target['name'])
                self.assertEqual(result[PANEL['name']].mode, display.Mode(2880, 1800, 90))
                self.assertEqual(result[target['name']].mode, display.Mode(1600, 1200, 60.01))

    def test_resolution_matching_uses_pixel_geometry_after_rotation(self):
        target = head('HDMI-A-3', 1, mode=(1080, 1920, 60), physical=(300, 530))
        outputs = display.decode_outputs([PORTRAIT, target])
        result = self.plan('duplicate', outputs, PORTRAIT['name'], target['name'])
        for setting in result.values():
            self.assertEqual(setting.mode.rotated(setting.transform), (1080, 1920))
        self.assertEqual(result[PORTRAIT['name']].transform, 1)

    def test_mirror_reference_accepts_id_zero_and_text(self):
        for mirror in (0, '0', FULL_HD['name']):
            with self.subTest(mirror=mirror):
                outputs = display.decode_outputs([dict(FULL_HD, mirrorOf=None), dict(UHD, mirrorOf=mirror)])
                self.assertEqual(outputs[UHD['name']].current.mirror, FULL_HD['name'])
                self.assertEqual(display.current_mode(outputs), 'duplicate')

    def test_rounded_fractional_scale(self):
        output = display.decode_outputs([head('DP-7', 7, scale=1.33)])['DP-7']
        self.assertAlmostEqual(output.current.scale, 4 / 3)
        self.assertEqual(output.current.rectangle(), (0, 0, 1440, 810))
        self.assertTrue(output.current.matches(replace(output.current, scale=1.33)))
        self.assertFalse(output.current.matches(replace(output.current, scale=1.34)))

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

    def test_leaving_duplicate_restores_source_and_target_independent_settings(self):
        ipc = FakeIPC([HI_DPI, QHD])
        original = ipc.outputs()
        # Duplicate, PC screen only, Second screen only, Extend.
        session = display.Session(ipc, FakeMenu(1, 1, 0, 1, 3, 1, 2, 1))
        session.open()
        mirror = ipc.outputs()
        self.assertEqual(mirror[HI_DPI['name']].current.mode, display.Mode(1920, 1080, 59.94))
        self.assertEqual(mirror[HI_DPI['name']].current.scale, 1)
        self.assertEqual(mirror[QHD['name']].current.mode, display.Mode(1920, 1080, 60))
        for mode, name in (('pc', HI_DPI['name']), ('second', QHD['name'])):
            session.open()
            self.assertEqual(session.committed[0], mode)
            self.assertEqual(ipc.outputs()[name].current, original[name].current)
        session.open()
        self.assertEqual(display.layout(ipc.outputs()), display.layout(original))

    def test_extend_restores_timing_of_mirror_that_started_disabled(self):
        ipc = FakeIPC([FULL_HD, dict(UHD, disabled=True, x=0)])
        original = ipc.outputs()[UHD['name']].current
        session = display.Session(ipc, FakeMenu(1, 1, 2, 1))
        session.open()
        self.assertEqual(ipc.outputs()[UHD['name']].current.scale, 1)
        session.open()
        self.assertEqual(ipc.outputs()[UHD['name']].current, replace(original, enabled=True, position=(1280, 0)))

    def test_duplicate_timeout_restores_changed_timings_and_scales_after_15_seconds(self):
        ipc = FakeIPC([HI_DPI, QHD])
        original = ipc.outputs()
        elapsed = 0

        class NoConfirmation(FakeMenu):
            def start(menu, rows, *_args, **kwargs):
                super().start(rows)
                if len(rows) == 2:
                    self.assertEqual(kwargs['countdown'], (elapsed, elapsed + 15))
                    self.assertEqual(ipc.outputs()[HI_DPI['name']].current.scale, 1)
                    self.assertEqual(ipc.outputs()[QHD['name']].current.mirror, HI_DPI['name'])

            def close(menu):
                if menu.answer is None:
                    self.assertEqual(display.layout(ipc.outputs()), display.layout(original))
                super().close()

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        session = display.Session(ipc, NoConfirmation(1, None))
        with patch.object(display.time, 'monotonic', side_effect=lambda: elapsed), \
                patch.object(display.time, 'sleep', side_effect=advance):
            session.open()
        self.assertGreaterEqual(elapsed, 15)
        self.assertLess(elapsed, 15.21)
        self.assertIsNone(session.committed)
        self.assertEqual(display.layout(ipc.outputs()), display.layout(original))

    def test_accept_at_deadline_cannot_keep_the_changes(self):
        ipc = FakeIPC([HI_DPI, QHD])
        original = display.layout(ipc.outputs())
        now = 12.0

        class LateConfirmation(FakeMenu):
            def result(menu):
                nonlocal now
                if menu.answer == 1 and ipc.outputs()[QHD['name']].current.mirror:
                    now += 15
                return menu.answer

        with patch.object(display.time, 'monotonic', side_effect=lambda: now):
            session = display.Session(ipc, LateConfirmation(1, 1))
            session.open()
        self.assertIsNone(session.committed)
        self.assertEqual(display.layout(ipc.outputs()), original)

    def test_hdmi_unplug_restores_duplicate_source_during_and_after_confirmation(self):
        for confirmed in (False, True):
            with self.subTest(confirmed=confirmed):
                ipc = FakeIPC([HI_DPI, QHD])
                panel, hdmi = HI_DPI['name'], QHD['name']
                original = ipc.outputs()[panel].current
                # The host default differs from the pre-Duplicate live timing.
                ipc.base[panel]['refreshRate'] = 60

                class UnplugMenu(FakeMenu):
                    def start(self, rows, *_args, **_kwargs):
                        super().start(rows)
                        if len(rows) == 2 and not confirmed:
                            del ipc.rows[hdmi]

                session = display.Session(ipc, UnplugMenu(1, 1))
                session.open()
                if confirmed:
                    self.assertEqual(session.committed[0], 'duplicate')
                    del ipc.rows[hdmi]
                    session.hotplug()
                self.assertIsNone(session.committed)
                self.assertTrue(ipc.outputs()[panel].usable)
                self.assertEqual(ipc.outputs()[panel].current, original)
                self.assertIn(('reload',), ipc.calls)

    def test_duplicate_rolls_back_if_compositor_applies_different_timing(self):
        class WrongTimingIPC(FakeIPC):
            def apply(self, changes, outputs):
                super().apply(changes, outputs)
                for name, setting in changes.items():
                    if setting.mirror:
                        self.rows[name]['refreshRate'] = self.base[name]['refreshRate']

        ipc = WrongTimingIPC([HI_DPI, QHD])
        original = ipc.outputs()
        session = display.Session(ipc, FakeMenu(1))
        with patch.object(display.time, 'monotonic', side_effect=range(100)):
            with self.assertRaisesRegex(display.DisplayError, 'did not apply'):
                session.open()
        self.assertEqual(display.layout(ipc.outputs()), display.layout(original))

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

    def test_interrupted_worker_restores_pending_snapshot_on_startup(self):
        ipc = FakeIPC([HI_DPI, QHD])
        before = ipc.outputs()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'projection.json'
            old = display.Session(ipc, FakeMenu(), state_path=path)
            old.remember(before)
            old.record((display.topology(before), display.layout(before)), None)
            old.apply(display.projection('duplicate', before, HI_DPI['name'], QHD['name'],
                                         old.remembered(before)), before)
            self.assertEqual(display.current_mode(ipc.outputs()), 'duplicate')

            new = display.Session(ipc, FakeMenu(), state_path=path)
            new.hotplug()
            self.assertEqual(display.layout(ipc.outputs()), display.layout(before))
            self.assertIsNone(json.loads(path.read_text(encoding='utf-8'))['pending'])

    def test_replacement_retains_confirmed_duplicate_and_its_original_timings(self):
        ipc = FakeIPC([HI_DPI, QHD])
        before = ipc.outputs()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'projection.json'
            old = display.Session(ipc, FakeMenu(1, 1), state_path=path)
            old.open()
            mirror = ipc.outputs()

            new = display.Session(ipc, FakeMenu(2, 1), state_path=path)
            new.hotplug()
            self.assertEqual(new.committed[0], 'duplicate')
            self.assertEqual(display.layout(ipc.outputs()), display.layout(mirror))
            new.open()
            self.assertEqual(display.layout(ipc.outputs()), display.layout(before))


class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.endpoint = Path(directory.name) / 'hyprixe-display-test.sock'
        self.unit = self.endpoint.stem
        self.digest = display.sha256(SCRIPT.read_bytes()).hexdigest()
        self.description = 'Hyprixe display worker ' + self.digest
        self.fcntl = Mock(LOCK_EX=2)
        linux = patch.dict(sys.modules, {'fcntl': self.fcntl})
        linux.start()
        self.addCleanup(linux.stop)

    def test_existing_current_worker_receives_open_without_restart(self):
        status = {'Description': self.description, 'ActiveState': 'active'}
        with patch.object(display, 'worker_status', return_value=status), \
                patch.object(display, 'send_open', return_value=True) as send, \
                patch.object(subprocess, 'run') as run:
            display.request(self.endpoint, self.unit)
        send.assert_called_once_with(self.endpoint)
        self.fcntl.flock.assert_called_once()
        run.assert_not_called()

    def test_stop_collect_and_start_replacement_without_contacting_legacy_socket(self):
        active = {'Description': 'Old worker', 'ActiveState': 'active'}
        stopped = dict(active, ActiveState='inactive')
        with patch.object(display, 'worker_status', side_effect=[active, stopped, None]), \
                patch.object(display, 'send_open') as send, \
                patch.object(display, 'remove_orphan') as cleanup, \
                patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            display.request(self.endpoint, self.unit)
        send.assert_not_called()
        cleanup.assert_called_once_with(self.endpoint)
        stop, start = [call.args[0] for call in run.call_args_list]
        self.assertEqual(stop, ['systemctl', '--user', 'stop', self.unit + '.service'])
        self.assertIn('--unit=' + self.unit, start)
        self.assertIn('--description=' + self.description, start)
        self.assertIn('--service-type=notify', start)
        self.assertEqual(start[-2:], [str(SCRIPT), self.digest])

    def test_stop_error_blocks_replacement_and_preserves_socket(self):
        active = {'Description': 'Old worker', 'ActiveState': 'active'}
        failed = subprocess.CompletedProcess([], 1, '', 'Stop failed')
        with patch.object(display, 'worker_status', return_value=active), \
                patch.object(display, 'remove_orphan') as cleanup, \
                patch.object(subprocess, 'run', return_value=failed) as run:
            with self.assertRaisesRegex(display.DisplayError, 'Stop failed'):
                display.request(self.endpoint, self.unit)
        run.assert_called_once()
        cleanup.assert_not_called()

    def test_a_legacy_unit_winning_the_start_race_is_rechecked_and_stopped(self):
        active = {'Description': 'Old worker', 'ActiveState': 'active'}
        busy = subprocess.CompletedProcess([], 1, '', 'Unit already exists')
        ok = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(display, 'worker_status', side_effect=[None, active, active, None]), \
                patch.object(display, 'send_open') as send, \
                patch.object(subprocess, 'run', side_effect=[busy, ok, ok]) as run:
            display.request(self.endpoint, self.unit)
        send.assert_not_called()
        self.assertEqual([call.args[0][0] for call in run.call_args_list],
                         ['systemd-run', 'systemctl', 'systemd-run'])

    def test_bootstrap_refuses_bytes_changed_at_same_install_path(self):
        path = self.endpoint.with_suffix('.py')
        path.write_text('raise RuntimeError("unexpected worker execution")\n', encoding='utf-8')
        result = subprocess.run([sys.executable, '-c', display.LOAD_WORKER, str(path), self.digest],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('hyprixe-display changed while the worker was starting.', result.stderr)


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
                    self.assertEqual(args[args.index('-theme-str') + 1],
                                     '@import ' + json.dumps(str(palette), ensure_ascii=False))
                    self.assertIn('-markup-rows', args)
                    self.assertIn('-show-icons', args)
                    self.assertNotIn('-hyprixe-display-countdown', args)
                    popen.return_value.stdin.write.assert_called_with(b'<b>Extend</b>&#10;<small>Description</small>\n')
                    menu.start([display.row('Restore'), display.row('Keep')], 'Keep this display layout?',
                               lines=2, monitor='DP-1', countdown=(12.5, 27.5))
                    args = popen.call_args.args[0]
                    self.assertEqual(args[args.index('-hyprixe-display-countdown') + 1], '12500000:27500000')
                    self.assertEqual(args[args.index('-theme-str') + 1],
                                     '@import ' + json.dumps(str(palette), ensure_ascii=False))
                    self.assertIn('-sync', args)


if __name__ == '__main__':
    unittest.main()

