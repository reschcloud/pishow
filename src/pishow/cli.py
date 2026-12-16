# SPDX-FileCopyrightText: 2026 Michael Resch
# SPDX-License-Identifier: EUPL-1.2
"""Command line: ``pishow server``, ``pishow display`` and a few admin helpers."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import secrets
import sys

from pishow.paths import default_paths
from pishow.version import VERSION


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",  # journald adds the time
    )


def cmd_passwd(args: argparse.Namespace) -> int:
    from pishow.credentials import CredentialStore, hash_password

    store = CredentialStore(default_paths().credentials_file)
    store.ensure()
    if args.clear:
        # the web interface then asks the first visitor to choose a password (/setup)
        store.update(admin_password="")
        return 0
    if args.stdin:
        password = sys.stdin.readline().strip("\r\n")
        if len(password) < 8:
            print("At least 8 characters.", file=sys.stderr)
            return 1
    elif args.generate:
        if args.if_unset and store.load().admin_password:
            return 0
        alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # nothing to confuse on a screen
        password = "-".join(
            "".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))
        print(password)
    else:
        password = getpass.getpass("New admin password: ")
        if len(password) < 8:
            print("At least 8 characters.", file=sys.stderr)
            return 1
        if getpass.getpass("Repeat: ") != password:
            print("The passwords differ.", file=sys.stderr)
            return 1
    store.update(admin_password=hash_password(password))
    return 0


def cmd_token(args: argparse.Namespace) -> int:
    from pishow.credentials import CredentialStore, new_token

    store = CredentialStore(default_paths().credentials_file)
    creds = store.ensure()
    if args.renew:
        creds = store.update(api_token=new_token())
    print(creds.api_token)
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    from pishow import config, db
    from pishow.indexer import Indexer

    paths = default_paths()
    paths.ensure()
    result = Indexer(paths, db.open_db(paths.database)).scan(config.load(paths.config_file))
    print(result)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """What the display needs, as plain lines (for support and the installer)."""
    import shutil

    from pishow import imaging, system
    from pishow.display import screen

    outputs = screen.connected_outputs()
    print(f"pishow {VERSION}")
    print(f"model:      {system.info(default_paths().data_dir)['model'] or 'unknown'}")
    out = ", ".join(f"card{o.card} {o.connector} {o.mode}" for o in outputs)
    print(f"outputs:    {out or 'none connected'}")
    dri = ", ".join(sorted(os.listdir("/dev/dri"))) if os.path.isdir("/dev/dri") else ""
    print(f"dri:        {dri or 'missing (KMS driver not active?)'}")
    # SDL's kmsdrm driver needs Mesa's EGL, libGL and a DRI driver even without a desktop
    drivers = screen.drm_drivers()
    problems = screen.gl_problems(drivers)
    gl = f"missing {', '.join(problems)} (sudo apt install {screen.GL_PACKAGES})"
    print(f"gpu:        {', '.join(sorted(drivers)) or 'none'}"
          + (f", max {screen.max_texture(drivers)} px" if screen.max_texture(drivers) else ""))
    print(f"gl:         {gl if problems else 'yes'}")
    for o in outputs:
        w, _, h = o.mode.partition("x")
        limit = screen.max_texture(drivers)
        if limit and w.isdigit() and h.isdigit() and max(int(w), int(h.split("i")[0])) > limit:
            print(f"warning:    {o.connector} prefers {o.mode}, more than the GPU can draw; "
                  "pishow picks a smaller mode")
    print(f"cec:        {'yes' if system.cec_available() else 'no'}")
    print(f"rclone:     {shutil.which('rclone') or 'missing'}")
    print(f"heif:       {'yes' if imaging.HEIF else 'no'}")
    sleep = "yes" if system.suspend_available() else (
        "no (Pi 5 family with suspend enabled: raspi-config › Advanced › beta)")
    print(f"sleep:      {sleep}")
    try:
        import pygame

        sdl = ".".join(map(str, pygame.get_sdl_version()))
        print(f"pygame:     {pygame.version.ver} (SDL {sdl})")
    except Exception as exc:
        print(f"pygame:     missing ({exc})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pishow", description="Digital photo frame")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("server", help="web pages, API, sync (pishow-server.service)")
    sub.add_parser("display", help="the slideshow on the screen (pishow-display.service)")
    p = sub.add_parser("passwd", help="set the admin password")
    p.add_argument("--generate", action="store_true", help="generate one and print it")
    p.add_argument("--if-unset", action="store_true", help="only if none is set yet")
    p.add_argument("--stdin", action="store_true", help="read the password from stdin")
    p.add_argument("--clear", action="store_true",
                   help="remove it; the web interface asks for a new one")
    p = sub.add_parser("token", help="print the API token")
    p.add_argument("--renew", action="store_true")
    sub.add_parser("scan", help="index all sources now")
    sub.add_parser("doctor", help="check display, CEC and tools")
    sub.add_parser("version")
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

    if args.command == "server":
        from pishow.server.app import main as server_main

        server_main(default_paths())
        return 0
    if args.command == "display":
        from pishow.display.app import main as display_main

        display_main(default_paths())
        return 0
    if args.command == "version":
        print(VERSION)
        return 0
    handlers = {"passwd": cmd_passwd, "token": cmd_token, "scan": cmd_scan,
                "doctor": cmd_doctor}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
