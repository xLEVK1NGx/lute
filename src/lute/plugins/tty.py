import re
import shutil
import subprocess
import sys

import lute.config as config
from lute.plugins.base import Plugin
from lute.rich_config import print


class TtyPlugin(Plugin):
    """ Linux virtual console palette plugin. """
    display_name = "TTY"
    name = "tty"
    version = "2.0.0"

    def __init__(self):
        self.apply = False

    def detect(self) -> bool:
        return sys.platform.startswith("linux")

    def is_plugged_in(self) -> bool:
        return True

    def allowed(self):
        applied = config.Config.load().applied_fields
        base = applied.get("defaults", {}).get("colors", False)
        app = applied.get("per_app", {}).get(self.name, {}).get("colors")
        if isinstance(base, dict):
            base = base.get("terminal_ansi", base.get("enabled", False))
        if isinstance(app, dict):
            return app.get("terminal_ansi", app.get("enabled", base)) is True
        return (app if isinstance(app, bool) else base) is True

    def generate_variables(self, theme) -> None:
        self.apply = False
        self.write_palette(theme)
        self.apply = True

    def generate_overrides(self, theme) -> None:
        self.apply = False
        if self.allowed():
            self.write_palette(theme)
            self.apply = True

    def write_palette(self, theme):
        """ setvtrgb accepts three rows of sixteen decimal RGB values. """
        colors = []
        for index in range(16):
            value = theme.apps.terminal_emulator.colors.ansi[str(index)]
            if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                raise ValueError(f"TTY ANSI color {index} must be a six-digit RGB color")
            colors.append(tuple(int(value[offset:offset + 2], 16) for offset in (1, 3, 5)))
        path = config.xdg_config_home() / "vtrgb"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(",".join(str(color[channel]) for color in colors) + "\n" for channel in range(3)), encoding="utf-8")

    def refresh(self, quiet=True) -> None:
        if not self.apply:
            return
        executable = shutil.which("setvtrgb", path="/usr/bin:/bin")
        if not executable:
            raise RuntimeError("setvtrgb was not found; install the kbd package")
        path = config.xdg_config_home() / "vtrgb"

        # systemd parses its own quoting and expands percent specifiers.
        def unit_arg(value):
            value = str(value)
            if any(char in value for char in "\n\r\0"):
                raise ValueError("TTY palette path cannot contain a newline or NUL")
            return '"' + value.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"') + '"'

        unit = ("[Unit]\nDescription=Apply LUTE virtual console colors\n"
                "After=systemd-vconsole-setup.service\n\n"
                "[Service]\nType=oneshot\n"
                f"ExecStart={unit_arg(executable)} -C /dev/tty0 {unit_arg(path)}\n\n"
                "[Install]\nWantedBy=multi-user.target\n")
        print("[notice]TTY needs sudo to apply the palette and enable its boot service.")
        subprocess.run(["sudo", "tee", "/etc/systemd/system/lute-vtrgb.service"], input=unit, text=True,
                       stdout=subprocess.DEVNULL, check=True)
        subprocess.run(["sudo", "systemctl", "daemon-reload"], check=True)
        subprocess.run(["sudo", "systemctl", "enable", "lute-vtrgb.service"], check=True)
        subprocess.run(["sudo", executable, "-C", "/dev/tty0", str(path)], check=True)

    def help_install(self, ez_mode=False) -> None:
        print("[instruction]Install kbd to apply the generated TTY palette with setvtrgb.")
