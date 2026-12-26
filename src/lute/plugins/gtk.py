import re
import subprocess

import lute.config as config
from lute.plugins.base import Plugin
from lute.rich_config import print
from lute.theme import Theme, ThemeNode


class GtkPlugin(Plugin):
    """ Plugin for GTK 3 and GTK 4. """
    display_name = "GTK"
    name = "gtk"
    version = "2.0.0"

    def __init__(self):
        self.preference = None

    def detect(self) -> bool:
        # GTK apps may be installed in sandboxes without host development tools.
        return True

    def is_plugged_in(self) -> bool:
        for version in ("gtk-3.0", "gtk-4.0"):
            path = config.xdg_config_home() / version / "gtk.css"
            try:
                if re.search(r'@import\s+(?:url\s*\(\s*)?["\']lute-generated\.css["\']', path.read_text(encoding="utf-8")):
                    return True
            except (OSError, UnicodeError):
                pass
        return False

    def allowed(self, applied_fields):
        """ Check whether GTK UI colors may be applied in overrides mode. """
        base = applied_fields.get("defaults", {}).get("colors", False)
        app = applied_fields.get("per_app", {}).get(self.name, {}).get("colors")
        if isinstance(base, dict):
            base = base.get("ui", base.get("enabled", False))
        if isinstance(app, dict):
            return app.get("ui", app.get("enabled", base)) is True
        return (app if isinstance(app, bool) else base) is True

    def color_values(self, theme):
        """ Collect GTK-relevant colors for custom stylesheets. """
        values = {}

        def collect(value, path):
            if isinstance(value, ThemeNode):
                value = vars(value)
            if isinstance(value, dict):
                for name, child in value.items():
                    if name != "per_app":
                        collect(child, path + (str(name).replace("-", "_"),))
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    collect(child, path + (str(index),))
            elif isinstance(value, str) and re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", value):
                values["lute_" + "_".join(path)] = value

        collect(theme.colors, ("colors",))
        collect(theme.UI, ("ui",))
        collect(theme.apps.gui_toolkit, ("gui_toolkit",))
        return values

    def css_color(self, color):
        """ Use rgba() for alpha colors, including on older GTK versions. """
        if not isinstance(color, str) or not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", color):
            return None
        digits = color[1:]
        if len(digits) not in (4, 8):
            return color
        if len(digits) == 4:
            digits = "".join(char * 2 for char in digits)
        red, green, blue, alpha = (int(digits[index:index + 2], 16) for index in (0, 2, 4, 6))
        return f"rgba({red}, {green}, {blue}, {alpha / 255:.6f})"

    def generate_variables(self, theme: Theme) -> None:
        """ Export named colors and remember the light/dark preference. """
        scheme = theme.metadata["gtk-color-scheme"]
        self.preference = {"dark": "prefer-dark", "light": "prefer-light"}.get(scheme)
        self.write_css(theme, overrides=False, allowed=True)

    def generate_overrides(self, theme: Theme) -> None:
        """ Generate permitted GTK colors and remember the light/dark preference. """
        permitted = self.allowed(config.Config.load().applied_fields)
        scheme = theme.metadata["gtk-color-scheme"]
        self.preference = {"dark": "prefer-dark", "light": "prefer-light"}.get(scheme) if permitted else None
        self.write_css(theme, overrides=True, allowed=permitted)

    def write_css(self, theme, overrides, allowed):
        scheme = theme.metadata["gtk-color-scheme"]
        colors = self.color_values(theme) if allowed else {}
        gui = theme.apps.gui_toolkit.colors
        semantic = theme.colors.semantic
        # GTK 3 and older GTK 4 themes use named colors. Newer libadwaita
        # versions also use CSS custom properties; those go in a separate file.
        aliases = {
            "theme_bg_color": gui.background.base,
            "theme_fg_color": gui.foreground.base,
            "theme_base_color": gui.surface.base,
            "theme_text_color": gui.foreground.base,
            "theme_selected_bg_color": gui.selection.base,
            "theme_selected_fg_color": gui.foreground.base,
            "window_bg_color": gui.background.base,
            "window_fg_color": gui.foreground.base,
            "view_bg_color": gui.surface.base,
            "view_fg_color": gui.foreground.base,
            "headerbar_bg_color": gui.surface.base,
            "headerbar_fg_color": gui.foreground.base,
            "sidebar_bg_color": gui.surface.base,
            "sidebar_fg_color": gui.foreground.base,
            "card_bg_color": gui.surface.base,
            "card_fg_color": gui.foreground.base,
            "dialog_bg_color": gui.background.base,
            "dialog_fg_color": gui.foreground.base,
            "popover_bg_color": gui.surface.base,
            "popover_fg_color": gui.foreground.base,
            "accent_bg_color": gui.accent.base,
            "accent_fg_color": gui.foreground.base,
            "accent_color": gui.accent.base,
            "error_color": semantic.error.base,
            "warning_color": semantic.warning.base,
            "success_color": semantic.success.base,
        } if overrides and allowed else {}

        for version in ("gtk-3.0", "gtk-4.0"):
            folder = config.xdg_config_home() / version
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "lute-generated.css"
            with path.open("w", encoding="utf-8") as lgf:
                lgf.write("/* AUTO-GENERATED BY LUTE; GTK color scheme: " + str(scheme) + " */\n")
                for name, value in colors.items():
                    lgf.write(f"@define-color {name} {self.css_color(value)};\n")
                for name, value in aliases.items():
                    value = self.css_color(value)
                    if value is not None:
                        lgf.write(f"@define-color {name} {value};\n")

            if version == "gtk-4.0":
                # This file is opt-in: CSS custom properties need GTK >= 4.16.
                path = folder / "lute-generated-modern.css"
                with path.open("w", encoding="utf-8") as lgf:
                    lgf.write("/* AUTO-GENERATED BY LUTE; requires GTK 4.16 or later. */\n")
                    lgf.write(":root {\n")
                    for name, value in colors.items():
                        lgf.write(f"    --{name.replace('_', '-')}: {self.css_color(value)};\n")
                    for name, value in aliases.items():
                        value = self.css_color(value)
                        if value is not None and not name.startswith("theme_"):
                            lgf.write(f"    --{name.replace('_', '-')}: {value};\n")
                    lgf.write("}\n")

    def refresh(self, quiet=True) -> None:
        """ Set the desktop preference without restarting GTK applications. """
        if self.preference is not None:
            try:
                result = subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", self.preference],
                                        capture_output=True, text=True, timeout=5, check=False)
                if result.returncode != 0 and config.Config.load().verbosity >= 2:
                    print("[warning]Warning:[/] Couldn't set GTK light/dark preference with gsettings.")
            except (OSError, subprocess.SubprocessError):
                if config.Config.load().verbosity >= 2:
                    print("[warning]Warning:[/] Couldn't set GTK light/dark preference with gsettings.")
        print("[notice]Some GTK apps may need to be reopened to load the CSS.")

    def help_install(self, ez_mode=False) -> None:
        print('[regular]Add [accent]@import url("lute-generated.css");[/] at the top of gtk-3.0/gtk.css and gtk-4.0/gtk.css.')
        print('[regular]For GTK 4.16+ and newer libadwaita apps, also import [accent]lute-generated-modern.css[/] in gtk-4.0/gtk.css.')
