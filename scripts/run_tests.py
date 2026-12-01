"""Run common regressions separately from supported platform integration tests."""
import argparse
from pathlib import Path
import shutil
import sys
import unittest
from profile_checks import registry

ROOT = Path(__file__).resolve().parents[1]


def missing_test_dependencies():
    missing = [name for name in ('bash', 'jq', 'flock') if shutil.which(name) is None]
    try:
        import PIL.Image
    except ImportError:
        missing.append(f'Pillow (PIL for {sys.executable})')
    return missing


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def select(tests, profiles, group):
    modules = {module: name for name, data in profiles.items() for module in data.get('tests', [])}
    for test in tests:
        platform = getattr(test, 'PLATFORM', modules.get(test.__class__.__module__))
        if (group == 'common' and platform is None) or group == platform:
            yield test


def python_profile_groups(profiles, selected=None):
    return [name for name, data in profiles.items()
            if (selected is None or name == selected) and data['status'] == 'supported' and data.get('tests')]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('group')
    args = parser.parse_args()
    profiles = registry(ROOT)
    if args.group != 'common' and args.group not in profiles:
        parser.error('Unknown test group')
    if args.group != 'common' and profiles[args.group]['status'] == 'planned':
        print('SKIPPED: planned profile has no implementation: ' + args.group)
        return 0
    if args.group != 'common' and not python_profile_groups(profiles, args.group):
        parser.error('This profile uses Flake integration checks; run nix flake check')
    missing = missing_test_dependencies()
    if missing:
        print('Missing Core test dependencies: ' + ', '.join(missing), file=sys.stderr)
        return 1
    tests = flatten(unittest.defaultTestLoader.discover(str(ROOT / 'tests')))
    chosen = list(select(tests, profiles, args.group))
    if not chosen:
        parser.error('Required test group is empty')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(chosen))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
