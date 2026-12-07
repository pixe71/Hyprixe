#!/usr/bin/env python3
"""Use the real BlueZ daemon in an isolated guest with two btvirt controllers."""

import argparse
import os
from pathlib import Path
import sys
import time

from gi.repository import Gio, GLib


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'common/locale'), str(ROOT / 'common/local/share/hyprixe/bluetooth')]
from bt_backend import BlueZ


def wait(condition, description, timeout=15):
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if condition():
            return
        time.sleep(.01)
    raise RuntimeError(description)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--isolated-vhci', action='store_true', required=True,
                        help='confirm that all adapters belong to a disposable btvirt guest')
    parser.parse_args()
    if os.geteuid() == 0:
        parser.error('run the Bluetooth client as a regular user')

    clients = [BlueZ(Gio, GLib, lambda _state: None, lambda _request: None) for _ in range(2)]
    first, second = clients
    for client in clients:
        client.start()
    try:
        wait(lambda: all(len(client.state.adapters) == 2 for client in clients),
             'Expected two virtual controller objects.')
        left, right = first.state.adapters
        baseline = {adapter.path: adapter for adapter in first.state.adapters}

        def find(path):
            return next(adapter for adapter in first.state.adapters if adapter.path == path)

        def change(kind, path, value):
            outcome = []
            first.change(kind, path, value, outcome.append)
            wait(lambda: outcome, f'{kind} did not finish')
            assert outcome == [None], (kind, path, outcome)

        try:
            for path in baseline:
                change('power', path, True)
                wait(lambda: find(path).powered, 'Powered property did not update.')
            change('pairable', right.path, True)
            change('visibility', right.path, True)
            wait(lambda: find(right.path).pairable and find(right.path).discoverable,
                 'Pairable or Discoverable property did not update.')
            scan_result = []
            first.scan(left.path, scan_result.append)
            wait(lambda: scan_result, 'The first virtual scan did not start.')
            assert scan_result == [None], scan_result
            second.scan(left.path, scan_result.append)
            wait(lambda: first.owned_scan == second.owned_scan == left.path and find(left.path).discovering,
                 'BlueZ did not give both clients a discovery session.')
            assert scan_result == [None, None], scan_result
            wait(lambda: any(d.adapter == left.path and d.address == right.address for d in first.state.devices),
                 'Discovery did not report the second virtual controller.')
            first.stop_scan()
            wait(lambda: not first.owned_scan, 'First client did not release its scan.')
            assert find(left.path).discovering, 'Stopping one client stopped another client’s scan.'
            second.stop_scan()
            wait(lambda: not find(left.path).discovering, 'The last scan did not stop.')
            peer = next(d for d in first.state.devices if d.adapter == left.path and d.address == right.address)
            change('trust', peer.path, True)
            wait(lambda: any(d.path == peer.path and d.trusted for d in first.state.devices),
                 'Device trust property did not update.')
            change('forget', peer.path, None)
            wait(lambda: all(d.path != peer.path for d in first.state.devices), 'BlueZ kept the removed object.')
            change('power', left.path, False)
            wait(lambda: not find(left.path).powered, 'The controller did not turn off.')
        finally:
            for client in clients:
                client.stop_scan()
            for path, saved in baseline.items():
                if find(path).powered:
                    change('visibility', path, saved.discoverable)
                    change('pairable', path, saved.pairable)
                change('power', path, saved.powered)
        print('BlueZ: virtual discovery, independent scan ownership, adapter settings, trust and removal passed.')
    finally:
        closed = []
        for client in clients:
            client.close(lambda: closed.append(True))
        wait(lambda: len(closed) == len(clients), 'Bluetooth client cleanup did not complete.')


if __name__ == '__main__':
    main()
