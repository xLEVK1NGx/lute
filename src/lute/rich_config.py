from rich.console import Console
from rich.errors import StyleSyntaxError
from rich.style import Style
from rich.theme import Theme

# Default styles. Users can customize them in ~/.config/lute/cli_colors.py.
styles = {
    "regular": "default",
    "heading": "green",
    "accent": "yellow",
    "warning": "yellow",
    "error": "red",
    "notice": "red",
    "debug": "cyan",
    "success": "green",
    "instruction": "white",
}

theme = Theme(styles)
console = Console(theme=theme, style="regular")
print = console.print

using_overrides = False

def set_styles(user_styles, colors):
    """ Apply user styles, then permitted generated colors over them. """
    global using_overrides
    if using_overrides:
        console.pop_theme()
        using_overrides = False
    overrides = {}
    for name, style in user_styles.items():
        if name not in styles or not isinstance(style, str):
            continue
        try:
            Style.parse(style)
        except StyleSyntaxError:
            continue
        overrides[name] = style
    for name, color in colors.items():
        if name not in styles or not isinstance(color, str) or not color.startswith("#"):
            continue
        digits = color[1:]
        if len(digits) not in (3, 4, 6, 8) or any(char not in "0123456789abcdefABCDEF" for char in digits):
            continue
        # Rich supports RGB, not alpha. Keep transparency out of the style.
        if len(digits) in (3, 4):
            digits = "".join(char * 2 for char in digits[:3])
        else:
            digits = digits[:6]
        overrides[name] = "#" + digits
    if overrides:
        console.push_theme(Theme(overrides, inherit=False))
        using_overrides = True
