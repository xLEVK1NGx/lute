import sys
from pathlib import Path
import importlib
import inspect
import pkgutil
from time import perf_counter
from lute.rich_config import print
from lute.config import Config
from lute.plugins.base import Plugin
from lute.theme import *
import lute.plugins
import os

config = 0

def main():
    global config
    try:
        config = Config.load()
    except (OSError, ValueError) as error:
        # Even an invalid config can request silent output.
        verbosity = 2
        try:
            loaded = lute.config.load_config()
            level = loaded.get("verbosity", 2) if isinstance(loaded, dict) else 2
            if type(level) is int and 0 <= level <= 3:
                verbosity = level
        except (OSError, ValueError):
            try:
                text = lute.config.CONFIG_FILE.read_text(encoding="utf-8")
                for line in text.splitlines():
                    key, separator, value = line.partition(":")
                    if separator and key.strip().strip("\"'") == "verbosity":
                        if value.split(",", 1)[0].split("}", 1)[0].strip() == "0":
                            verbosity = 0
            except OSError:
                pass
        if verbosity >= 1:
            print(f"[error]Config error: {error}")
        sys.exit(5)

    # LUTE's own plugin restores generated CLI styles when overrides are enabled.
    from lute.plugins.lute import LutePlugin
    stdout, stderr = sys.stdout, sys.stderr
    quiet = open(os.devnull, "w") if config.verbosity == 0 else None
    try:
        if quiet:
            sys.stdout = sys.stderr = quiet
        LutePlugin().load_styles(config)
    finally:
        sys.stdout, sys.stderr = stdout, stderr
        if quiet:
            quiet.close()

    argv = sys.argv
    argc = len(argv)
    if argc == 1:
        if config.verbosity >= 1:
            print("type [heading]'lute help'[/heading] for help")
        return

    elif argv[1] == "help":
        if config.verbosity >= 1:
            print(Path(__file__).with_name("help.txt").read_text(encoding="utf-8"))
        return

    elif ((argc == 2 and argv[1] == "list")     or
          (argc == 3 and argv[1] == "list" and argv[2] == "themes")):
        lute_list_themes()

    elif argc == 4 and argv[1] == "list" and argv[2] == "themes" and argv[3] == "autocompletion":
        lute_list_themes(autocompletion=True)

    elif argv[1] == "set":
        if argc == 3:
            lute_set(argv[2], verbose=True)
        elif config.verbosity >= 1:
            print("Usage: `lute set theme-name`, without the .jsonc file extension")

    elif argv[1] == "lighten":
        lute_lighten()
    elif argv[1] == "darken":
        lute_darken()
    elif argv[1] == "light":
        lute_light()
    elif argv[1] == "dark":
        lute_dark()

    elif argc == 2 and argv[1] == "commands":
        lute_commands()


def display_warnings(theme):
    """ Display each theme warning once, at warning verbosity or higher. """
    if config.verbosity < 2:
        return
    shown = set()
    for warning in theme.warnings:
        if warning not in shown:
            shown.add(warning)
            print("[warning]Warning:[/] " + warning.replace("[", r"\["))


def load_theme(theme_name=None, selected_file=False):
    """ Use the theme parser without letting its output bypass verbosity. """
    if selected_file and not config.selected_theme:
        if config.verbosity >= 1:
            print("[error]No theme is selected!")
        sys.exit(1)
    # Keep any loader output quiet at levels 0 and 1, including direct prints.
    stdout, stderr = sys.stdout, sys.stderr
    quiet = open(os.devnull, "w") if config.verbosity < 2 else None
    error = None
    try:
        if quiet:
            sys.stdout = sys.stderr = quiet
        theme = Theme.load_file() if selected_file else Theme.load_full(theme_name)
    except (Exception, SystemExit) as caught:
        error = caught
    finally:
        sys.stdout, sys.stderr = stdout, stderr
        if quiet:
            quiet.close()
    if config.verbosity >= 3:
        for message in debug_info:
            print("[debug]Debug:[/] " + message.replace("[", r"\["))
    if error is not None:
        if config.verbosity >= 1:
            print(f"[error]Couldn't load theme: {error}")
        sys.exit(1)
    if selected_file:
        display_warnings(theme)
    return theme


def lute_list_themes(want_return = False, autocompletion = False):
    """ List installed themes. """
    # TODO: basic info about them in a table with:
    # Name, Description, Main Color, Tags
    lst = sorted(path.stem for path in config.themes_dir.glob("*.jsonc") if path.is_file())

    if want_return:
        return lst
    if config.verbosity == 0:
        return
    if not autocompletion:
        print("[heading]=== INSTALLED THEMES ===")
    for el in lst:
        print("[regular]" + el + "[/]")


def lute_set(theme_name, verbose=False):
    """ Set theme to theme_name.jsonc. """
    global config
    if theme_name in lute_list_themes(want_return=True, autocompletion=True):
        if config.verbosity >= 3:
            print(r"Loading [accent]" + theme_name + r".jsonc[regular]...")
    else:
        if config.verbosity >= 1:
            print(r"[error]You don't have this theme installed!")
        sys.exit(1)

    theme = load_theme(theme_name)

    plugin_classes = []

    for module_info in pkgutil.iter_modules(lute.plugins.__path__):
        if module_info.ispkg or module_info.name == "base":
            continue

        module = importlib.import_module(
            f"lute.plugins.{module_info.name}"
        )

        for _, cls in inspect.getmembers(module, inspect.isclass):
            if ( issubclass(cls, Plugin)  and  cls is not Plugin  and  cls.__module__ == module.__name__ ):
                plugin_classes.append(cls)

    plugins = [plugin_class() for plugin_class in plugin_classes]

    for plugin in plugins:
        if plugin.name not in config.enabled_plugins:
            if config.verbosity >= 3:
                print(f"[notice]{plugin.display_name} is turned off in config.")
            continue
        # Plugins print directly too; keep them quiet only at level 0.
        stdout, stderr = sys.stdout, sys.stderr
        quiet = open(os.devnull, "w") if config.verbosity == 0 else None
        error = None
        start = perf_counter()
        try:
            if quiet:
                sys.stdout = sys.stderr = quiet
            if not plugin.detect():
                if config.verbosity >= 3:
                    print(f"[notice]{plugin.display_name} is not installed!")
                continue
            if not plugin.is_plugged_in():
                plugin.help_install(ez_mode=config.ez_mode)

            if config.ez_mode:
                if config.verbosity >= 1: print(f"[regular]Generating ez overrides for [accent]{plugin.display_name}[/]...")
                plugin.generate_overrides(theme)
            else:
                if config.verbosity >= 1: print(f"[regular]Generating values for [accent]{plugin.display_name}[/]...")
                plugin.generate_variables(theme)
            plugin.refresh()
        except (Exception, SystemExit) as caught:
            error = caught
        finally:
            sys.stdout, sys.stderr = stdout, stderr
            if quiet:
                quiet.close()
            if config.verbosity >= 3:
                print(f"[debug]Debug:[/] {plugin.display_name} plugin took {perf_counter() - start:.3f} seconds")
        if error is not None:
            display_warnings(theme)
            if config.verbosity >= 1:
                print(f"[error]{plugin.display_name} plugin error: {error}")
            sys.exit(1)
    display_warnings(theme)
    try:
        config.select_theme(theme_name)
    except (OSError, ValueError) as error:
        if config.verbosity >= 1:
            print(f"[error]Couldn't save selected theme: {error}")
        sys.exit(1)
    if config.verbosity >= 1:
        print(r"[regular]Done!~ [success]" + theme.metadata.name + r"[regular] loaded successfully! :3")

def lute_darken():
    """Change the variant of the theme to its darker version (indicated
    in metadata by "darker-ver" and/or "darkest-ver"). Most themes will
    have a binary dark/light system, but some (like Catppuccin or my own
    theme later) can have more levels.
    """
    theme = load_theme(selected_file=True)
    try:
        theme_to_load = theme.metadata.darker_ver
        if theme_to_load is None:
            raise AttributeError
        lute_set(theme_to_load)
    except AttributeError:
        if config.verbosity >= 1:
            print("[error]This theme has no darker ver!")

def lute_lighten():
    """Change the variant of the theme to its lighter version (indicated
    in metadata by "lightest-ver" and/or "lighter-ver"). Most themes will
    have a binary dark/light system, but some (like Catppuccin or my own
    theme later) can have more levels.
    """
    theme = load_theme(selected_file=True)
    try:
        theme_to_load = theme.metadata.lighter_ver
        if theme_to_load is None:
            raise AttributeError
        lute_set(theme_to_load)
    except AttributeError:
        if config.verbosity >= 1:
            print("[error]This theme has no lighter ver!")

def lute_dark():
    """ Switch the theme to its darkest variant. """
    theme = load_theme(selected_file=True)
    try:
        theme_to_load = theme.metadata.darkest_ver
        if theme_to_load is None:
            raise AttributeError
        lute_set(theme_to_load)
    except AttributeError:
        if config.verbosity >= 1:
            print("[error]This theme has no dark ver!")

def lute_light():
    """ Switch the theme to its lightest variant. """
    theme = load_theme(selected_file=True)
    try:
        theme_to_load = theme.metadata.lightest_ver
        if theme_to_load is None:
            raise AttributeError
        lute_set(theme_to_load)
    except AttributeError:
        if config.verbosity >= 1:
            print("[error]This theme has no light ver!")

def lute_refresh(app=None):
    """Relaunch "refresh"-type commands, like `hyprctl reload`.

    The `app` argument allows refreshing a specific app, e.g.
    `lute refresh --kitty`.
    """
    pass


def lute_try(theme_name):
    """Try on a theme. Doesn't do the deepest integration level, does
    just the most obvious things, and `lute stop` makes it go back to
    as it was.

    This is supposed to be "set" but faster. If "set" is fast enough by
    itself (<500ms), we can just reuse that...

    Can be used in a theme-picker app that's supposed to be fast, like
    the dynamic colors from the wallpaper on soramane's Quickshell config.
    """
    pass


def lute_list_apps():
    """List supported apps, in a table with columns:
        1. Supported app name
        2. App present / absent
        3. Lute 'Plugged-in' / is yet to be configured
        4. Lute actively changing app's appearance / app is still doing
           its own thing
    """
    pass


def lute_plug(app):
    """Show user step-by-step tutorial on how to use lute in the `app`
    of their choice.
    """
    pass


def lute_config():
    """TUI to change lute's own options, such as "wm managed by lute"
    to toggle options such as "border width", "corner radius", "gaps",
    etc.

    For testing, shall only open .config/lute/config.jsonc in $EDITOR.
    """
    pass


def lute_new():
    """Start the theme creation wizard to create your own theme (very
    basic. Advanced themes require manual tinkering with the jsonc file).
    """
    pass


def lute_install(theme_or_url):
    """If given a theme name, will try to find a theme with this name
    in LUTE's official repo and install it.

    If given a URL, will install the theme from there. (Warning: file
    MUST be prefixed with "lute-...").
    """
    pass

def lute_commands():
    """ list available commands for tab completion """
    if config.verbosity >= 1:
        print("""
list
set
darken
lighten
dark
light
          """)


# easter egg from wetsake :3
# for salut_a_tous_c_lasalle in range(gtaVI)




