import lute.config as config
from lute.plugins.base import Plugin
from lute.theme import detect_system_dpi
import subprocess
from lute.rich_config import print

class KittyPlugin(Plugin):
    """ Kitty terminal plugin """
    display_name = "kitty"
    name = "kitty"
    version = "2.0.0"


    def detect(self) -> bool:
        if subprocess.run("ls /usr/share/applications/kitty.desktop > /dev/null 2>&1", shell=True).returncode == 0:
            return True
        return False

    def is_plugged_in(self) -> bool:
        path = config.xdg_config_home() / "kitty" / "kitty.conf"
        if not path.exists():
            return False
        with path.open(encoding="utf-8") as kitty_config:
            for line in kitty_config:
                if line.strip() == 'include lute-generated.conf':
                    return True
        return False

    def generate_variables(self, theme) -> None:
        self._generate(theme, False)

    def generate_overrides(self, theme) -> None:
        self._generate(theme, True)

    def _generate(self, theme, overrides) -> None:
        applied_fields = config.Config.load().applied_fields if overrides else {}

        def allowed(category, subcategory=None):
            # Variables are always complete; permissions only affect overrides.
            if not overrides:
                return True
            base = applied_fields.get("defaults", {}).get(category, False)
            app = applied_fields.get("per_app", {}).get(self.name, {}).get(category)
            if isinstance(base, dict):
                base = base.get(subcategory, base.get("enabled", False))
            if isinstance(app, dict):
                return app.get(subcategory, app.get("enabled", base)) is True
            return (app if isinstance(app, bool) else base) is True

        path = config.xdg_config_home() / "kitty" / "lute-generated.conf"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as lgf: #lgf = Lute-Generated File
            app = theme.apps.terminal_emulator
            term = app.colors
            font = app.font
            fallback_font = theme.fonts.monospace

            lgf.write("# === TEXT ===\n")
            for name, value in (
                ("foreground", term.foreground),
                ("background", term.background),
                ("cursor", term.cursor),
                ("selection_foreground", term.selection.foreground),
                ("selection_background", term.selection.background),
            ):
                if allowed("colors", "ui") and value is not None:
                    lgf.write(f"{name} {value}\n")

            lgf.write("# === COLORS ===\n")
            for index in range(16):
                color = term.ansi[str(index)]
                if allowed("colors", "terminal_ansi") and color is not None:
                    lgf.write(f"color{index} {color}\n")
            for name, value in (("url_color", term.url), ("background_opacity", term.background_opacity)):
                category = ("effects", "opacity") if name == "background_opacity" else ("colors", "ui")
                if allowed(*category) and value is not None:
                    lgf.write(f"{name} {value}\n")

            lgf.write("# === TABS ===\n")
            for name in ("active_tab_foreground", "active_tab_background", "inactive_tab_foreground", "inactive_tab_background"):
                value = getattr(term.tabs, name.replace("_tab", ""))
                if allowed("colors", "ui") and value is not None:
                    lgf.write(f"{name} {value}\n")

            lgf.write("# === FONTS ===\n")
            family = font.family if font.family is not None else fallback_font.family
            if allowed("fonts") and family is not None:
                family = family.replace("'", "'\"'\"'")
                for name in ("font_family", "bold_font", "italic_font", "bold_italic_font"):
                    lgf.write(f"{name} family='{family}'\n")
            size = font.sizes.base if font.sizes.base is not None else fallback_font.sizes.base
            if allowed("fonts") and size is not None:
                # Theme font measurements are normalized to pixels; Kitty uses points.
                lgf.write(f"font_size {size * 72 / detect_system_dpi():g}\n")


    def refresh(self, quiet=True) -> None:
        if quiet:
            subprocess.run("kill -USR1 $(pidof kitty) > /dev/null 2>&1", shell=True)
        else:
            subprocess.run("kill -USR1 $(pidof kitty)", shell=True)

    def help_install(self, ez_mode) -> None:
        if ez_mode:
            print(r"[instruction]Add [accent]'include lute-generated.conf'[/] to the bottom of your kitty.conf.")
        else:
            print(r"""[instruction]To plug in kitty you need to add [accent]'include lute-generated.conf'[/] to the top of your kitty.conf. Don't forget to remove or comment out any later color overrides you might've left in the config :3""")
