"""Command-line entry point for ly-lock."""

import argparse
import os
import sys

from . import __version__
from .config import DEFAULT_CONFIG_PATH, load_config, user_config_path
from .screenshot import render_screenshot


def log(message):
    print(f"ly-lock: {message}", file=sys.stderr)


def parse_size(raw):
    parts = raw.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"invalid screenshot size {raw!r}, expected WxH")
    width, height = int(parts[0]), int(parts[1])
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid screenshot size {raw!r}, dimensions must be positive")
    return width, height


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ly-lock",
        description="Lock the screen with ly's login screen.",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=None,
        help=f"ly config file (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "-a",
        "--animation",
        help="override the background animation from config",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="show the lock screen in a normal window without locking",
    )
    parser.add_argument(
        "--wallpaper",
        action="store_true",
        help="draw the animation on the desktop background layer",
    )
    parser.add_argument(
        "--screenshot",
        metavar="PATH",
        help="render one frame to PATH as a PNG and exit without starting GTK",
    )
    parser.add_argument(
        "--screenshot-size",
        metavar="WxH",
        default="1920x1080",
        help="pixel dimensions for --screenshot (default: 1920x1080)",
    )
    parser.add_argument(
        "--bare",
        action="store_true",
        help="draw only the background animation without widgets (with --screenshot or --preview)",
    )
    parser.add_argument(
        "--no-user-config",
        action="store_true",
        help="ignore the user override file in ~/.config/ly-lock/config.ini",
    )
    parser.add_argument(
        "--align",
        choices=("center", "topleft"),
        default=os.environ.get("LY_LOCK_ALIGN", "center"),
        help="where the cell grid sits when it does not fill the screen (default: center)",
    )
    parser.add_argument(
        "--greeter",
        action="store_true",
        help="log in through greetd instead of unlocking: draw fullscreen and start --session-cmd",
    )
    parser.add_argument("--user", help="the user to log in (default: the current user)")
    parser.add_argument("--session-cmd", help="the command greetd starts after login (with --greeter)")
    parser.add_argument("--session-desktop", help="the session's desktop name, such as hyprland-uwsm")
    parser.add_argument("--done-file", help="create this file once greetd accepts the login (with --greeter)")
    parser.add_argument("-v", "--version", action="version", version=f"ly-lock {__version__}")
    return parser


def resolve_config(args):
    explicit = args.config is not None or bool(os.environ.get("LY_LOCK_CONFIG"))
    config_path = args.config or os.environ.get("LY_LOCK_CONFIG") or DEFAULT_CONFIG_PATH
    args.config = config_path
    user_path = None if (explicit or args.greeter or args.no_user_config) else user_config_path()
    config, warnings = load_config(config_path, user_path=user_path)
    if args.animation:
        config.values["animation"] = args.animation
    return config, warnings


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    modes = sum(bool(x) for x in (args.greeter, args.preview, args.wallpaper, args.screenshot))
    if modes > 1:
        parser.error("--greeter, --preview, --wallpaper, and --screenshot are mutually exclusive")
    if args.greeter and not (args.user and args.session_cmd):
        parser.error("--greeter needs --user and --session-cmd")
    if args.bare and not (args.screenshot or args.preview or args.wallpaper):
        parser.error("--bare requires --screenshot or --preview")

    config, warnings = resolve_config(args)
    if args.screenshot:
        for w in warnings:
            log(w)
        try:
            width, height = parse_size(args.screenshot_size)
            render_screenshot(
                config,
                args.screenshot,
                width=width,
                height=height,
                bare=args.bare,
                center=args.align != "topleft",
                log=log,
            )
        except (OSError, ValueError) as err:
            log(str(err))
            return 1
        return 0

    from .app import App

    try:
        app = App(args, config, warnings)
    except (OSError, ValueError) as err:
        log(str(err))
        return 1
    return app.run()
