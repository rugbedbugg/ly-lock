# ly-lock

A Wayland lock screen that is [ly](https://codeberg.org/fairyglade/ly)'s login screen.

ly-lock reads ly's own `config.ini` and draws exactly what ly would draw on your tty: the animation, the key hints, the clock and the box. Lock your session and it looks like you logged out to ly.

ly-lock is not part of ly and is not affiliated with its authors.

## Screenshots

Each background is chosen with `animation` in ly's config.

| `matrix` | `doom` |
| :---: | :---: |
| ![matrix](docs/screenshots/matrix.png) | ![doom](docs/screenshots/doom.png) |
| `colormix` | `gameoflife` |
| ![colormix](docs/screenshots/colormix.png) | ![gameoflife](docs/screenshots/gameoflife.png) |
| `dur_file` (ly's example movie) | `none`, with `bigclock = en` |
| ![dur_file](docs/screenshots/dur_file.png) | ![none](docs/screenshots/none.png) |
| `plankton` | `tokyo` |
| ![plankton](docs/screenshots/plankton.png) | ![tokyo](docs/screenshots/tokyo.png) |

## What it copies from ly

- All six backgrounds: `matrix`, `doom`, `colormix`, `gameoflife`, `dur_file` and `none`, ported step by step from ly 1.4.1, plus `plankton` and `tokyo` procedural 24-bit TrueColor ASCII scenes.
- The layout, labels and colors of every widget, read from your ly config and language file.
- The big clock, battery label, keyboard lock labels, custom `[lbl:]` labels and `[cmd:]` keys.
- The console look. ly-lock draws with your console font from `/etc/vconsole.conf` and maps colors the way the Linux console does. ly's green `0x00FF00` shows as the console's bright green, not as pure green.
- ly's keys: F1 powers off, F2 reboots, F5 and F6 change the brightness, F7 shows the password. Sleep and hibernate keys work when ly's config sets their commands.
- The failed-login cascade after `auth_fails` wrong passwords.

## Differences from ly

- The session and login rows are fixed. They show the session and user ly would preselect for you.
- Focus stays on the password row. Up, Down and Tab do nothing.
- F1 and F2 run `systemctl poweroff` and `systemctl reboot`. ly's own `shutdown_cmd` and `restart_cmd` usually need root.
- Ctrl+C does not quit.

## Requirements

- A compositor with `ext-session-lock-v1` (Hyprland, Sway, niri, river and others).
- GTK 4, gtk4-layer-shell 1.3 or newer, Python 3.10 or newer, PyGObject, NumPy, PyOpenGL and python-pam.
- A PAM service called `ly-lock`. The packages below install it.
- ly itself is optional. Without it ly-lock uses ly's defaults.

## Install

### NixOS

```nix
{
  inputs.ly-lock.url = "github:rugbedbugg/ly-lock";

  outputs = { nixpkgs, ly-lock, ... }: {
    nixosConfigurations.host = nixpkgs.lib.nixosSystem {
      modules = [
        ly-lock.nixosModules.default
        { programs.ly-lock.enable = true; }
      ];
    };
  };
}
```

The module installs ly-lock and its PAM service.

### Arch Linux

Install `ly-lock` from the AUR.

### From source

```sh
pip install .
sudo install -Dm644 pam/ly-lock /etc/pam.d/ly-lock
```

## Use

Run `ly-lock` to lock the session. To lock from hypridle:

```ini
general {
    lock_cmd = ly-lock
}
```

Options:

- `-c`, `--config FILE`: read a different ly config. The default is `/etc/ly/config.ini`, overlaid by `~/.config/ly-lock/config.ini` when present (ignored with `--greeter` or `--no-user-config`).
- `-a`, `--animation NAME`: override `animation` from config (`matrix`, `doom`, `colormix`, `gameoflife`, `dur_file`, `plankton`, `tokyo`, `none`).
- `--preview`: show the lock screen in a normal window without locking. Unlocking closes the window.
- `--wallpaper`: draw only the background animation on the desktop layer (`wlr-layer-shell` background layer), pausing automatically when occluded. Stop any other wallpaper daemon (`swaybg`, `hyprpaper`, `swww`, `mpvpaper`) before starting it so two background surfaces do not overlap.
- `--screenshot PATH`: render one frame headlessly with the CPU renderer and exit. Use `--screenshot-size WxH` (default `1920x1080`) and `--bare` to omit widgets.
- `--bare`: draw only the background animation without widgets (with `--screenshot` or `--preview`).
- `--no-user-config`: ignore `~/.config/ly-lock/config.ini`.
- `--greeter`: be a [greetd](https://sr.ht/~kennylevinsen/greetd/) greeter. See below.
- `--align center|topleft`: place the cell grid when the screen is not a whole number of cells. `center` splits the leftover pixels between the edges. `topleft` leaves them on the right and bottom like a real tty. The default is `center`.

User config (`~/.config/ly-lock/config.ini`):

- Any key from ly's `config.ini` can be overridden here without root permissions (e.g. `animation = tokyo`, `true_color = true`).
- Extra procedural options: `plankton_fps`, `plankton_swell`, `plankton_period`, `plankton_cliff`, `plankton_moon`, `plankton_at`, `plankton_seed`; `tokyo_fps`, `tokyo_density`, `tokyo_at`, `tokyo_wash`, `tokyo_unicode_signs`, `tokyo_seed`.

Environment:

- `LY_LOCK_CONFIG`: path to the base config file (disables user overlay when set).
- `LY_LOCK_USER_CONFIG`: path to the user override file (empty string disables it).
- `LY_LOCK_FONT`: path to a PSF console font to use instead of the one in `/etc/vconsole.conf`.
- `LY_LOCK_RENDERER=cpu`: draw on the CPU instead of with OpenGL.
- `LY_LOCK_ALIGN`: the default for `--align`.

## As a greeter

`ly-lock --greeter` draws the same screen fullscreen in a normal window and logs in through greetd. Run it inside a kiosk compositor. greetd starts the session after ly-lock exits.

```sh
ly-lock --greeter --user alice --session-desktop sway --session-cmd 'sway'
```

- `--user NAME`: the user to log in. The user row shows this name.
- `--session-cmd CMD`: the command greetd starts. ly-lock splits it like a shell would.
- `--session-desktop NAME`: the desktop name. It picks the session row and sets `XDG_SESSION_DESKTOP` and `XDG_CURRENT_DESKTOP`.
- `--done-file PATH`: ly-lock creates this file when greetd accepts the login. A launcher can tell a finished login from a crash with it.

A wrong password shows ly's error and the screen asks again. A prompt other than the password counts as a failed login.

## If it crashes

The session stays locked. Your compositor decides how to recover. On Hyprland, switch to another tty, log in and run:

```sh
hyprctl --instance 0 'keyword misc:allow_session_lock_restore 1'
hyprctl --instance 0 'dispatch exec ly-lock'
```

## Development

```sh
nix develop
pytest
ly-lock --preview
```

To redraw the screenshots after a visual change, pass ly's `res/example.dur` for the `dur_file` shot:

```sh
python tools/screenshots.py docs/screenshots path/to/ly/res/example.dur
```

## License

[WTFPL](LICENSE), the same license as ly.
