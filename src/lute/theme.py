from copy import deepcopy
from dataclasses import dataclass
from importlib.resources import files, as_file
import json5 as json
from jsonschema import Draft202012Validator, exceptions as schemaexceptions
from lute.config import Config
import os
from pathlib import Path
import re
import subprocess
from time import perf_counter

debug_info = []
debug_warnings = []


class ThemeError(ValueError):
    """ Exception type to be raised when the theme has an error. """
    pass

def load_jsonc(path) -> dict:
    """ Returns a dict with all the data from the specified jsonc file.
    Raises ThemeError when file is missing or is not valid jsonc. """
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file, allow_duplicate_keys=False)
    except (OSError, ValueError) as e:
        raise ThemeError(f"Couldn't load {path}: {e}") from e

def validate_layer(data, schema, required=False):
    """ Validates a loaded layer against the schema. """
    # Only the selected theme requires metadata; defaults and overrides are
    # partial theme files and can contain just the fields they change.
    checked = deepcopy(schema)
    if not required:
        checked.pop("required", None)
        checked["$defs"]["Metadata"].pop("required", None)
    error = schemaexceptions.best_match(Draft202012Validator(checked).iter_errors(data))
    if error is not None:
        path = ".".join(str(part) for part in error.absolute_path) or "<root>"
        raise ThemeError(f"Invalid theme at {path}: {error.message}") from error

def load_jsonc_req(path: Path) -> dict:
    """ Loads a jsonc theme, validating it with the schema and forcing the
    user to input required values. To be used for themes, not defaults and
    overrides. """
    data = load_jsonc(path)
    validate_layer(data, load_schema(), required=True)
    return data

def load_jsonc_noreq(path: Path) -> dict:
    """ Loads a jsonc theme, validating it without requiring all fields. """
    data = load_jsonc(path)
    validate_layer(data, load_schema())
    return data

def load_schema():
    """ Loads the schema and records the time taken. """
    start = perf_counter()
    with as_file(files("lute").joinpath("theme.schema.json")) as file:
        schema = load_jsonc(file)
    debug_info.append(f"Schema loaded in {perf_counter() - start:.3f} seconds")
    return schema

def resolve(ref: str, schema) -> dict:
    """ Follow a JSON Schema $ref. """
    if not ref.startswith("#/"):
        raise ThemeError(f"Unsupported schema reference: {ref}")
    value = schema
    for part in ref[2:].split("/"):
        value = value[part.replace("~1", "/").replace("~0", "~")]
    return value












def normalize_layer(value, field_schema, schema):
    """ Expand the fields present in one layer before merging it. """
    def schema_definition(field_schema, schema, name):
        """ Check a field (ALL its possible branches) for a particular definition. """
        if field_schema.get("$ref") == f"#/$defs/{name}":
            return True
        if "$ref" in field_schema:
            return schema_definition(resolve(field_schema["$ref"], schema), schema, name)
        return any(schema_definition(branch, schema, name) for branch in field_schema.get("anyOf", []))

    def object_schema(field_schema, schema):
        """ Find the first object definition in a field schema. """
        if "$ref" in field_schema:
            return object_schema(resolve(field_schema["$ref"], schema), schema)
        if field_schema.get("type") == "object":
            return field_schema
        for branch in field_schema.get("anyOf", []):
            found = object_schema(branch, schema)
            if found is not None:
                return found
        return None

    def array_schema(field_schema, schema):
        """ Find the first array definition in a field schema. """
        if "$ref" in field_schema:
            return array_schema(resolve(field_schema["$ref"], schema), schema)
        if field_schema.get("type") == "array":
            return field_schema
        for branch in field_schema.get("anyOf", []):
            found = array_schema(branch, schema)
            if found is not None:
                return found
        return None

    def normalize_sides(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return [value, value, value, value]
        if isinstance(value, list):
            if len(value) == 1:
                return value * 4
            if len(value) == 2:
                return value * 2
            if len(value) == 3:
                return [value[0], value[1], value[2], value[1]]
        return value

    def normalize_geometry(geometry):
        if not isinstance(geometry, dict):
            return geometry
        geometry = deepcopy(geometry)
        if "corner_radius" in geometry:
            geometry["corner_radius"] = normalize_sides(geometry["corner_radius"])
        if "gaps" in geometry:
            gaps = geometry["gaps"]
            if isinstance(gaps, (int, float, list)) and not isinstance(gaps, bool):
                geometry["gaps"] = {"inner": normalize_sides(gaps), "outer": normalize_sides(gaps)}
            elif isinstance(gaps, dict):
                geometry["gaps"] = {key: normalize_sides(value) for key, value in gaps.items()}
        for key in ("padding", "margin"):
            value = geometry.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                geometry[key] = {"sm": value, "md": value, "lg": value}
        return geometry

    def _normalize_layer(value, field_schema, schema):
        """ Expand shorthands before merging the layers, so partial overrides merge. """
        if isinstance(value, str) and (value.startswith("@theme.") or value.startswith("@@")):
            return value
        if schema_definition(field_schema, schema, "ColorSet") and isinstance(value, str):
            value = {"base": value}
        elif schema_definition(field_schema, schema, "TextStyle") and isinstance(value, str):
            value = {"foreground": value}
        elif schema_definition(field_schema, schema, "Geometry"):
            value = normalize_geometry(value)
        branch = object_schema(field_schema, schema)
        if isinstance(value, dict) and branch:
            properties = branch.get("properties", {})
            extra = branch.get("additionalProperties", {})
            value = {key: _normalize_layer(child, properties.get(key, extra) if isinstance(extra, dict) else properties.get(key, {}), schema)
                     for key, child in value.items()}
        elif isinstance(value, list):
            branch = array_schema(field_schema, schema) or {}
            items = branch.get("items", {})
            value = [_normalize_layer(child, items, schema) for child in value]
        return value

    start = perf_counter()
    result = _normalize_layer(value, field_schema, schema)
    debug_info.append(f"Layer normalized in {perf_counter() - start:.3f} seconds")
    return result








def ui_layer_colors(ui, schema):
    """ Describe which shared colors this layer supplies, including references. """
    if not isinstance(ui, dict) or "colors" not in ui:
        return {}, False
    colors = ui["colors"]
    if isinstance(colors, dict):
        return colors, False
    if isinstance(colors, str) and colors.startswith("@theme."):
        # Actual values are read from the resolved UI object later. Avoid
        # injecting them back into that object's possible source category.
        result = {name: True for name in schema["$defs"]["UIColors"]["properties"]}
        result["border"] = {"base": True, "focused": True}
        return result, True
    if colors is None:
        return {name: None for name in schema["$defs"]["UIColors"]["properties"]}, False
    return {}, False

def merge_layers(base, overrides, schema):
    """ Merge a layer and fill missing component colors from the shared UI. """
    def schema_definition(field_schema, schema, name):
        """ Check a field (ALL its possible branches) for a particular definition. """
        if field_schema.get("$ref") == f"#/$defs/{name}":
            return True
        if "$ref" in field_schema:
            return schema_definition(resolve(field_schema["$ref"], schema), schema, name)
        return any(schema_definition(branch, schema, name) for branch in field_schema.get("anyOf", []))

    def object_schema(field_schema, schema):
        """ Find the first object definition in a field schema. """
        if "$ref" in field_schema:
            return object_schema(resolve(field_schema["$ref"], schema), schema)
        if field_schema.get("type") == "object":
            return field_schema
        for branch in field_schema.get("anyOf", []):
            found = object_schema(branch, schema)
            if found is not None:
                return found
        return None


    merged = deep_merge(base, overrides)
    ui = merged.get("UI")
    colors, _ = ui_layer_colors(ui, schema)
    if not colors:
        return merged
    changes = {}
    for name in ("background", "foreground"):
        if name in colors:
            changes[name] = None if colors[name] is None else f"@theme.UI.colors.{name}.base"
    border = colors.get("border")
    if border is None and "border" in colors:
        changes["border_color"] = None
    elif isinstance(border, dict) and "base" in border:
        changes["border_color"] = None if border["base"] is None else "@theme.UI.colors.border.base.base"
    focused = None
    has_focused = isinstance(border, dict) and "focused" in border
    if has_focused:
        focused = None if border["focused"] is None else "@theme.UI.colors.border.focused.base"
    if not changes and not has_focused:
        return merged

    def visit(value, field_schema):
        if (schema_definition(field_schema, schema, "Component") or
            schema_definition(field_schema, schema, "Region")):
            if not isinstance(value, dict):
                return {}
            result = {}
            for state in ("style", "normal", "hover", "focus", "pressed", "active", "selected", "disabled", "inactive", "unread"):
                style = value.get(state)
                if isinstance(style, dict) and style:
                    update = deepcopy(changes)
                    if state == "focus" and has_focused:
                        update["border_color"] = focused
                    if update:
                        result[state] = update
            if isinstance(value.get("text"), dict) and "foreground" in changes:
                result["text"] = {"foreground": changes["foreground"]}
            return result
        branch = object_schema(field_schema, schema)
        if not isinstance(value, dict) or branch is None:
            return {}
        props = branch.get("properties", {})
        extra = branch.get("additionalProperties", {})
        result = {}
        for key, child in value.items():
            child_schema = props.get(key, extra if isinstance(extra, dict) else {})
            update = visit(child, child_schema)
            if update:
                result[key] = update
        return result

    derived = {}
    for section in ("UI", "apps"):
        if section in merged:
            update = visit(merged[section], schema["properties"][section])
            if update:
                derived[section] = update
    return deep_merge(derived, merged)



@dataclass
class ReferenceOverride():
    reference: str
    overrides: dict


@dataclass
class CombinedRules():
    reference: str
    rules: list


def deep_merge(base, overrides, path=()):
    # File rules from later layers go first; other lists replace normally.
    if path and path[-1] == "file_rules" and isinstance(overrides, list):
        if isinstance(base, CombinedRules):
            return CombinedRules(base.reference, deepcopy(overrides) + deepcopy(base.rules))
        if isinstance(base, str) and base.startswith("@theme."):
            return CombinedRules(base, deepcopy(overrides))
        if isinstance(base, list):
            return deepcopy(overrides) + deepcopy(base)
    if isinstance(base, ReferenceOverride) and isinstance(overrides, dict):
        return ReferenceOverride(base.reference, deep_merge(base.overrides, overrides))
    if isinstance(base, str) and base.startswith("@theme.") and isinstance(overrides, dict):
        return ReferenceOverride(base, deepcopy(overrides))
    if isinstance(base, dict) and isinstance(overrides, dict):
        final = deepcopy(base)
        for field, value in overrides.items():
            final[field] = deep_merge(final[field], value, path + (field,)) if field in final else deepcopy(value)
        return final
    return deepcopy(overrides)


def generate_tone(color: str, adjustment: float) -> str:
    """ Adjust OKLab lightness, reducing chroma when a color leaves sRGB. """
    digits = color.removeprefix("#")
    if len(digits) in (3, 4):
        digits = "".join(char * 2 for char in digits)
    rgb, alpha = digits[:6], digits[6:]
    values = [int(rgb[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in values]
    l = (0.4122214708*r + 0.5363325363*g + 0.0514459929*b) ** (1/3)
    m = (0.2119034982*r + 0.6806995451*g + 0.1073969566*b) ** (1/3)
    s = (0.0883024619*r + 0.2817188376*g + 0.6299787005*b) ** (1/3)
    light = max(0, min(1, 0.2104542553*l + 0.7936177850*m - 0.0040720468*s + adjustment))
    a = 1.9779984951*l - 2.4285922050*m + 0.4505937099*s
    b = 0.0259040371*l + 0.7827717662*m - 0.8086757660*s

    def linear(scale):
        ll = (light + 0.3963377774*a*scale + 0.2158037573*b*scale) ** 3
        mm = (light - 0.1055613458*a*scale - 0.0638541728*b*scale) ** 3
        ss = (light - 0.0894841775*a*scale - 1.2914855480*b*scale) ** 3
        return [4.0767416621*ll - 3.3077115913*mm + 0.2309699292*ss,
                -1.2684380046*ll + 2.6097574011*mm - 0.3413193965*ss,
                -0.0041960863*ll - 0.7034186147*mm + 1.7076147010*ss]

    low, high = 0.0, 1.0
    result = linear(high)
    if any(value < -0.0000001 or value > 1.0000001 for value in result):
        for _ in range(24):
            middle = (low + high) / 2
            if all(-0.0000001 <= value <= 1.0000001 for value in linear(middle)):
                low = middle
            else:
                high = middle
        result = linear(low)
    result = [max(0, min(1, value)) for value in result]
    srgb = [12.92*v if v <= 0.0031308 else 1.055*v**(1/2.4) - 0.055 for v in result]
    return "#" + "".join(f"{round(value * 255):02x}" for value in srgb) + alpha


















def detect_system_dpi():
    """ Read the configured X resource DPI, falling back to 96 when unavailable. """
    try:
        result = subprocess.run(["xrdb", "-query"], capture_output=True, text=True, timeout=3, check=False)
        if result.returncode == 0:
            match = re.search(r"^Xft\.dpi:\s*([0-9]+(?:\.[0-9]+)?)\s*$", result.stdout, re.MULTILINE)
            if match and float(match.group(1)) > 0:
                return float(match.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    return 96.0


def detect_installed_fonts():
    try:
        result = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=5, check=False)
        if result.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    return {name.strip().casefold() for line in result.stdout.splitlines()
            for name in line.split(",") if name.strip()}



















def icon_theme_paths():
    """ Return the usual user and system icon-theme directories. """
    paths = [Path.home() / ".icons"]
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home and Path(data_home).is_absolute():
        paths.append(Path(data_home) / "icons")
    else:
        paths.append(Path.home() / ".local" / "share" / "icons")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    paths.extend(Path(path) / "icons" for path in data_dirs.split(":") if path and Path(path).is_absolute())
    return paths


def theme_is_installed(name, paths, cursor=False, visited=None):
    """ Check named icon themes or cursor themes without changing the system. """
    if not isinstance(name, str) or not name or name in (".", "..") or Path(name).name != name:
        return False
    visited = visited if visited is not None else set()
    if name in visited:
        return False
    visited.add(name)
    inherited = []
    for root in paths:
        directory = root / name
        index = directory / "index.theme"
        if not cursor and index.is_file():
            return True
        if cursor:
            cursors = directory / "cursors"
            try:
                if cursors.is_dir() and any(item.is_file() for item in cursors.iterdir()):
                    return True
            except OSError:
                continue
            # A cursor theme may be an inheritance-only alias.
            try:
                if index.is_file():
                    in_icon_theme = False
                    for line in index.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line.startswith("[") and line.endswith("]"):
                            in_icon_theme = line == "[Icon Theme]"
                        elif in_icon_theme and line.startswith("Inherits="):
                            inherited.extend(value.strip() for value in line.split("=", 1)[1].split(",") if value.strip())
            except (OSError, UnicodeError):
                continue
    return any(theme_is_installed(parent, paths, cursor=True, visited=visited) for parent in inherited)


def check_desktop_themes(theme):
    """ Warn when named icon or cursor themes cannot be found locally. """
    desktop = theme.get("desktop")
    if not isinstance(desktop, dict):
        return
    icons = desktop.get("icons")
    cursor = desktop.get("cursor")
    icon_name = icons.get("system_theme") if isinstance(icons, dict) else None
    cursor_name = cursor.get("theme") if isinstance(cursor, dict) else None
    paths = icon_theme_paths()
    if icon_name is not None and not theme_is_installed(icon_name, paths):
        debug_warnings.append(f"Icon theme not found: {icon_name}")
    cursor_paths = list(paths)
    for path in os.environ.get("XCURSOR_PATH", "").split(":"):
        if path:
            expanded = Path(path).expanduser()
            if expanded.is_absolute():
                cursor_paths.append(expanded)
    if cursor_name is not None and not theme_is_installed(cursor_name, cursor_paths, cursor=True):
        debug_warnings.append(f"Cursor theme not found: {cursor_name}")

def check_wallpaper(theme):
    """ Warn about a missing wallpaper; never modify the path or the file. """
    desktop = theme.get("desktop")
    path = desktop.get("wallpaper_path") if isinstance(desktop, dict) else None
    if path is None:
        return
    if not Path(path).is_absolute():
        raise ThemeError("Wallpaper paths must be absolute")
    if not Path(path).is_file():
        debug_warnings.append(f"Wallpaper not found: {path}")

def validate_metadata(data):
    required = ("name", "authors", "theme_version", "lute_version", "gtk-color-scheme")
    metadata = data.get("metadata")
    # metadata exists
    if not isinstance(metadata, dict) or any(metadata.get(field) is None for field in required):
        raise ThemeError("The selected theme MUST provide ALL metadata!")
    # version check
    version = metadata["lute_version"]
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?", version)
    if not match:
        raise ThemeError("Invalid LUTE version in theme metadata")
    parts = tuple(int(part) for part in match.groups())
    if parts > (2, 0, 0):
        raise ThemeError("Please update LUTE to use this theme")
    if parts < (2, 0, 0):
        raise ThemeError("This theme needs to be updated to the LUTE 2.0.0 schema")











def final_normalization(final, schema, full=True):
    """ Complete the merged theme in the order its references require. """
    schema_definition_cache = {}

    def schema_definition(field_schema, schema, name):
        key = (id(field_schema), id(schema), name)
        if key not in schema_definition_cache:
            result = _schema_definition(field_schema, schema, name)
            # Retain the schemas so their IDs cannot be reused during this call.
            schema_definition_cache[key] = (field_schema, schema, result)
        return schema_definition_cache[key][2]

    def _schema_definition(field_schema, schema, name):
        """ Check a field (ALL its possible branches) for a particular definition. """
        if field_schema.get("$ref") == f"#/$defs/{name}":
            return True
        if "$ref" in field_schema:
            return schema_definition(resolve(field_schema["$ref"], schema), schema, name)
        return any(schema_definition(branch, schema, name) for branch in field_schema.get("anyOf", []))

    def object_schema(field_schema, schema):
        """ Find the first object definition in a field schema. """
        if "$ref" in field_schema:
            return object_schema(resolve(field_schema["$ref"], schema), schema)
        if field_schema.get("type") == "object":
            return field_schema
        for branch in field_schema.get("anyOf", []):
            found = object_schema(branch, schema)
            if found is not None:
                return found
        return None

    def array_schema(field_schema, schema):
        """ Find the first array definition in a field schema. """
        if "$ref" in field_schema:
            return array_schema(resolve(field_schema["$ref"], schema), schema)
        if field_schema.get("type") == "array":
            return field_schema
        for branch in field_schema.get("anyOf", []):
            found = array_schema(branch, schema)
            if found is not None:
                return found
        return None

    def inherit_ui_colors(layer, schema):
        """ Use shared UI colors as fallbacks for app categories. """
        ui = layer.get("UI")
        colors, referenced = ui_layer_colors(ui, schema)
        terminal = layer.get("colors")
        terminal = terminal.get("terminal") if isinstance(terminal, dict) else None
        if not colors and not isinstance(terminal, (dict, str)):
            return layer

        def ui_color(name):
            if name not in colors:
                return None, False
            if colors[name] is None:
                return None, True
            return f"@theme.UI.colors.{name}.base", True

        def border_color(name):
            border = colors.get("border")
            if border is None:
                return (None, True) if "border" in colors else (None, False)
            if isinstance(border, dict):
                if name not in border:
                    return None, False
                if border[name] is None:
                    return None, True
            return f"@theme.UI.colors.border.{name}.base", True

        background, has_background = ui_color("background")
        foreground, has_foreground = ui_color("foreground")
        selection, has_selection = ui_color("selection")
        hover, has_hover = ui_color("hover")
        accent, has_accent = ui_color("accent")
        border, has_border = border_color("base")
        focused, has_focused = border_color("focused")

        def region():
            value = {}
            if has_background:
                value["background"] = background
            if has_foreground:
                value["foreground"] = foreground
            if has_border:
                value["border"] = border
            if has_focused:
                value["focus"] = {"border_color": focused}
            return value

        def editor_area():
            value = {}
            for key, color, present in (("background", background, has_background),
                                        ("foreground", foreground, has_foreground),
                                        ("border", border, has_border),
                                        ("selection", selection, has_selection),
                                        ("current_line", hover, has_hover),
                                        ("cursor", accent, has_accent)):
                if present:
                    value[key] = {"foreground": color}
            return value

        def inherit_regions(field_schema):
            # Syntax, diagnostics and diff colors have their own defaults. A UI
            # foreground is a fallback for missing text, not an override for them.
            if any(schema_definition(field_schema, schema, name) for name in ("Syntax", "Diagnostics", "Diff")):
                return {}
            if schema_definition(field_schema, schema, "Region"):
                return region()
            if schema_definition(field_schema, schema, "EditorArea"):
                return editor_area()
            branch = object_schema(field_schema, schema)
            if branch is None:
                return {}
            value = {}
            for key, child in branch.get("properties", {}).items():
                if key == "per_app":
                    continue
                if schema_definition(child, schema, "TextStyle"):
                    if has_foreground:
                        selected = foreground
                        if key == "border" and has_border:
                            selected = border
                        elif key in ("selected", "selection") and has_selection:
                            selected = selection
                        elif key in ("focused", "active") and has_accent:
                            selected = accent
                        value[key] = {"foreground": selected}
                else:
                    nested = inherit_regions(child)
                    if nested:
                        value[key] = nested
            return value

        inherited = {}
        for category, field_schema in schema["$defs"]["Apps"]["properties"].items():
            value = inherit_regions(field_schema)
            if category in ("gui_toolkit", "games") and colors:
                if not referenced:
                    value["colors"] = deepcopy(colors)
                elif not ui["colors"].startswith(f"@theme.apps.{category}."):
                    value["colors"] = "@theme.UI.colors"
            if category == "terminal_emulator" and terminal is not None:
                value["colors"] = deepcopy(terminal)
            if value:
                inherited[category] = value
        if inherited:
            layer = deepcopy(layer)
            layer["apps"] = deep_merge(inherited, layer["apps"]) if "apps" in layer else inherited
        return layer


    def resolve_references(theme, schema):
        """ Resolve @theme paths after all layers have been merged. """
        resolved = {}
        active = set()
        colors = theme.get("colors")
        generation = colors.get("color_generation") if isinstance(colors, dict) else None
        raw_strength = generation.get("shade_strength") if isinstance(generation, dict) else None

        def color_strength():
            if raw_strength is None:
                return 0.05
            if isinstance(raw_strength, (int, float)) and not isinstance(raw_strength, bool):
                return raw_strength
            strength = resolve_path(("colors", "color_generation", "shade_strength"))
            return 0.05 if strength is None else strength

        def child_schema(field_schema, key):
            branch = object_schema(field_schema, schema)
            if branch is None:
                return {}
            properties = branch.get("properties", {})
            extra = branch.get("additionalProperties", {})
            return properties.get(key, extra if isinstance(extra, dict) else {})

        def path_parts(reference):
            path = reference[len("@theme."):]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*|\[[0-9]+\])*", path):
                raise ThemeError(f"Invalid theme reference: {reference}")
            return tuple(int(index) if index else name for name, index in re.findall(r"(?:^|\.)([A-Za-z_][A-Za-z0-9_-]*)|\[([0-9]+)\]", path))

        def path_value(path):
            value = theme
            field_schema = schema
            null_ancestor = False
            for position, part in enumerate(path):
                if isinstance(value, ReferenceOverride):
                    key = str(part) if isinstance(part, int) else part
                    if key in value.overrides and not isinstance(value.overrides[key], dict):
                        value = value.overrides[key]
                        field_schema = child_schema(field_schema, key)
                        continue
                    target = resolve_path(path_parts(value.reference))
                    if isinstance(target, str) and schema_definition(field_schema, schema, "TextStyle"):
                        target = {"foreground": target}
                    elif isinstance(target, str) and schema_definition(field_schema, schema, "ColorSet"):
                        target = {"base": target}
                    if not isinstance(target, dict):
                        raise ThemeError(f"Reference with object overrides is not an object: {value.reference}")
                    if key in value.overrides:
                        target[key] = deep_merge(target[key], value.overrides[key], (key,)) if key in target else deepcopy(value.overrides[key])
                    value = target
                elif isinstance(value, CombinedRules) or (isinstance(value, str) and value.startswith("@theme.")):
                    value = resolve_path(path[:position])
                if value is None and object_schema(field_schema, schema) is not None:
                    if schema_definition(field_schema, schema, "TextStyle") and not null_ancestor:
                        # A null text style still normalizes its boolean attributes.
                        foreground = resolve_path(("UI", "colors", "foreground", "base"))
                        value = normalize_text_style(None, foreground)
                    else:
                        # An explicitly null parent section remains all-null.
                        value = empty_fields(field_schema, schema)
                        null_ancestor = True
                if isinstance(value, dict):
                    key = str(part) if isinstance(part, int) else part
                    if not null_ancestor and schema_definition(field_schema, schema, "TextStyle") and key in value and value[key] is None:
                        if key in ("bold", "italic", "strikethrough", "dim", "reverse"):
                            value = False
                            field_schema = child_schema(field_schema, key)
                            continue
                        if key == "underline":
                            value = "none"
                            field_schema = child_schema(field_schema, key)
                            continue
                    if key not in value:
                        if not null_ancestor and schema_definition(field_schema, schema, "TextStyle"):
                            if key in ("bold", "italic", "strikethrough", "dim", "reverse"):
                                value = False
                                field_schema = child_schema(field_schema, key)
                                continue
                            if key == "underline":
                                value = "none"
                                field_schema = child_schema(field_schema, key)
                                continue
                            if key == "background":
                                value = None
                                field_schema = child_schema(field_schema, key)
                                continue
                            if key in ("foreground", "underline_color"):
                                if key == "underline_color" and "foreground" in value:
                                    value = resolve_path(path[:position] + ("foreground",))
                                else:
                                    value = resolve_path(("UI", "colors", "foreground", "base"))
                                field_schema = child_schema(field_schema, key)
                                continue
                        parent = resolve_path(path[:position])
                        if not isinstance(parent, dict) or key not in parent:
                            branch = object_schema(field_schema, schema) or {}
                            known_colors = (schema_definition(field_schema, schema, "UIColors") or
                                            schema_definition(field_schema, schema, "BorderColors"))
                            if known_colors and key in branch.get("properties", {}):
                                value = None
                                field_schema = child_schema(field_schema, key)
                                continue
                            raise ThemeError(f"Missing theme reference: {path}")
                        value = parent[key]
                    else:
                        value = value[key]
                    field_schema = child_schema(field_schema, key)
                elif isinstance(value, list) and isinstance(part, int) and part < len(value):
                    value = value[part]
                    field_schema = (array_schema(field_schema, schema) or {}).get("items", {})
                else:
                    raise ThemeError(f"Missing theme reference: {path}")
            return value, field_schema, null_ancestor

        def resolve_value(value, field_schema, path):
            if isinstance(value, CombinedRules):
                earlier = resolve_path(path_parts(value.reference))
                if not isinstance(earlier, list):
                    raise ThemeError(f"File rules reference is not a list: {value.reference}")
                later = resolve_value(value.rules, field_schema, path + ("<rules>",))
                return later + deepcopy(earlier)
            if isinstance(value, ReferenceOverride):
                target = resolve_path(path_parts(value.reference))
                if isinstance(target, str) and schema_definition(field_schema, schema, "TextStyle"):
                    target = {"foreground": target}
                elif isinstance(target, str) and schema_definition(field_schema, schema, "ColorSet"):
                    target = {"base": target}
                if not isinstance(target, dict):
                    raise ThemeError(f"Reference with object overrides is not an object: {value.reference}")
                overrides = {key: resolve_value(child, child_schema(field_schema, key), path + (key,))
                             for key, child in value.overrides.items()}
                result = deep_merge(target, overrides)
                if schema_definition(field_schema, schema, "TextStyle"):
                    foreground = None if "foreground" in result else resolve_path(("UI", "colors", "foreground", "base"))
                    return normalize_text_style(result, foreground)
                if schema_definition(field_schema, schema, "ColorSet"):
                    shades = ("base", "light", "lightest", "dark", "darkest", "unvariable", "shade_strength")
                    if not all(shade in result for shade in shades):
                        name = path[-1] if len(path) >= 3 and path[-3:-1] == ("colors", "palette") else None
                        return normalize_color_variants(result, color_strength(), name)
                return result
            if isinstance(value, str):
                if value.startswith("@@"):
                    return value[1:]
                if value.startswith("@theme."):
                    target_path = path_parts(value)
                    target = deepcopy(resolve_path(target_path))
                    if schema_definition(field_schema, schema, "ColorSet") and isinstance(target, str) and target.startswith("#"):
                        return normalize_color_variants(target, color_strength())
                    if schema_definition(field_schema, schema, "TextStyle"):
                        if target is None:
                            _, target_schema, _ = path_value(target_path)
                            if schema_definition(target_schema, schema, "Color"):
                                target = {"foreground": None}
                        if isinstance(target, (dict, str)):
                            foreground = None
                            if isinstance(target, dict) and "foreground" not in target:
                                foreground = resolve_path(("UI", "colors", "foreground", "base"))
                            return normalize_text_style(target, foreground)
                    return target
                return value
            if isinstance(value, dict):
                result = {key: resolve_value(child, child_schema(field_schema, key), path + (key,))
                          for key, child in value.items()}
                if schema_definition(field_schema, schema, "ColorSet"):
                    name = path[-1] if len(path) >= 3 and path[-3:-1] == ("colors", "palette") else None
                    return normalize_color_variants(result, color_strength(), name)
                if schema_definition(field_schema, schema, "TextStyle"):
                    foreground = None if "foreground" in result else resolve_path(("UI", "colors", "foreground", "base"))
                    return normalize_text_style(result, foreground)
                if schema_definition(field_schema, schema, "Region") and result:
                    return normalize_region(result, resolve_path(("UI", "colors")) or {})
                if schema_definition(field_schema, schema, "Component") and result:
                    # Derive states here too: references may point at a generated
                    # state, before the final normalization pass runs.
                    context = {
                        "UI": {"colors": resolve_path(("UI", "colors")), "components": {"button": result}},
                        "geometry": resolve_path(("geometry",)),
                        "effects": resolve_path(("effects",)),
                        "fonts": resolve_path(("fonts",))
                    }
                    return normalize_components(context, schema)["UI"]["components"]["button"]
                return result
            if isinstance(value, list):
                items = (array_schema(field_schema, schema) or {}).get("items", {})
                return [resolve_value(child, items, path + (index,)) for index, child in enumerate(value)]
            return value

        def resolve_path(path):
            if path in resolved:
                return deepcopy(resolved[path])
            if path in active:
                raise ThemeError(f"Cycle in theme references: {path}")
            active.add(path)
            try:
                value, field_schema, null_ancestor = path_value(path)
                result = resolve_value(value, field_schema, path)
                if result is None and path and not null_ancestor:
                    _, parent_schema, parent_is_null = path_value(path[:-1])
                    if not parent_is_null and schema_definition(parent_schema, schema, "TextStyle"):
                        if path[-1] in ("bold", "italic", "strikethrough", "dim", "reverse"):
                            result = False
                        elif path[-1] == "underline":
                            result = "none"
                resolved[path] = result
                return deepcopy(result)
            finally:
                active.remove(path)

        return resolve_value(theme, schema, ())

    def normalize_color_variants(value, strength=0.05, name=None):
        if value is None:
            return {"base": None, "lightest": None, "light": None, "dark": None,
                    "darkest": None, "unvariable": None, "shade_strength": None}
        if isinstance(value, str):
            value = {"base": value}
        result = deepcopy(value)
        unvariable = result.get("unvariable")
        if unvariable is None:
            unvariable = name in ("black", "white")
        local_strength = result.get("shade_strength")
        if local_strength is None:
            local_strength = strength
        offsets = {"base": 0, "light": 1, "lightest": 2, "dark": -1, "darkest": -2}
        if unvariable and any(result.get(key) is not None for key in ("light", "lightest", "dark", "darkest")):
            raise ThemeError(f"Unvariable color {name or ''} cannot have explicit shades")
        source_key = next((key for key in offsets if result.get(key) is not None), None)
        source = result.get(source_key) if source_key else None
        for key, offset in offsets.items():
            if key not in result:
                if source is None:
                    result[key] = None
                elif unvariable:
                    result[key] = source
                else:
                    result[key] = generate_tone(source, (offset - offsets[source_key]) * local_strength)
        result["unvariable"] = unvariable
        result["shade_strength"] = local_strength
        return result

    def normalize_text_style(value, foreground=None):
        if isinstance(value, str):
            value = {"foreground": value}
        value = deepcopy(value) if isinstance(value, dict) else {}
        if "foreground" not in value:
            value["foreground"] = foreground
        value.setdefault("background", None)
        for field in ("bold", "italic", "strikethrough", "dim", "reverse"):
            if value.get(field) is None:
                value[field] = False
        if value.get("underline") is None:
            value["underline"] = "none"
        if "underline_color" not in value:
            value["underline_color"] = value["foreground"]
        return value

    def inherit_effect_scopes(theme, schema):
        """ Make inherited effect scopes available before resolving references. """
        effects = theme.get("effects")
        if not isinstance(effects, dict):
            return theme
        for name, scoped in effects.items():
            if not isinstance(scoped, dict) or "default" not in scoped:
                continue
            default = scoped["default"]
            for scope in schema["$defs"]["Scoped_" + name]["properties"]:
                if scope == "default":
                    continue
                inherited = scoped.get("window_bg", default) if name == "blur" and scope == "overlay" else default
                if scope not in scoped:
                    scoped[scope] = deepcopy(inherited)
                elif scoped[scope] is not None and isinstance(scoped[scope], dict) and inherited is not None:
                    scoped[scope] = deep_merge(inherited, scoped[scope])
        return theme

    def normalize_effects(theme, schema):
        """ Expand every effect scope, inheriting from its default when omitted. """
        effects = theme.get("effects")
        if not isinstance(effects, dict):
            effects = {}
        for name in schema["$defs"]["Effects"]["properties"]:
            raw = effects.get(name)
            raw = raw if isinstance(raw, dict) else {}
            scope_schema = schema["$defs"]["Scoped_" + name]
            fields = schema["$defs"]["Effect_" + name]["properties"]
            default = raw.get("default")
            default = default if isinstance(default, dict) else {}
            scopes = {}
            for scope in scope_schema["properties"]:
                if scope in raw and raw[scope] is None:
                    scopes[scope] = {field: None for field in fields}
                elif scope == "default":
                    scopes[scope] = {field: deepcopy(default.get(field)) for field in fields}
                else:
                    specific = raw.get(scope, {})
                    combined = deep_merge(default, specific) if isinstance(specific, dict) else {}
                    scopes[scope] = {field: deepcopy(combined.get(field)) for field in fields}
            effects[name] = scopes
        theme["effects"] = effects
        return theme

    def normalize_powerline_characters(theme, schema):
        """ Complete separator pairs while keeping app-specific overrides partial. """
        ui = theme.get("UI")
        if not isinstance(ui, dict):
            return theme
        defaults = {"section": {"left": "", "right": ""},
                    "component": {"left": "", "right": ""}}
        shared = ui.get("powerline_characters")
        if shared is None:
            ui["powerline_characters"] = deepcopy(defaults)
        elif isinstance(shared, dict):
            for name in ("section", "component"):
                if shared.get(name) is None:
                    shared[name] = {}
                if isinstance(shared[name], dict):
                    for side in ("left", "right"):
                        if shared[name].get(side) is None:
                            shared[name][side] = ""

        fallback = {name: {side: f"@theme.UI.powerline_characters.{name}.{side}"
                           for side in ("left", "right")}
                    for name in ("section", "component")}

        def visit(value, field_schema):
            if (schema_definition(field_schema, schema, "Separators") or
                schema_definition(field_schema, schema, "PartialSeparators")):
                if not isinstance(value, dict):
                    return value
                overrides = deepcopy(value)
                for name in ("section", "component"):
                    if overrides.get(name, False) is None:
                        overrides.pop(name)
                    elif isinstance(overrides.get(name), dict):
                        overrides[name] = {key: child for key, child in overrides[name].items() if child is not None}
                return deep_merge(fallback, overrides)
            branch = object_schema(field_schema, schema)
            if not isinstance(value, dict) or branch is None:
                return value
            props = branch.get("properties", {})
            extra = branch.get("additionalProperties", {})
            result = {key: visit(child, props.get(key, extra) if isinstance(extra, dict) else props.get(key, {}))
                      for key, child in value.items()}
            if "powerline_characters" in props and "powerline_characters" not in result:
                result["powerline_characters"] = deepcopy(fallback)
            return result

        if "apps" in theme:
            theme["apps"] = visit(theme["apps"], schema["properties"]["apps"])
        if "components" in ui:
            ui["components"] = visit(ui["components"], schema["$defs"]["Components"])
        return theme

    def normalize_terminal_colors(theme):
        """ Use the palette for ANSI entries that weren't supplied by the theme. """
        colors = theme.get("colors")
        if not isinstance(colors, dict):
            return theme
        terminal = colors.get("terminal")
        if not isinstance(terminal, dict):
            terminal = {}
            colors["terminal"] = terminal
        palette = colors.get("palette") or {}
        ansi = terminal.get("ansi")
        if not isinstance(ansi, dict):
            # An explicit null means no ANSI overrides, not a request for defaults.
            if "ansi" in terminal and ansi is None:
                return theme
            ansi = {}
            terminal["ansi"] = ansi
        names = ("black", "red", "green", "yellow", "blue", "purple", "cyan", "white")
        for index in range(16):
            key = str(index)
            if key not in ansi:
                name = names[index % 8]
                color = palette.get(name)
                if color is None:
                    ansi[key] = None
                else:
                    shade = "light" if index >= 8 else "base"
                    # Let reference resolution generate missing palette shades.
                    ansi[key] = f"@theme.colors.palette.{name}.{shade}"
        return theme

    def normalize_measurement(value, dpi, positive=False):
        if value is None or isinstance(value, (int, float)):
            return value
        if not isinstance(value, str):
            raise ThemeError(f"Invalid font measurement: {value}")
        match = re.fullmatch(r"(-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))(px|pt)", value)
        if not match:
            raise ThemeError(f"Invalid font measurement: {value}")
        number = float(match.group(1))
        if positive and number <= 0:
            raise ThemeError(f"Font measurement must be positive: {value}")
        return number * dpi / 72 if match.group(2) == "pt" else number

    def inherit_font_sizes(theme):
        """ Make inherited global font slots available to theme references. """
        fonts = theme.get("fonts")
        if not isinstance(fonts, dict):
            return theme
        sizes = fonts.get("sizes")
        if not isinstance(sizes, dict):
            sizes = {}
        normal = fonts.get("normal")
        if not isinstance(normal, dict):
            normal = {}
        for name in ("normal", "serif", "monospace", "title", "small"):
            slot = fonts.get(name)
            if name in fonts and slot is None:
                continue
            if slot is not None and not isinstance(slot, dict):
                continue
            inherited = {} if name == "normal" else deepcopy(normal)
            inherited["sizes"] = deep_merge(sizes, inherited.get("sizes") or {})
            fonts[name] = deep_merge(inherited, slot or {})
        return theme

    def normalize_fonts(theme, schema):
        """ Resolve font fallbacks and convert font measurements to pixels. """
        dpi = detect_system_dpi()
        installed = None
        checked_fonts = False
        missing = set()
        warned_unavailable = False
        fonts = theme.get("fonts") or {}
        sizes = fonts.get("sizes") or {}

        def normalize_slot(value, fallback):
            nonlocal installed, checked_fonts, warned_unavailable
            if not isinstance(value, dict):
                value = {}
            result = deep_merge(fallback, value)
            family = result.get("family")
            if family is not None:
                names = [family] if isinstance(family, str) else family
                if not checked_fonts:
                    installed = detect_installed_fonts()
                    checked_fonts = True
                if installed is None:
                    if not warned_unavailable:
                        debug_warnings.append("Couldn't check installed fonts; font families were omitted")
                        warned_unavailable = True
                    result["family"] = None
                else:
                    result["family"] = None
                    for name in names:
                        if name.casefold() in installed:
                            result["family"] = name
                            break
                        if name.casefold() not in missing:
                            debug_warnings.append(f"Font not installed: {name}")
                            missing.add(name.casefold())
            slot_sizes = result.get("sizes")
            if not isinstance(slot_sizes, dict):
                slot_sizes = {}
            result["sizes"] = deep_merge(sizes, slot_sizes)
            for key, amount in result["sizes"].items():
                result["sizes"][key] = normalize_measurement(amount, dpi, positive=True)
            for key in ("letter_spacing", "line_height"):
                if key in result:
                    result[key] = normalize_measurement(result[key], dpi, positive=(key == "line_height"))
            return result

        normal = fonts.get("normal") if isinstance(fonts.get("normal"), dict) else {}
        for key in ("normal", "serif", "monospace", "title", "small"):
            # Other slots inherit from normal, while their own values win.
            fonts[key] = normalize_slot(fonts.get(key), {} if key == "normal" else normal)
        fonts["sizes"] = {key: normalize_measurement(value, dpi, positive=True) for key, value in sizes.items()}
        theme["fonts"] = fonts

        def visit(value, field_schema):
            if schema_definition(field_schema, schema, "FontSlot"):
                return normalize_slot(value, normal) if value is not None else None
            branch = object_schema(field_schema, schema)
            if isinstance(value, dict) and branch:
                props = branch.get("properties", {})
                extra = branch.get("additionalProperties", {})
                return {key: visit(child, props.get(key, extra) if isinstance(extra, dict) else props.get(key, {}))
                        for key, child in value.items()}
            if isinstance(value, list):
                return [visit(child, {}) for child in value]
            return value

        # The global font slots were handled above; visit explicit app/UI slots.
        for section in ("apps", "UI"):
            if section in theme:
                theme[section] = visit(theme[section], schema["properties"][section])
        return theme


    def normalize_region(value, colors):
        """ Inherit a region's visual colors into its individual states. """
        if not isinstance(value, dict) or not value:
            return value
        base = {}
        for field, source in (("background", "background"), ("foreground", "foreground"), ("border_color", "border")):
            if source in value:
                base[field] = value[source]
        style = value.get("style")
        if isinstance(style, dict):
            base = deep_merge(base, style)
        normal = value.get("normal")
        if isinstance(normal, dict):
            base = deep_merge(base, normal)
        value = deepcopy(value)
        if "style" not in value:
            value["style"] = deepcopy(base)
        if "normal" not in value:
            value["normal"] = deepcopy(base)
        borders = colors.get("border") or {}
        focus = borders.get("focused") or {}
        focus = focus.get("base") if isinstance(focus, dict) else None
        for state in ("hover", "focus", "selected", "active", "inactive", "unread"):
            if state in value and value[state] is None:
                continue
            default = deepcopy(base)
            if state == "hover" and isinstance(default.get("background"), str):
                default["background"] = generate_tone(default["background"], 0.05)
            if state == "focus" and focus is not None:
                default["border_color"] = focus
            selected = colors.get("selection" if state == "selected" else "accent")
            if state in ("selected", "active", "unread") and isinstance(selected, dict) and selected.get("base") is not None:
                default["background"] = selected["base"]
            value[state] = deep_merge(default, value[state]) if isinstance(value.get(state), dict) else default
        return value

    def normalize_components(theme, schema):
        """ Give styled components shared geometry, effects, and state defaults. """
        ui = theme.get("UI") or {}
        colors = ui.get("colors") or {}

        def color(name):
            value = colors.get(name)
            return value.get("base") if isinstance(value, dict) else None

        border = colors.get("border") or {}
        border_base = border.get("base") or {}
        border_focus = border.get("focused") or {}
        normal_border = border_base.get("base") if isinstance(border_base, dict) else None
        focus_border = border_focus.get("base") if isinstance(border_focus, dict) else None
        effects = theme.get("effects") or {}
        default_effects = {name: value.get("default") for name, value in effects.items() if isinstance(value, dict)}
        fonts = theme.get("fonts") or {}
        defaults = {"foreground": color("foreground"), "background": color("background"),
                    "border_color": normal_border, "geometry": theme.get("geometry"),
                    "effects": default_effects, "font": fonts.get("normal")}

        def visit(value, field_schema):
            if schema_definition(field_schema, schema, "Component"):
                if not isinstance(value, dict) or not any(isinstance(state, dict) and state for state in value.values()):
                    return value
                original = value
                normal = original.get("normal")
                base = deep_merge(defaults, normal if isinstance(normal, dict) else {})
                states = {}
                for name in schema["$defs"]["Component"]["properties"]:
                    # An explicit null is an empty state, not an inherited one.
                    if name in original and original[name] is None:
                        states[name] = None
                        continue
                    state = deepcopy(base)
                    if name == "hover" and isinstance(state.get("background"), str):
                        state["background"] = generate_tone(state["background"], 0.05)
                    if name == "pressed" and isinstance(state.get("background"), str):
                        state["background"] = generate_tone(state["background"], -0.05)
                    if name == "focus" and focus_border is not None:
                        state["border_color"] = focus_border
                    if name == "selected" and color("selection") is not None:
                        state["background"] = color("selection")
                    if name == "active" and color("accent") is not None:
                        state["background"] = color("accent")
                    if name == "disabled":
                        text = state.get("text")
                        state["text"] = deep_merge({"dim": True}, text if isinstance(text, dict) else {})
                    if isinstance(original.get(name), dict):
                        state = deep_merge(state, original[name])
                    states[name] = state
                return states
            branch = object_schema(field_schema, schema)
            if isinstance(value, dict) and branch:
                props = branch.get("properties", {})
                extra = branch.get("additionalProperties", {})
                return {key: visit(child, props.get(key, extra) if isinstance(extra, dict) else props.get(key, {}))
                        for key, child in value.items()}
            if isinstance(value, list):
                return [visit(child, {}) for child in value]
            return value

        if "UI" in theme:
            theme["UI"] = visit(theme["UI"], schema["properties"]["UI"])
        return theme

    def empty_fields(field_schema, schema):
        """ Expand an unstyled component without inventing any style values. """
        branch = object_schema(field_schema, schema)
        if branch:
            return {key: empty_fields(child, schema) for key, child in branch.get("properties", {}).items()}
        return None

    def warn_low_contrast(theme, schema):
        """ Warn about known text/background pairs; never change their colors. """
        seen = set()

        def rgba(color):
            if not isinstance(color, str) or not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", color):
                return None
            digits = color[1:]
            if len(digits) in (3, 4):
                digits = "".join(char * 2 for char in digits)
            if len(digits) == 6:
                digits += "ff"
            return tuple(int(digits[index:index + 2], 16) / 255 for index in (0, 2, 4, 6))

        def blend(color, background):
            return tuple(color[i] * color[3] + background[i] * (1 - color[3]) for i in range(3)) + (1.0,)

        def luminance(color):
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in color[:3]]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        ui = theme.get("UI") or {}
        colors = ui.get("colors") or {}
        ui_background = (colors.get("background") or {}).get("base")
        backdrop = rgba(ui_background)
        if backdrop is not None and backdrop[3] != 1:
            backdrop = None

        def check(foreground, background, path):
            fg, bg = rgba(foreground), rgba(background)
            if fg is None or bg is None:
                return
            if bg[3] != 1:
                if backdrop is None or background == ui_background:
                    return
                bg = blend(bg, backdrop)
            if fg[3] != 1:
                fg = blend(fg, bg)
            light, dark = sorted((luminance(fg), luminance(bg)), reverse=True)
            ratio = (light + 0.05) / (dark + 0.05)
            pair = (tuple(round(v, 5) for v in fg), tuple(round(v, 5) for v in bg))
            if ratio < 4.5 and pair not in seen:
                seen.add(pair)
                debug_warnings.append(f"Low contrast at {'.'.join(str(part) for part in path)}: {ratio:.2f}:1")

        ui_foreground = (colors.get("foreground") or {}).get("base")
        check(ui_foreground, ui_background, ("UI", "colors"))
        text_colors = colors.get("text") or {}
        if isinstance(text_colors, dict):
            for name, color in text_colors.items():
                check(color, ui_background, ("UI", "colors", "text", name))

        def visit(value, field_schema, path, background):
            if not isinstance(value, (dict, list)):
                return
            if isinstance(value, list):
                for index, child in enumerate(value):
                    visit(child, {}, path + (index,), background)
                return
            if schema_definition(field_schema, schema, "TextStyle"):
                check(value.get("foreground"), value.get("background") or background, path)
                return
            is_editor_area = schema_definition(field_schema, schema, "EditorArea")
            if is_editor_area:
                area_background = value.get("background")
                if isinstance(area_background, dict):
                    # Editor background is stored as the foreground color of a text style.
                    background = area_background.get("foreground")
            if schema_definition(field_schema, schema, "Region") or schema_definition(field_schema, schema, "UIStyle"):
                background = value.get("background")
                check(value.get("foreground"), background, path)
            if schema_definition(field_schema, schema, "TerminalColors"):
                background = value.get("background")
                check(value.get("foreground"), background, path)
                selection = value.get("selection") or {}
                if isinstance(selection, dict):
                    check(selection.get("foreground"), selection.get("background"), path + ("selection",))
                tabs = value.get("tabs") or {}
                if isinstance(tabs, dict):
                    for state in ("active", "inactive"):
                        check(tabs.get(state + "_foreground"), tabs.get(state + "_background"), path + ("tabs", state))
            branch = object_schema(field_schema, schema)
            if branch is None:
                return
            props = branch.get("properties", {})
            extra = branch.get("additionalProperties", {})
            for key, child in value.items():
                # These editor fields hold paint colors, not foreground text colors.
                if is_editor_area and key in ("background", "current_line", "selection", "cursor", "cursor_line", "border"):
                    continue
                if key in ("line_background", "border") and (schema_definition(field_schema, schema, "DiagnosticStyle") or
                                                                schema_definition(field_schema, schema, "DiffStyle")):
                    continue
                child_schema = props.get(key, extra if isinstance(extra, dict) else {})
                visit(child, child_schema, path + (key,), background)

        for section in ("UI", "apps"):
            if section in theme:
                visit(theme[section], schema["properties"][section], (section,), ui_background)
        terminal = (theme.get("colors") or {}).get("terminal")
        if isinstance(terminal, dict):
            visit(terminal, {"$ref": "#/$defs/TerminalColors"}, ("colors", "terminal"), ui_background)
        return debug_warnings

    def materialize_theme(value, field_schema, schema, foreground=None):
        start = perf_counter()
        result = _final_normalization(value, field_schema, schema, foreground)
        debug_info.append(f"Final normalization completed in {perf_counter() - start:.3f} seconds")
        return result

    def _final_normalization(value, field_schema, schema, foreground=None):
        """ One last pass of normalization for the final theme object. Not to be
        confused with normalize_layer(). """
        if schema_definition(field_schema, schema, "Component"):
            if not isinstance(value, dict) or not any(isinstance(state, dict) and state for state in value.values()):
                return empty_fields(field_schema, schema)
            component = schema["$defs"]["Component"]["properties"]
            return {name: (empty_fields(child, schema) if value.get(name) is None
                           else _final_normalization(value[name], child, schema, foreground))
                    for name, child in component.items()}
        if value is None and (schema_definition(field_schema, schema, "Region") or
                              schema_definition(field_schema, schema, "UIStyle")):
            return empty_fields(field_schema, schema)
        if schema_definition(field_schema, schema, "TextStyle"):
            return normalize_text_style(value, foreground)
        if schema_definition(field_schema, schema, "ColorSet"):
            if value is None:
                return normalize_color_variants(None)
            if isinstance(value, (str, dict)):
                return normalize_color_variants(value) if isinstance(value, str) else value
        if isinstance(value, list):
            items = (array_schema(field_schema, schema) or {}).get("items", {})
            return [_final_normalization(child, items, schema, foreground) for child in value]
        branch = object_schema(field_schema, schema)
        if branch and (isinstance(value, dict) or value is None):
            value = value if isinstance(value, dict) else {}
            result = {}
            for key, child in branch.get("properties", {}).items():
                # Keep optional per-app settings sparse.
                if key == "per_app" and key not in value:
                    result[key] = {}
                else:
                    result[key] = _final_normalization(value.get(key), child, schema, foreground)
            for key, child in value.items():
                if key not in result:
                    extra = branch.get("additionalProperties", {})
                    result[key] = _final_normalization(child, extra if isinstance(extra, dict) else {}, schema, foreground)
            return result
        return value

    def inherit_editor_color_references(theme):
        """ Make inherited editor colors available to references before resolving. """
        apps = theme.get("apps")
        if apps is None:
            apps = {}
            theme["apps"] = apps
        if not isinstance(apps, dict):
            return theme
        editor = apps.get("code_editor")
        if editor is None:
            editor = {}
            apps["code_editor"] = editor
        if not isinstance(editor, dict):
            return theme
        interface = editor.get("interface")
        if interface is None:
            interface = {}
            editor["interface"] = interface
        if not isinstance(interface, dict):
            return theme
        area = interface.get("editor")
        if area is None:
            area = {}
            interface["editor"] = area
        if not isinstance(area, dict):
            return theme
        ui = theme.get("UI")
        colors = ui.get("colors") if isinstance(ui, dict) else None
        if isinstance(colors, dict):
            for name in ("background", "foreground"):
                if name not in area and colors.get(name) is not None:
                    area[name] = {"foreground": f"@theme.UI.colors.{name}.base"}
        return theme


    def inherit_apps(theme, schema):
        """ Fill shared editor colors and merge each app with its category. """
        ui = theme.get("UI") or {}
        colors = ui.get("colors") or {}
        background = (colors.get("background") or {}).get("base")
        foreground = (colors.get("foreground") or {}).get("base")
        apps = theme.get("apps") or {}
        editor = apps.get("code_editor") or {}
        interface = editor.get("interface")
        if not isinstance(interface, dict):
            interface = {}
        area = interface.get("editor")
        if not isinstance(area, dict):
            area = {}
        if "background" not in area and background is not None:
            area["background"] = {"foreground": background}
        if "foreground" not in area and foreground is not None:
            area["foreground"] = {"foreground": foreground}
        interface["editor"] = area
        editor["interface"] = interface
        apps["code_editor"] = editor
        return theme

    # A single-layer load resolves only that file; it doesn't add defaults.
    if not full:
        return resolve_references(final, schema)

    # Make inherited values available before resolving @theme references.
    final = inherit_ui_colors(final, schema)
    final = normalize_terminal_colors(final)
    final = inherit_font_sizes(final)
    final = inherit_effect_scopes(final, schema)
    final = inherit_editor_color_references(final)
    final = normalize_powerline_characters(final, schema)
    final = resolve_references(final, schema)
    validate_layer(final, schema, required=True)
    final = normalize_effects(final, schema)
    final = inherit_apps(final, schema)
    check_wallpaper(final)
    check_desktop_themes(final)
    final = normalize_fonts(final, schema)
    final = normalize_components(final, schema)
    ui = final.get("UI") or {}
    foreground = ((ui.get("colors") or {}).get("foreground") or {}).get("base")
    final = materialize_theme(final, schema, schema, foreground)

    return final


class ThemeNode:
    """ This is the part that allows dot-notation (theme.UI.colors instead of theme["UI"]["colors"]) """
    def __init__(self, data: dict):
        for key, value in data.items():
            self.__dict__[key] = ThemeNode.convert(value)

    @classmethod
    def convert(cls, value):
        if isinstance(value, dict):
            return ThemeNode(value)
        if isinstance(value, list):
            return [cls.convert(item) for item in value]
        return value

    def __getitem__(self, key):
        return self.__dict__[str(key)]


class Theme(ThemeNode):
    """ This is the main part that's called by any outside files """
    @classmethod
    def load_full(cls, theme_name=None) -> "Theme":
        """ Loads FULL theme, all 4 layers """
        debug_info.clear()
        debug_warnings.clear()
        # config stuff first
        config = Config.load()
        # make sure theme exists
        theme_name = theme_name if theme_name is not None else config.selected_theme
        if not theme_name:
            raise ThemeError("No theme is selected")
        if Path(theme_name).name != theme_name or theme_name in (".", ".."):
            raise ThemeError("You need to input a theme name, not a theme path")
        # load and validate the schema once
        schema = load_schema()
        start = perf_counter()
        Draft202012Validator.check_schema(schema)
        debug_info.append(f"Schema validated in {perf_counter() - start:.3f} seconds")
        # === defaults ============================================================================
        with as_file(files("lute").joinpath("defaults.jsonc")) as file:
            defaults = load_jsonc(file)
        validate_layer(defaults, schema)
        # === user defaults =======================================================================
        user_defaults_path = config.lute_dir / "user-defaults.jsonc"
        user_defaults = load_jsonc(user_defaults_path) if user_defaults_path.exists() else {}
        validate_layer(user_defaults, schema)
        # === selected theme ======================================================================
        selected = load_jsonc(config.themes_dir / f"{theme_name}.jsonc")
        validate_layer(selected, schema, required=True)
        validate_metadata(selected)
        # === user overrides ======================================================================
        user_overrides_path = config.lute_dir / "user-overrides.jsonc"
        user_overrides = load_jsonc(user_overrides_path) if user_overrides_path.exists() else {}
        validate_layer(user_overrides, schema)

        base = {}
        for overrides in (defaults, user_defaults, selected, user_overrides):
            overrides = normalize_layer(overrides, schema, schema)
            base = merge_layers(base, overrides, schema)

        final = final_normalization(base, schema)
        theme = cls(final)
        theme.warnings = list(dict.fromkeys(debug_warnings))
        return theme

    @classmethod
    def load_file(cls) -> "Theme":
        """ Loads a single file (often useful for performance) """
        debug_info.clear()
        debug_warnings.clear()
        config = Config.load()
        theme_name = config.selected_theme
        if not theme_name:
            raise ThemeError("No theme is selected")
        if Path(theme_name).name != theme_name or theme_name in (".", ".."):
            raise ThemeError("Theme name must not contain a path")
        schema = load_schema()
        start = perf_counter()
        Draft202012Validator.check_schema(schema)
        debug_info.append(f"Schema validated in {perf_counter() - start:.3f} seconds")
        selected = load_jsonc(config.themes_dir / f"{theme_name}.jsonc")
        validate_layer(selected, schema, required=True)
        selected = normalize_layer(selected, schema, schema)
        selected = final_normalization(selected, schema, full=False)
        theme = cls(selected)
        theme.warnings = []
        return theme
