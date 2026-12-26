import os
from pathlib import Path
from importlib.resources import files
import json5 as json
from dataclasses import dataclass


def xdg_config_home() -> Path:
    """ Return $XDG_CONFIG_HOME or the default ~/.config. """
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else Path.home() / ".config"

LUTE_DIR = xdg_config_home() / "lute"

THEMES_DIR = LUTE_DIR / "themes"
CONFIG_FILE = LUTE_DIR / "config.jsonc"


def ensure_config():
    if not CONFIG_FILE.exists():
        LUTE_DIR.mkdir(parents=True, exist_ok=True)
        src = files("lute").joinpath("config.jsonc")
        CONFIG_FILE.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    cli_colors = LUTE_DIR / "cli_colors.py"
    if not cli_colors.exists():
        LUTE_DIR.mkdir(parents=True, exist_ok=True)
        src = files("lute").joinpath("cli_colors.py")
        try:
            with cli_colors.open("x", encoding="utf-8") as file:
                file.write(src.read_text(encoding="utf-8"))
        except FileExistsError:
            pass


def ensure_themes_path():
    if not THEMES_DIR.exists():
        THEMES_DIR.mkdir(parents=True, exist_ok=True)


def load_config():
    try:
        with CONFIG_FILE.open(encoding="utf-8") as cf:
            return json.load(cf, allow_duplicate_keys=False)
    except (OSError, ValueError) as e:
        raise ValueError(f"Couldn't load {CONFIG_FILE}: {e}") from e


def merge_config(defaults, user):
    """ Fill in omitted settings without replacing nested user settings. """
    if isinstance(defaults, dict) and isinstance(user, dict):
        merged = defaults.copy()
        for key, value in user.items():
            merged[key] = merge_config(defaults[key], value) if key in defaults else value
        return merged
    return user


def validate_config(loaded, defaults):
    """ Check types and unknown settings before using the config. """
    class ConfigError(ValueError):
        exit_code = 5

    subcategories = {
        "colors": ("enabled", "ui", "syntax", "terminal_ansi"),
        "effects": ("enabled", "blur", "glass", "opacity", "dimming", "shadows", "pixelate", "glow", "saturation"),
        "icons": ("enabled", "system", "applications", "files", "interface")
    }

    def check_object(value, allowed, path):
        if not isinstance(value, dict):
            raise ConfigError(f"{path} must be an object")
        for key in value:
            if key not in allowed:
                raise ConfigError(f"Unknown config setting: {path}.{key}")

    def check_permissions(value, path, per_app=False):
        check_object(value, defaults["apply"]["defaults"], path)
        for category, setting in value.items():
            name = f"{path}.{category}"
            if category in subcategories and isinstance(setting, dict):
                check_object(setting, subcategories[category], name)
                for key, enabled in setting.items():
                    if type(enabled) is not bool:
                        raise ConfigError(f"{name}.{key} must be a boolean")
            elif type(setting) is not bool or (category in subcategories and not per_app):
                raise ConfigError(f"{name} must be a {'boolean or object' if per_app and category in subcategories else 'object' if category in subcategories else 'boolean'}")

    check_object(loaded, defaults, "config")
    if "selected_theme" in loaded:
        theme = loaded["selected_theme"]
        if theme is not None and (not isinstance(theme, str) or not theme):
            raise ConfigError("selected_theme must be a nonempty string or null")
    if "ez_mode" in loaded and type(loaded["ez_mode"]) is not bool:
        raise ConfigError("ez_mode must be a boolean")
    if "verbosity" in loaded and (type(loaded["verbosity"]) is not int or not 0 <= loaded["verbosity"] <= 3):
        raise ConfigError("verbosity must be an integer from 0 to 3")
    if "plugins" in loaded:
        check_object(loaded["plugins"], defaults["plugins"], "plugins")
        for plugin, enabled in loaded["plugins"].items():
            if type(enabled) is not bool:
                raise ConfigError(f"plugins.{plugin} must be a boolean")
    if "apply" in loaded:
        apply = loaded["apply"]
        check_object(apply, ("defaults", "per_app"), "apply")
        if "defaults" in apply:
            check_permissions(apply["defaults"], "apply.defaults")
        if "per_app" in apply:
            check_object(apply["per_app"], defaults["plugins"], "apply.per_app")
            for app, permissions in apply["per_app"].items():
                check_permissions(permissions, f"apply.per_app.{app}", per_app=True)


@dataclass
class Config():
    lute_dir: Path
    themes_dir: Path

    selected_theme: str | None
    ez_mode: bool
    verbosity: int
    enabled_plugins: list[str]
    applied_fields: dict

    @classmethod
    def load(cls) -> "Config":
        ensure_config()
        ensure_themes_path()
        src = files("lute").joinpath("config.jsonc")
        defaults = json.loads(src.read_text(encoding="utf-8"), allow_duplicate_keys=False)
        loaded = load_config()
        validate_config(loaded, defaults)
        loaded = merge_config(defaults, loaded)
        return cls(
            lute_dir = LUTE_DIR,
            themes_dir = THEMES_DIR,

            selected_theme = loaded["selected_theme"],
            ez_mode = loaded["ez_mode"],
            verbosity = loaded["verbosity"],
            enabled_plugins = [name for name, enabled in loaded["plugins"].items() if enabled],
            applied_fields = loaded["apply"]
                )

    def select_theme(self, theme_name: str | None):
        if theme_name is not None and (not isinstance(theme_name, str) or not theme_name):
            raise ValueError("selected_theme must be a nonempty string or null")
        loaded = load_config()
        loaded["selected_theme"] = theme_name
        # JSON is valid JSONC. Saving can remove comments from the config.
        CONFIG_FILE.write_text(json.dumps(loaded, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
        self.selected_theme = theme_name
