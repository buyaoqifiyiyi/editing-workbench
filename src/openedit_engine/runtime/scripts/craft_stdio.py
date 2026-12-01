"""Expose the native Craft MCP stream headlessly or through an existing desktop bridge."""
import argparse
import subprocess

from openedit_engine.api import craft_session_command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('filmcraft', 'effectcraft'), required=True)
    parser.add_argument('--project')
    parser.add_argument('--data-dir', help='FilmCraft headless profile directory')
    parser.add_argument('--bridge-port', type=int, help='Local control port of an already running desktop')
    parser.add_argument('--autosave', action='store_true', help='Keep recovery checkpoints in headless EffectCraft')
    args = parser.parse_args()
    try:
        command = craft_session_command(args.backend, args.project, args.data_dir, args.bridge_port,
                                        autosave=args.autosave)
        return subprocess.call(command)
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
