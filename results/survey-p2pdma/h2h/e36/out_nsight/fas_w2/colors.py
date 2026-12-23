"""
Provides X11-based color templates for the Recipe System. Converts between color names and their corresponding rgba/hex color values.
Colors are automatically adjusted based on Jupyter's current light or dark theme. Will also adjust Plotly template to match the detected theme.

Note: If the Jupyter theme is changed after running a recipe, the colors will not automatically update.
To update the colors to the new theme, you will need to re-run the recipe's code cells.
"""

import ipyvuetify as v
import plotly.io as pio

# X11 color names mapped to (light_value, dark_value) tuples
# Grayscale colors are inverted for dark mode
# All other colors use the same value in both themes
_X11_COLORS = {
    "AliceBlue": (0xFFF0F8FF, 0xFFF0F8FF),
    "AntiqueWhite": (0xFFFAEBD7, 0xFFFAEBD7),
    "Aqua": (0xFF00FFFF, 0xFF00FFFF),
    "Aquamarine": (0xFF7FFFD4, 0xFF7FFFD4),
    "Azure": (0xFFF0FFFF, 0xFFF0FFFF),
    "Beige": (0xFFF5F5DC, 0xFFF5F5DC),
    "Bisque": (0xFFFFE4C4, 0xFFFFE4C4),
    "Black": (0xFF000000, 0xFFFFFFFF),  # Inverted for dark mode
    "BlanchedAlmond": (0xFFFFEBCD, 0xFFFFEBCD),
    "Blue": (0xFF0000FF, 0xFF0000FF),
    "BlueViolet": (0xFF8A2BE2, 0xFF8A2BE2),
    "Brown": (0xFFA52A2A, 0xFFA52A2A),
    "BurlyWood": (0xFFDEB887, 0xFFDEB887),
    "CadetBlue": (0xFF5F9EA0, 0xFF5F9EA0),
    "Chartreuse": (0xFF7FFF00, 0xFF7FFF00),
    "Chocolate": (0xFFD2691E, 0xFFD2691E),
    "Coral": (0xFFFF7F50, 0xFFFF7F50),
    "CornflowerBlue": (0xFF6495ED, 0xFF6495ED),
    "Cornsilk": (0xFFFFF8DC, 0xFFFFF8DC),
    "Crimson": (0xFFDC143C, 0xFFDC143C),
    "Cyan": (0xFF00FFFF, 0xFF00FFFF),
    "DarkBlue": (0xFF00008B, 0xFF00008B),
    "DarkCyan": (0xFF008B8B, 0xFF008B8B),
    "DarkEmerald": (0xFF009823, 0xFF009823),
    "DarkGoldenrod": (0xFFB8860B, 0xFFB8860B),
    "DarkGray": (0xFFA9A9A9, 0xFF565656),  # Inverted for dark mode
    "DarkGreen": (0xFF006400, 0xFF006400),
    "DarkKhaki": (0xFFBDB76B, 0xFFBDB76B),
    "DarkMagenta": (0xFF8B008B, 0xFF8B008B),
    "DarkOliveGreen": (0xFF556B2F, 0xFF556B2F),
    "DarkOrange": (0xFFFF8C00, 0xFFFF8C00),
    "DarkOrchid": (0xFF9932CC, 0xFF9932CC),
    "DarkRed": (0xFF8B0000, 0xFF8B0000),
    "DarkSalmon": (0xFFE9967A, 0xFFE9967A),
    "DarkSeaGreen": (0xFF8FBC8F, 0xFF8FBC8F),
    "DarkSlateBlue": (0xFF483D8B, 0xFF483D8B),
    "DarkSlateGray": (0xFF2F4F4F, 0xFF2F4F4F),
    "DarkTurquoise": (0xFF00CED1, 0xFF00CED1),
    "DarkViolet": (0xFF9400D3, 0xFF9400D3),
    "DeepPink": (0xFFFF1493, 0xFFFF1493),
    "DeepSkyBlue": (0xFF00BFFF, 0xFF00BFFF),
    "DimGray": (0xFF696969, 0xFF969696),  # Inverted for dark mode
    "DodgerBlue": (0xFF1E90FF, 0xFF1E90FF),
    "Emerald": (0xFF1AB85D, 0xFF1AB85D),
    "Firebrick": (0xFFB22222, 0xFFB22222),
    "FloralWhite": (0xFFFFFAF0, 0xFFFFFAF0),
    "ForestGreen": (0xFF228B22, 0xFF228B22),
    "Fuchsia": (0xFFFF00FF, 0xFFFF00FF),
    "Gainsboro": (0xFFDCDCDC, 0xFF232323),  # Inverted for dark mode
    "GhostWhite": (0xFFF8F8FF, 0xFFF8F8FF),
    "Gold": (0xFFFFD700, 0xFFFFD700),
    "Goldenrod": (0xFFDAA520, 0xFFDAA520),
    "Gray": (0xFF808080, 0xFF7F7F7F),  # Inverted for dark mode
    "Green": (0xFF008000, 0xFF008000),
    "GreenYellow": (0xFFADFF2F, 0xFFADFF2F),
    "Honeydew": (0xFFF0FFF0, 0xFFF0FFF0),
    "HotPink": (0xFFFF69B4, 0xFFFF69B4),
    "IndianRed": (0xFFCD5C5C, 0xFFCD5C5C),
    "Indigo": (0xFF4B0082, 0xFF4B0082),
    "Ivory": (0xFFFFFFF0, 0xFFFFFFF0),
    "Khaki": (0xFFF0E68C, 0xFFF0E68C),
    "Lavender": (0xFFE6E6FA, 0xFFE6E6FA),
    "LavenderBlush": (0xFFFFF0F5, 0xFFFFF0F5),
    "LawnGreen": (0xFF7CFC00, 0xFF7CFC00),
    "LemonChiffon": (0xFFFFFACD, 0xFFFFFACD),
    "LightBlue": (0xFFADD8E6, 0xFFADD8E6),
    "LightCoral": (0xFFF08080, 0xFFF08080),
    "LightCyan": (0xFFE0FFFF, 0xFFE0FFFF),
    "LightGoldenrodYellow": (0xFFFAFAD2, 0xFFFAFAD2),
    "LightGray": (0xFFD3D3D3, 0xFF2C2C2C),  # Inverted for dark mode
    "LightGreen": (0xFF90EE90, 0xFF90EE90),
    "LightPink": (0xFFFFB6C1, 0xFFFFB6C1),
    "LightSalmon": (0xFFFFA07A, 0xFFFFA07A),
    "LightSeaGreen": (0xFF20B2AA, 0xFF20B2AA),
    "LightSkyBlue": (0xFF87CEFA, 0xFF87CEFA),
    "LightSlateGray": (0xFF778899, 0xFF778899),
    "LightSteelBlue": (0xFFB0C4DE, 0xFFB0C4DE),
    "LightYellow": (0xFFFFFFE0, 0xFFFFFFE0),
    "Lime": (0xFF00FF00, 0xFF00FF00),
    "LimeGreen": (0xFF32CD32, 0xFF32CD32),
    "Linen": (0xFFFAF0E6, 0xFFFAF0E6),
    "Magenta": (0xFFFF00FF, 0xFFFF00FF),
    "Maroon": (0xFF800000, 0xFF800000),
    "MediumAquamarine": (0xFF66CDAA, 0xFF66CDAA),
    "MediumBlue": (0xFF0000CD, 0xFF0000CD),
    "MediumOrchid": (0xFFBA55D3, 0xFFBA55D3),
    "MediumPurple": (0xFF9370DB, 0xFF9370DB),
    "MediumSeaGreen": (0xFF3CB371, 0xFF3CB371),
    "MediumSlateBlue": (0xFF7B68EE, 0xFF7B68EE),
    "MediumSpringGreen": (0xFF00FA9A, 0xFF00FA9A),
    "MediumTurquoise": (0xFF48D1CC, 0xFF48D1CC),
    "MediumVioletRed": (0xFFC71585, 0xFFC71585),
    "MidnightBlue": (0xFF191970, 0xFF191970),
    "MintCream": (0xFFF5FFFA, 0xFFF5FFFA),
    "MistyRose": (0xFFFFE4E1, 0xFFFFE4E1),
    "Moccasin": (0xFFFFE4B5, 0xFFFFE4B5),
    "NavajoWhite": (0xFFFFDEAD, 0xFFFFDEAD),
    "Navy": (0xFF000080, 0xFF000080),
    "OldLace": (0xFFFDF5E6, 0xFFFDF5E6),
    "Olive": (0xFF808000, 0xFF808000),
    "OliveDrab": (0xFF6B8E23, 0xFF6B8E23),
    "Orange": (0xFFFFA500, 0xFFFFA500),
    "OrangeRed": (0xFFFF4500, 0xFFFF4500),
    "Orchid": (0xFFDA70D6, 0xFFDA70D6),
    "PaleGoldenrod": (0xFFEEE8AA, 0xFFEEE8AA),
    "PaleGreen": (0xFF98FB98, 0xFF98FB98),
    "PaleTurquoise": (0xFFAFEEEE, 0xFFAFEEEE),
    "PaleVioletRed": (0xFFDB7093, 0xFFDB7093),
    "PapayaWhip": (0xFFFFEFD5, 0xFFFFEFD5),
    "PeachPuff": (0xFFFFDAB9, 0xFFFFDAB9),
    "Peru": (0xFFCD853F, 0xFFCD853F),
    "Pink": (0xFFFFC0CB, 0xFFFFC0CB),
    "Plum": (0xFFDDA0DD, 0xFFDDA0DD),
    "PowderBlue": (0xFFB0E0E6, 0xFFB0E0E6),
    "Purple": (0xFF800080, 0xFF800080),
    "Red": (0xFFFF0000, 0xFFFF0000),
    "RosyBrown": (0xFFBC8F8F, 0xFFBC8F8F),
    "RoyalBlue": (0xFF4169E1, 0xFF4169E1),
    "SaddleBrown": (0xFF8B4513, 0xFF8B4513),
    "Salmon": (0xFFFA8072, 0xFFFA8072),
    "SandyBrown": (0xFFF4A460, 0xFFF4A460),
    "SeaGreen": (0xFF2E8B57, 0xFF2E8B57),
    "SeaShell": (0xFFFFF5EE, 0xFFFFF5EE),
    "Sienna": (0xFFA0522D, 0xFFA0522D),
    "Silver": (0xFFC0C0C0, 0xFF3F3F3F),  # Inverted for dark mode
    "SkyBlue": (0xFF87CEEB, 0xFF87CEEB),
    "SlateBlue": (0xFF6A5ACD, 0xFF6A5ACD),
    "SlateGray": (0xFF708090, 0xFF708090),
    "Snow": (0xFFFFFAFA, 0xFFFFFAFA),
    "SpringGreen": (0xFF00FF7F, 0xFF00FF7F),
    "SteelBlue": (0xFF4682B4, 0xFF4682B4),
    "Tan": (0xFFD2B48C, 0xFFD2B48C),
    "Teal": (0xFF008080, 0xFF008080),
    "Thistle": (0xFFD8BFD8, 0xFFD8BFD8),
    "Tomato": (0xFFFF6347, 0xFFFF6347),
    "Turquoise": (0xFF40E0D0, 0xFF40E0D0),
    "Violet": (0xFFEE82EE, 0xFFEE82EE),
    "Wheat": (0xFFF5DEB3, 0xFFF5DEB3),
    "White": (0xFFFFFFFF, 0xFF000000),  # Inverted for dark mode
    "WhiteSmoke": (0xFFF5F5F5, 0xFF0A0A0A),  # Inverted for dark mode
    "Yellow": (0xFFFFFF00, 0xFFFFFF00),
    "YellowGreen": (0xFF9ACD32, 0xFF9ACD32),
}

# Global state for theme detection
_theme_override = None  # Can be 'light', 'dark', or None (auto-detect)
_plotly_control_enabled = True  # If False, don't set Plotly template
_cached_theme = None  # Cached detected theme to avoid repeated detections


def get_color_hex(color_name: str, default: str = "#000000") -> str:
    """
    Get color by X11 name as an hex string.

    Args:
        color_name: X11 color name (case-sensitive). Name should fit for Light mode theme.
        default: Default hex string to return if color_name is not found

    Returns:
        Hex string representation (e.g., '#FF0000'), adjusted for light/dark theme

    Example:
        >>> get_color_hex("Red")
        '#FF0000'
        >>> get_color_hex("Black")  # Returns '#000000' in light mode, '#FFFFFF' in dark mode
        >>> get_color_hex("InvalidColor", "#FFFFFF")
        '#FFFFFF'
    """
    argb = _get_color_value(color_name)
    if argb is None:
        return default

    red = (argb >> 16) & 0xFF
    green = (argb >> 8) & 0xFF
    blue = argb & 0xFF
    return f"#{red:02X}{green:02X}{blue:02X}"


def get_color_rgba(
    color_name: str, alpha: float = 1.0, default: str = "rgba(0, 0, 0, 1.0)"
) -> str:
    """
    Get color by X11 name as rgba string.

    Automatically adjusts colors based on detected Jupyter theme (light/dark).
    Grayscale colors are inverted in dark mode.

    Args:
        color_name: X11 color name (case-sensitive). Name should fit for Light mode theme.
        alpha: Alpha value (0.0 to 1.0), defaults to 1.0 (fully opaque)
        default: Default rgba string to return if color_name is not found

    Returns:
        RGBA string representation (e.g., 'rgba(255, 0, 0, 1.0)'), adjusted for light/dark theme

    Example:
        >>> get_color_rgba("Red")
        'rgba(255, 0, 0, 1.0)'
        >>> get_color_rgba("Blue", 0.5)
        'rgba(0, 0, 255, 0.5)'
        >>> get_color_rgba("Black", 0.8)  # Inverts to white in dark mode
        'rgba(0, 0, 0, 0.8)'  # in light mode
        'rgba(255, 255, 255, 0.8)'  # in dark mode
        >>> get_color_rgba("InvalidColor", 0.5, "rgba(255, 255, 255, 0.5)")
        'rgba(255, 255, 255, 0.5)'
    """
    argb = _get_color_value(color_name)
    if argb is None:
        return default

    # Clamp alpha between 0.0 and 1.0
    alpha_clamped = max(0.0, min(1.0, float(alpha)))

    red = (argb >> 16) & 0xFF
    green = (argb >> 8) & 0xFF
    blue = argb & 0xFF
    return f"rgba({red}, {green}, {blue}, {alpha_clamped})"


def set_theme_override(theme):
    """Force a specific theme, or enable auto-detection.
    Auto-detection is enabled by default.

    Args:
        theme: 'light', 'dark', or None (auto-detect)
    Raises:
        ValueError: If theme is not 'light', 'dark', or None
    """
    global _theme_override, _cached_theme
    if theme not in ["light", "dark", None]:
        raise ValueError(f"Invalid theme: {theme}. Must be 'light', 'dark', or None")

    _theme_override = theme
    _cached_theme = (
        None  # Clear cache to trigger re-detection and update Plotly template
    )

    # Immediately detect the new theme and update Plotly template
    _detect_jupyter_theme()


def set_plotly_theme_control(enabled):
    """Enable or disable automatic Plotly template control.
    Automatic control is enabled by default.

    Args:
        enabled: True to allow colors.py to set Plotly template, False to disable
    """
    global _plotly_control_enabled
    _plotly_control_enabled = enabled


def _detect_jupyter_theme():
    """Detect current Jupyter theme via ipyvuetify.

    Returns:
        The detected theme ('light' or 'dark')
    """
    global _cached_theme

    # Always perform theme detection
    if _theme_override:
        theme = _theme_override
    else:
        try:
            # Use dark_effective which is set by JavaScript detection and synced automatically
            is_dark = v.theme.dark_effective
            # None or False -> 'light', True -> 'dark'
            theme = "dark" if is_dark else "light"
        except AttributeError:
            # theme not accessible
            theme = "light"

    # Only update Plotly template if theme changed
    if _cached_theme != theme:
        _set_plotly_template(theme)
        _cached_theme = theme

    return theme


def _set_plotly_template(theme):
    """Set Plotly's default template based on theme (if enabled)."""
    if not _plotly_control_enabled:
        return

    if theme == "dark":
        pio.templates.default = "plotly_dark"
    else:
        pio.templates.default = "plotly"


def _get_color_value(color_name):
    """Get theme-appropriate color value from _X11_COLORS.

    Returns the ARGB int value. All colors are tuples now.
    """
    color_data = _X11_COLORS.get(color_name)
    if color_data is None:
        return None

    # All colors are tuples: (light_value, dark_value)
    # Select based on theme (0=light, 1=dark)
    theme = _detect_jupyter_theme()
    return color_data[1] if theme == "dark" else color_data[0]
