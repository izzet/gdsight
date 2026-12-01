# SPDX-FileCopyrightText: Copyright (c) 2023-2025 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: LicenseRef-NvidiaProprietary
#
# NVIDIA CORPORATION, its affiliates and licensors retain all intellectual
# property and proprietary rights in and to this material, related
# documentation and any modifications thereto. Any use, reproduction,
# disclosure or distribution of this material and related documentation
# without an express license agreement from NVIDIA CORPORATION or
# its affiliates is strictly prohibited.

import html
import json
import math
import re
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any, Literal, Optional, Union

if TYPE_CHECKING:
    from nsys_recipe.lib import colors
else:
    import colors

import ipyvuetify as vui
import ipywidgets as widgets
import pandas as pd
import plotly.graph_objects as go
from IPython.display import HTML, clear_output, display

"""
This module provides helper functions and methods for displaying charts and tables in a standardized way
within Jupyter notebook recipes.

MODULE STRUCTURE:
-----------------
The module is organized into several sections (marked with ### comments):

1. **Constants** - Module-level configuration values (e.g., NA_DISPLAY_VALUE, MAX_CELL_WIDTH)

2. **Formatting helper functions** - Utility functions for formatting different data types
   (bytes, nanoseconds, percentages, timedeltas, etc.)

3. **Shared interactive controls** - Reusable components for building interactive tables and charts:
   - apply_column_combobox_filter() - Single-column exact-match filtering logic
   - apply_column_range_filter() - Single-column range filtering logic
   - create_filters_controls() - Multi-column filter widgets
   - create_sorting_controls() - Sortable column controls
   - create_pagination_controls() - Pagination widgets
   - create_search_control() - Search box with regex support

4. **Generic Display Functions** - Main entry points for recipes (PRIMARY API):
   - display_table() - Static formatted tables
   - display_interactive_table() - Interactive tables with search, sort, filter, and pagination
   - display_interactive_custom_chart() - Custom charts with filter controls

USAGE GUIDELINES:
----------------
- **For most recipe needs**: Use the functions in the "Generic Display Functions" section.
  These provide standardized, full-featured displays with minimal code.

- **For custom interactive visualizations**: Use the "Shared interactive controls" section
  to build custom chart/table interfaces with consistent filtering, sorting, and pagination behavior.

- **For data formatting**: Use the "Formatting helper functions" section to format values
  consistently across different displays.

Example:
    # Simple static table
    display_table(df, caption="My Data")

    # Interactive table with all features
    display_interactive_table(df, search_by_column='Name', default_sortby_column='Size',
                               default_sort_is_descending=True, columns_to_filter_by=['Category', 'Status'])

    # Custom chart with filters
    def my_plot(filtered_df):
        fig = go.Figure()
        # ... custom plotting logic ...
        fig.show()

    display_interactive_custom_chart(df, my_plot, columns_to_filter_by=['Category'])

NOTE: This module is under active development and may change as it continues to replace
      nsys_display_legacy.py with improved functionality and standardization.
"""

### Constants ###
NA_DISPLAY_VALUE = "NA"
MAX_CELL_WIDTH = 80  # Maximum characters to display in table cells before truncating
FIGURE_WIDTH_PADDING_RATIO = (
    0.90  # Ratio of notebook width to use for figures (i.e., use 90% of notebook width)
)


### Formatting helper functions ###
### These functions provide consistent formatting for different data types ###
def rank_unit_formatter(
    x: Union[float, int],
    suffixes: list[str],
    precision: int,
    omit_trailing_decimal_zeros: bool = False,
) -> str:
    if pd.isna(x):
        return NA_DISPLAY_VALUE
    if not isinstance(x, (int, float)):
        raise TypeError("Input must be a number")
    if x == 0:
        return "0"

    # Handle negative values by formatting them with a minus sign
    # Note that negative values are not expected in the data, but we handle them for consistency
    sign = "-" if x < 0 else ""
    x = abs(x)

    x_rank = 0

    if x >= 1:
        x_rank = math.floor(math.log10(x) / 3)
        # Clamp x_rank to the bounds of the suffixes list
        x_rank = min(x_rank, len(suffixes) - 1)
        x /= 1000**x_rank

    mantissa = f"%.{precision}f" % x
    if omit_trailing_decimal_zeros and precision > 0:
        mantissa = mantissa.rstrip("0").rstrip(".")

    x_formatted = f"{sign}{mantissa}{suffixes[x_rank]}"
    return x_formatted


def bytes_formatter(x: Union[float, int]) -> str:
    suffixes = ["", "k", "M", "G", "T", "P", "E", "Z", "Y"]
    return rank_unit_formatter(x, suffixes, 1, omit_trailing_decimal_zeros=True)


def nanoseconds_formatter(x: Union[float, int]) -> str:
    suffixes = ["ns", "us", "ms", "s"]
    return rank_unit_formatter(x, suffixes, 3)


def float_formatter(x: float) -> str:
    if pd.isna(x):
        return NA_DISPLAY_VALUE
    return "%.0f" % x if x == int(x) else "%.3f" % x


def percentage_formatter(x: float) -> str:
    if pd.isna(x):
        return NA_DISPLAY_VALUE
    x_percentage = x * 100
    return ("%.0f" % x_percentage) + "%"


def default_formatter(x: Any) -> Any:
    if not isinstance(x, Iterable) and pd.isna(x):
        return NA_DISPLAY_VALUE
    return x


def timedelta_formatter(td: pd.Timedelta) -> str:
    """Format Timedelta to clean HH:MM:SS.ss format"""
    if hasattr(td, "total_seconds"):
        total_seconds = td.total_seconds()
        hours = int(total_seconds // 3600)
        minutes = int((total_seconds % 3600) // 60)
        seconds = total_seconds % 60
        return f"{hours:02d}:{minutes:02d}:{seconds:05.5f}"
    return str(td)


def get_percentage(
    value: Union[float, pd.Timedelta], total: Union[float, pd.Timedelta]
) -> float:
    if isinstance(value, pd.Timedelta) and isinstance(total, pd.Timedelta):
        return (
            (value.total_seconds() / total.total_seconds() * 100)
            if total.total_seconds() > 0
            else 0
        )
    # Both are floats
    assert isinstance(value, (int, float)) and isinstance(total, (int, float))
    return (value / total * 100) if total > 0 else 0


@cache
def parse_json_cached(json_string: str) -> Union[dict, list, None]:
    """Parse JSON string with caching.

    Use this when you need to extract data from JSON (e.g., accessing fields).

    Args:
        json_string: Raw JSON string to parse

    Returns:
        Parsed Python object (dict/list), or None if parsing fails
    """
    try:
        return json.loads(json_string)
    except (json.JSONDecodeError, TypeError):
        return None


@cache
def format_json_string(json_string: str) -> Optional[str]:
    """Parse and format JSON string with caching (for HTML display).

    Use this when you need a pretty-printed JSON string for display purposes.

    Args:
        json_string: Raw JSON string to parse and format

    Returns:
        Formatted JSON string with 2-space indentation, or None if parsing fails
    """
    parsed_json = parse_json_cached(json_string)
    if parsed_json is not None:
        return json.dumps(parsed_json, indent=2)
    return None


### Shared interactive controls ###
### These functions provide reusable components for building interactive tables and charts ###
@dataclass
class ColumnFilterSpec:
    """Specification for column filter controls.

    Attributes:
        display_name: User-friendly display name for the column filter.
        control_type: Type of filter control to use.
            - 'auto': Automatically detect based on column dtype (numeric -> range, categorical -> equals)
            - 'equals': Force exact-match combobox filter
            - 'range': Force range slider filter
    """

    display_name: str
    control_type: Literal["auto", "equals", "range"] = "auto"


def _normalize_column_specs(
    column_specs: Optional[list[tuple[str, str | ColumnFilterSpec]]],
) -> list[tuple[str, ColumnFilterSpec]]:
    """Normalize column_specs to list of tuples with ColumnFilterSpec.

    Converts backward-compatible tuple[str, str] format to tuple[str, ColumnFilterSpec].

    Args:
        column_specs: List of (column_name, display_name_or_spec) tuples, or None.

    Returns:
        List of (column_name, ColumnFilterSpec) tuples.
    """
    if column_specs is None:
        return []

    normalized = []
    for col, spec in column_specs:
        if isinstance(spec, str):
            # Backward compatibility: convert string to ColumnFilterSpec
            normalized.append(
                (col, ColumnFilterSpec(display_name=spec, control_type="auto"))
            )
        elif isinstance(spec, ColumnFilterSpec):
            normalized.append((col, spec))
        else:
            raise TypeError(
                f"Expected str or ColumnFilterSpec, got {type(spec).__name__} for column '{col}'"
            )

    return normalized


def apply_column_combobox_filter(
    df: pd.DataFrame, column_name: str, selected_values: list[str]
) -> pd.DataFrame:
    """
    Apply filtering to a single column, handling both scalar and list-like data.

    Parameters:
        df (pd.DataFrame): DataFrame to filter
        column_name (str): Name of the column to filter
        selected_values (list[str]): Values to filter by

    Returns:
        pd.DataFrame: Filtered dataframe
    """
    if not selected_values:  # If no values selected, return unchanged dataframe
        return df

    # Check if column contains list-like data by examining a sample
    sample_value = (
        df[column_name].dropna().iloc[0] if len(df[column_name].dropna()) > 0 else None
    )

    if isinstance(sample_value, Iterable) and not isinstance(
        sample_value, (str, bytes)
    ):
        # Handle list columns - check if any selected value is in each row's list
        def contains_any_selected(row_value):
            # Handle NaN/None values more robustly
            if row_value is None:
                return False
            try:
                # Check for pandas NA/NaN values
                if pd.api.types.is_scalar(row_value) and pd.isna(row_value):
                    return False
            except (TypeError, ValueError):
                pass

            try:
                # Convert to list if needed
                if not isinstance(row_value, (list, tuple)):
                    # Handle numpy arrays and other iterables
                    if hasattr(row_value, "__iter__") and not isinstance(
                        row_value, (str, bytes)
                    ):
                        row_value = list(row_value)
                    else:
                        # Single scalar value - convert to list
                        row_value = [row_value]

                # Convert row items to strings for comparison
                row_str_values = [str(item) for item in row_value]
                # Check if any selected value is in this row's list
                return any(
                    selected_val in row_str_values for selected_val in selected_values
                )
            except (TypeError, ValueError, AttributeError):
                return False

        return df[df[column_name].apply(contains_any_selected)]
    else:
        # Handle scalar columns
        column_str_values = (
            df[column_name]
            .fillna(-1)
            .astype(str)
            .replace(["-1", "-1.0"], NA_DISPLAY_VALUE)
        )
        return df[column_str_values.isin(selected_values)]


def apply_column_range_filter(
    df: pd.DataFrame,
    column_name: str,
    min_value: Union[int, float],
    max_value: Union[int, float],
    data_min: Union[int, float],
    data_max: Union[int, float],
) -> pd.DataFrame:
    """
    Apply range filtering to a numeric column.

    Parameters:
        df (pd.DataFrame): DataFrame to filter
        column_name (str): Name of the column to filter
        min_value (int | float): Minimum value for the range filter
        max_value (int | float): Maximum value for the range filter
        data_min (int | float): Minimum value in the data (used to detect "no filter" state)
        data_max (int | float): Maximum value in the data (used to detect "no filter" state)

    Returns:
        pd.DataFrame: Filtered dataframe
    """
    # If slider is at full range, treat as "no filter" (show all)
    if min_value == data_min and max_value == data_max:
        return df

    # Filter rows where column >= min_value AND column <= max_value. Exclude NaN values
    mask = (
        df[column_name].notna()
        & (df[column_name] >= min_value)
        & (df[column_name] <= max_value)
    )
    return df[mask]


def create_filters_controls(
    df: pd.DataFrame,
    update_callback: Optional[Callable[[pd.DataFrame], None]] = None,
    columns_to_filter_by: Optional[list[str]] = None,
    column_specs: Optional[list[tuple[str, str | ColumnFilterSpec]]] = None,
) -> Union[
    tuple[dict[str, widgets.Widget], Callable[[pd.DataFrame], pd.DataFrame]],
    widgets.Widget,
]:
    """
    Creates interactive filter widgets for a dataframe with list-aware filtering.

    Parameters:
        df (pd.DataFrame): The dataframe to filter.
        update_callback (Callable[[pd.DataFrame], None] or None, optional):
            Function called with filtered DataFrame when any filter changes.
            - If provided, observers are automatically set up and only the filter widget is returned.
            - If None, no observers are set up and returns (controls_dict, apply_filters) for manual control.
        columns_to_filter_by (list[str] | None, optional):
            List of column names to create filters for.
            - If None (default), filters will be created for all filterable columns.
            - If an empty list [], no filters will be created.
            - If a list of column names, only those columns (if present in the dataframe) will have filters.
        column_specs (list[tuple[str, str | ColumnFilterSpec]] or None, optional):
            List of (column_name, display_name_or_spec) tuples that define which columns can be filtered.
            - If None (default), auto-generates specs for all DataFrame columns,
            using column names as display names and with control_type='auto'.
            - If provided, only these columns will be considered for filtering, and will use the provided settings.

    Returns:
        If update_callback is provided:
            widgets.Widget: Widget containing all filter controls, with observers already set up.
        If update_callback is None:
            tuple containing:
                - dict[str, widgets.Widget]: Dictionary of filter widgets, keyed by column name, plus:
                    'filter_controls' key containing the HBox widget with all filters.
                - Callable[[pd.DataFrame], pd.DataFrame]: Function that takes a dataframe and returns
                    the filtered version based on current filter values.

    Example:
        # Automatic mode with callback
        def my_update_function(filtered_df):
            print(f"Filtered data has {len(filtered_df)} rows")
        filter_widget = create_filters_controls(df, my_update_function)

        # Manual mode without callback
        controls, apply_filters = create_filters_controls(df, columns_to_filter_by=['Process ID'])
        display(controls['filter_controls'])
        filtered_df = apply_filters(df)
    """

    # Normalize column_specs to use ColumnFilterSpec
    if column_specs is None:
        # Auto-generate specs for all DataFrame columns
        normalized_specs = [
            (col, ColumnFilterSpec(display_name=col, control_type="auto"))
            for col in df.columns
        ]
    else:
        normalized_specs = _normalize_column_specs(column_specs)

    # Filter to available columns based on columns_to_filter_by
    if columns_to_filter_by is None:
        available_specs = [
            (col, spec) for col, spec in normalized_specs if col in df.columns
        ]
    else:
        # Filter to only include requested columns that exist in the dataframe
        available_specs = [
            (col, spec)
            for col, spec in normalized_specs
            if col in df.columns and col in columns_to_filter_by
        ]

    # Create widgets for each available column
    widgets_dict = {}
    slider_widgets_dict = {}  # Store slider widgets for range filters separately
    column_metadata = {}  # Store metadata for range filters (min/max bounds)

    for col, spec in available_specs:
        # Determine control type
        use_range = False
        if spec.control_type == "range":
            use_range = True
        elif spec.control_type == "equals":
            use_range = False
        elif spec.control_type == "auto":
            # Auto-detect: numeric columns use range, others use equals
            # Exception: ID fields (containing 'Id' in display name) should use equals
            if "Id" in spec.display_name or "ID" in spec.display_name:
                use_range = False
            else:
                use_range = pd.api.types.is_numeric_dtype(df[col])

        if use_range:
            # Create range slider for numeric columns
            col_data = df[col].dropna()
            # Skip columns with no valid data or no variation (single distinct value)
            if col_data.nunique() <= 1:
                continue

            # Determine if integer or float
            is_integer = pd.api.types.is_integer_dtype(df[col])

            if is_integer:
                # For integer columns, use a SelectionRangeSlider so that the slider
                # has one step per distinct value in the data. This improves usability
                # when the distribution is skewed or non-uniform.
                unique_int_values = sorted({int(v) for v in col_data})
                data_min = unique_int_values[0]
                data_max = unique_int_values[-1]
            else:
                # For float columns, use a FloatRangeSlider
                data_min = col_data.min()
                data_max = col_data.max()

            # Create column name label that visually matches the Ipyvuetify combobox label.
            # ipywidgets.Label doesn't support font styling via Layout, so use an HTML widget
            # with inline CSS for font size and color. Use a slight negative translateY so the
            # text sits a bit higher without affecting surrounding layout.
            column_label = widgets.HTML(
                value=(
                    f"<label style='display:block; margin:0 0 4px 30px; "
                    f"font-size:12.5px; color:#6b6b6b; transform:translateY(-5px);'>"
                    f"{spec.display_name}:</label>"
                ),
                layout=widgets.Layout(width="auto", margin="0px", padding="0px"),
            )

            if is_integer:
                slider = widgets.SelectionRangeSlider(
                    options=unique_int_values,
                    value=(data_min, data_max),
                    description="",  # No description, using separate label
                    continuous_update=True,
                    style={"description_width": "0px"},
                    layout=widgets.Layout(width="250px", margin="5px 0px 0px 30px"),
                )
            else:
                slider = widgets.FloatRangeSlider(
                    value=(data_min, data_max),
                    min=data_min,
                    max=data_max,
                    description="",  # No description, using separate label
                    readout_format=".3f",
                    continuous_update=True,
                    style={"description_width": "0px"},
                    layout=widgets.Layout(width="250px", margin="5px 0px 0px 30px"),
                )

            # Create two-rows layout:
            # - column name label
            # - slider (with built-in readout)
            # Use fixed width + overflow:hidden to prevent the slider readout text
            # from causing horizontal scrollbars when displaying large values.
            range_widget = widgets.VBox(
                [column_label, slider],
                layout=widgets.Layout(
                    margin="10px 0px 10px 0px",
                    align_items="flex-start",
                    width="280px",
                    min_width="280px",
                    max_width="280px",
                    overflow="hidden",
                ),
            )

            widgets_dict[col] = range_widget
            slider_widgets_dict[col] = slider  # Store reference to actual slider widget
            column_metadata[col] = {
                "min": data_min,
                "max": data_max,
                "is_integer": is_integer,
            }
        else:
            # Create combobox for categorical columns
            # Extract all unique values, handling both scalar and list columns
            unique_values = set()
            for value in df[col].dropna():
                if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
                    # Extract individual items from lists
                    try:
                        for item in value:
                            unique_values.add(str(item))
                    except (TypeError, ValueError):
                        unique_values.add(str(value))
                else:
                    # Handle scalar values
                    str_val = (
                        str(value)
                        .replace("-1", NA_DISPLAY_VALUE)
                        .replace("-1.0", NA_DISPLAY_VALUE)
                    )
                    unique_values.add(str_val)

            # Sort the unique values
            unique_items = sorted(list(unique_values))

            # Use autocomplete combobox for categorical columns
            widgets_dict[col] = vui.Combobox(
                v_model=[],  # Start with empty selection (show all)
                label=f"{spec.display_name}:",
                placeholder="Type to filter...",
                items=unique_items,
                multiple=True,
                chips=True,
                deletable_chips=True,
                clearable=True,
                hide_selected=False,  # Keep showing items in dropdown even if selected
                style_="max-width: 250px; margin: 10px 0px 10px 30px; font-size: 12px;",
            )

    def apply_filters(input_df: pd.DataFrame) -> pd.DataFrame:
        """Apply all active filters to the dataframe."""
        filtered_df = input_df

        for col, widget in widgets_dict.items():
            # Check if this column has a range slider
            if col in slider_widgets_dict:
                # Range slider filter (ipywidgets uses value as (min, max) tuple)
                slider = slider_widgets_dict[col]
                min_val, max_val = slider.value
                metadata = column_metadata[col]
                filtered_df = apply_column_range_filter(
                    filtered_df,
                    col,
                    min_val,
                    max_val,
                    metadata["min"],
                    metadata["max"],
                )
            else:
                # Combobox filter
                selected_values = widget.v_model
                if not selected_values:  # Empty list means show all
                    continue
                filtered_df = apply_column_combobox_filter(
                    filtered_df, col, selected_values
                )

        return filtered_df

    # Create filter widgets layout
    filter_controls = widgets.HBox(list(widgets_dict.values()))

    # Add the combined widget to the dictionary
    controls_dict: dict[str, widgets.Widget | Callable[..., None]] = {
        **widgets_dict,
        "filter_controls": filter_controls,
    }

    def _connect_observers(callback: Callable[..., None]) -> None:
        """
        Attach observers for all filter widgets to a single callback.

        This helper hides widget-specific implementation details:
        - Range sliders (IntRangeSlider/FloatRangeSlider) emit on `value`
        - Equals filters (vui.Combobox) emit on `v_model`

        The provided callback can accept either zero arguments or a single
        `change` dict; both signatures are supported.
        """

        def _handler(change: dict[str, Any]) -> None:
            # Support callbacks with either (change) or () signature
            try:
                callback(change)
            except TypeError:
                callback()

        # Range sliders
        for slider in slider_widgets_dict.values():
            # Ensure immediate updates while dragging
            if hasattr(slider, "continuous_update"):
                slider.continuous_update = True  # type: ignore[assignment]
            slider.observe(_handler, names="value")

        # Equals / categorical filters (Combobox)
        for key, widget in controls_dict.items():
            if key == "filter_controls" or key in slider_widgets_dict:
                continue
            # Only ipyvuetify Combobox widgets expose v_model
            if hasattr(widget, "observe"):
                widget.observe(_handler, names="v_model")  # type: ignore[arg-type]

    # Expose helper for manual mode callers so they don't have to know about
    # `value` vs `v_model` or slider vs combobox implementation details.
    # Usage (manual mode):
    #   controls, apply_filters = create_filters_controls(...)
    #   controls['_connect_observers'](my_update_callback)
    controls_dict["_connect_observers"] = _connect_observers  # type: ignore[assignment]

    # If callback provided, set up observers and return just the widget (automatic mode)
    if update_callback is not None:

        def on_filter_change(change: Optional[dict[str, Any]] = None) -> None:
            """Called whenever any filter widget changes - applies all filters and calls the update callback."""
            filtered_df = apply_filters(df)
            update_callback(filtered_df)

        _connect_observers(on_filter_change)
        return filter_controls

    # Otherwise return controls and apply function for manual control
    return controls_dict, apply_filters


def create_sorting_controls(
    df: pd.DataFrame,
    default_sortby_column: Optional[str] = None,
    default_sort_is_descending: bool = False,
) -> tuple[dict[str, widgets.Widget], Callable[[pd.DataFrame], pd.DataFrame]]:
    """
    Creates reusable sorting controls for tables.

    Args:
        df (pd.DataFrame): The DataFrame to create controls for (used for column names).
        default_sortby_column (str | None, optional): The column to sort by initially.
            If None, defaults to the first column. Defaults to None.
        default_sort_is_descending (bool, optional): Whether to sort in descending order initially. Defaults to False.

    Returns:
        tuple containing:
            - dict[str, widgets.Widget]: Dictionary of control widgets with keys:
                'sort_column', 'sort_descending', 'sort_controls'
            - Callable[[pd.DataFrame], pd.DataFrame]: Function that takes a dataframe and returns
                the sorted version based on current control values.

    Example:
        controls, apply_sorting = create_sorting_controls(df, default_sortby_column='Size', default_sort_is_descending=True)
        display(controls['sort_controls'])

        # Later, to get sorted data:
        sorted_df = apply_sorting(filtered_df)
    """
    # Default to first column if no default specified
    if default_sortby_column is None and len(df.columns) > 0:
        default_sortby_column = df.columns[0]

    columns_dropdown = widgets.Dropdown(
        options=df.columns.tolist(),
        value=default_sortby_column,
        description="Sort by:",
    )

    descending_toggle = vui.Switch(
        v_model=default_sort_is_descending,
        label="Descending",
        class_="ml-2",
        style_="font-size: 10px; margin-top: 15px;",
        dense=True,
    )

    sort_controls = widgets.HBox(
        [columns_dropdown, descending_toggle],
        layout=widgets.Layout(align_items="center"),
    )

    def apply_sorting(input_df: pd.DataFrame) -> pd.DataFrame:
        """Apply current sorting to the input dataframe."""
        if columns_dropdown.value is not None:
            return input_df.sort_values(
                by=columns_dropdown.value, ascending=not descending_toggle.v_model
            )
        return input_df

    controls_dict = {
        "sort_column": columns_dropdown,
        "sort_descending": descending_toggle,
        "sort_controls": sort_controls,
    }

    return controls_dict, apply_sorting


def create_pagination_controls(
    df: pd.DataFrame,
    default_page_size: int = 20,
) -> tuple[dict[str, widgets.Widget], Callable[[pd.DataFrame], pd.DataFrame]]:
    """
    Creates reusable pagination controls for tables.

    Args:
        df (pd.DataFrame): The DataFrame to create controls for (used for initial page count).
        default_page_size (int, optional): Default number of rows per page. Defaults to 20.

    Returns:
        tuple containing:
            - dict[str, widgets.Widget]: Dictionary of control widgets with keys:
                'page_size', 'page_slider', 'paging_controls'
            - Callable[[pd.DataFrame], pd.DataFrame]: Function that takes a dataframe and returns
                the paginated version based on current control values.

    Example:
        controls, apply_pagination = create_pagination_controls(df, default_page_size=20)
        display(controls['paging_controls'])

        # Later, to get paginated data:
        paginated_df = apply_pagination(filtered_df)
    """
    page_size_dropdown = widgets.Dropdown(
        options=[10, 20, 50, 100], value=default_page_size, description="Page Size:"
    )

    def calculate_total_pages(filtered_df: pd.DataFrame, page_size: int) -> int:
        return max(1, math.ceil(filtered_df.shape[0] / page_size))

    initial_total_pages = calculate_total_pages(df, page_size_dropdown.value)

    page_slider = widgets.IntSlider(
        value=1,
        min=1,
        max=initial_total_pages,
        step=1,
        description="Page:",
    )

    paging_controls = widgets.HBox(
        [page_size_dropdown, page_slider], layout=widgets.Layout(align_items="center")
    )

    # Flag to prevent recursive observer calls when programmatically updating slider
    _updating_slider_flag = {"value": False}

    def apply_pagination(input_df: pd.DataFrame) -> pd.DataFrame:
        """Apply current pagination to the input dataframe.

        Note: This function should be called after update_pagination_slider() to ensure
        the slider state matches the dataframe size.
        """
        page_size = page_size_dropdown.value
        page = page_slider.value
        return input_df.iloc[page_size * (page - 1) : page_size * page]

    def update_pagination_slider(input_df: pd.DataFrame) -> None:
        """Update pagination slider max and value to match the dataframe size.

        This should be called before apply_pagination() to ensure the slider state
        is correct. Updates are done with a flag to prevent recursive observer calls.
        """
        page_size = page_size_dropdown.value
        total_pages = calculate_total_pages(input_df, page_size)

        # Update max if needed
        if page_slider.max != total_pages or page_slider.value > total_pages:
            _updating_slider_flag["value"] = True
            try:
                page_slider.max = total_pages
                # Reset to page 1 if current page exceeds max
                if page_slider.value > total_pages:
                    page_slider.value = 1
            finally:
                _updating_slider_flag["value"] = False

    controls_dict = {
        "page_size": page_size_dropdown,
        "page_slider": page_slider,
        "paging_controls": paging_controls,
        "update_pagination_slider": update_pagination_slider,
        "_updating_slider_flag": _updating_slider_flag,
    }

    return controls_dict, apply_pagination


def create_search_control(
    search_column_name: str,
    search_box: Optional[widgets.Text] = None,
) -> tuple[widgets.Text, Callable[[pd.DataFrame], pd.DataFrame]]:
    """
    Creates a reusable search control for tables.

    Args:
        search_column_name (str): The column name to search within.
        search_box (widgets.Text or None, optional): Existing search box widget to use.
            If None, creates a new one. Defaults to None.

    Returns:
        tuple containing:
            - widgets.Text: The search text box widget.
            - Callable[[pd.DataFrame], pd.DataFrame]: Function that takes a dataframe and returns
                the filtered version based on current search value.

    Example:
        search_box, apply_search = create_search_control('Resource Name')
        display(search_box)

        # Later, to get filtered data:
        filtered_df = apply_search(df)

    Note:
        Invalid regex patterns will print a warning message to the output and return the unfiltered data.
    """
    if search_box is None:
        alignment_spaces = "\u2009" * 6  # 6 thin non-breaking spaces
        search_box = widgets.Text(
            value="",
            description=alignment_spaces + f"Search {search_column_name}:",
            placeholder="RegEx",
            style={"description_width": "fit-content"},
        )

    def apply_search(input_df: pd.DataFrame) -> pd.DataFrame:
        """Apply current search filter to the input dataframe."""
        if not search_box.value:
            return input_df

        # Check if search column exists in the dataframe
        if search_column_name not in input_df.columns:
            return input_df

        # Handle search for both string and numeric columns by converting to string
        search_column = input_df[search_column_name].copy()
        if pd.api.types.is_numeric_dtype(search_column):
            # Convert numeric values to int if they're whole numbers
            search_column = search_column.fillna(-1).astype(float)
            # Convert whole numbers to int for cleaner display
            search_column = search_column.apply(lambda x: int(x) if x == int(x) else x)
            search_column = search_column.astype(str).replace("-1", "")
        else:
            search_column = search_column.astype(str)

        # Validate regex pattern before applying
        try:
            return input_df[
                search_column.str.contains(
                    search_box.value, case=False, na=False, regex=True
                )
            ]
        except re.error as e:
            # Print error message and return unfiltered data
            print(f"⚠️ Invalid regex pattern: {e}")
            return input_df

    return search_box, apply_search


### Generic Display Functions ###
### Recipes should call these methods to display charts in a standardized way ###

# Acronyms that stay fully upper-cased when a DataFrame column name is
# converted to Title Case via the ``titled_columns`` option on display_* helpers.
# Curated from actual column/identifier usage in the recipe tree — add an entry
# when a new recipe introduces a column whose acronym would otherwise come out
# mixed-case (e.g. ``"Uuid"`` instead of ``"UUID"``).
_TITLE_CASE_ACRONYMS: frozenset[str] = frozenset(
    {
        # Profiling / platform
        "API",
        "CPU",
        "CUDA",
        "GPU",
        "ID",
        "NVTX",
        "OSRT",
        "PID",
        "TID",
        "URL",
        "UUID",
        "VRAM",
        # Communication libraries / fabrics
        "MPI",
        "NCCL",
        "P2P",
        "RDMA",
        # File / data formats
        "JSON",
        # Numeric formats
        "FP16",
        "FP32",
        "FP64",
    }
)

# Split on underscores/dashes/spaces or at camelCase / "FOOBar" boundaries.
_COLUMN_WORD_BOUNDARY_RE = re.compile(
    r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[_\- ]+"
)


def _column_to_title(name: str) -> str:
    """Convert a DataFrame column name to Title Case.

    Splits on camelCase boundaries, underscores, dashes and spaces.
    Words matching :data:`_TITLE_CASE_ACRONYMS` are rendered fully upper-case;
    other words are capitalized without touching any already-upper-case
    characters inside them.
    """
    if not isinstance(name, str) or not name:
        return name
    words = [w for w in _COLUMN_WORD_BOUNDARY_RE.split(name) if w]
    if not words:
        return name
    return " ".join(
        w.upper() if w.upper() in _TITLE_CASE_ACRONYMS else w[:1].upper() + w[1:]
        for w in words
    )


# Shared JavaScript for finding notebook container width (supports JupyterLab, classic Jupyter, VS Code)
_NOTEBOOK_WIDTH_JS = """
    var notebook = document.querySelector('.jp-Notebook') ||
                   document.querySelector('.jp-NotebookPanel-notebook') ||
                   document.querySelector('#notebook-container') ||
                   document.querySelector('#notebook') ||
                   document.querySelector('.notebook') ||
                   document.querySelector('.notebookOverlay') ||
                   document.querySelector('.notebook-editor') ||
                   document.querySelector('main') ||
                   document.body;
    var notebookWidth = notebook ? notebook.clientWidth : window.innerWidth;
"""


def _generate_plotly_resize_js(
    container_selector: str,
    width_padding_ratio: float,
) -> str:
    """
    Generate JavaScript to resize a Plotly figure to fit the notebook width.

    Uses a robust approach with:
    - Initial resize event dispatch to trigger Plotly's autosize
    - Fallback to explicit width setting if autosize doesn't work
    - Retry logic to handle async widget rendering and "Run All Cells"
    - IntersectionObserver to handle elements scrolling into view
    - Window focus listener to handle tab switching

    Args:
        container_selector: CSS selector for the container element (e.g., '#my-id' or '.my-class').
        width_padding_ratio: Ratio of notebook width to use for the figure.

    Returns:
        JavaScript code string wrapped in <script> tags.
    """
    # Determine how to find the container based on selector type
    if container_selector.startswith("#"):
        find_container = f"document.getElementById('{container_selector[1:]}')"
    else:
        find_container = f"document.querySelector('{container_selector}')"

    return f"""
    <script>
    (function() {{
        var MIN_REASONABLE_WIDTH = 400;
        var widthRatio = {width_padding_ratio};
        var maxAttempts = 5;

        function attemptResize() {{
            // Trigger Plotly autosize first
            window.dispatchEvent(new Event('resize'));

            // Then, if still too small, set explicit width
            setTimeout(function() {{
                var container = {find_container};
                if (!container) return;

                var plotDiv = container.querySelector('.plotly-graph-div');
                if (!plotDiv) return;

                var currentWidth = plotDiv.layout ? plotDiv.layout.width : 0;
                if (currentWidth >= MIN_REASONABLE_WIDTH) return;
                if (typeof Plotly === 'undefined') return;

                {_NOTEBOOK_WIDTH_JS}
                var figureWidth = notebookWidth * widthRatio;
                if (figureWidth >= MIN_REASONABLE_WIDTH) {{
                    Plotly.relayout(plotDiv, {{ width: figureWidth }});
                }}
            }}, 100);
        }}

        function resizeWithRetry() {{
            attemptResize();
            var attempts = 0;
            var interval = setInterval(function() {{
                attempts++;
                attemptResize();
                if (attempts >= maxAttempts) {{
                    clearInterval(interval);
                }}
            }}, 200);
        }}

        // Initial resize after short delay
        setTimeout(resizeWithRetry, 50);

        // Also resize when window gains focus (handles tab switching)
        window.addEventListener('focus', function() {{
            setTimeout(attemptResize, 100);
        }});

        // Also use IntersectionObserver to detect when element becomes visible
        if (typeof IntersectionObserver !== 'undefined') {{
            var container = {find_container};
            if (container) {{
                var observer = new IntersectionObserver(function(entries) {{
                    entries.forEach(function(entry) {{
                        if (entry.isIntersecting) {{
                            setTimeout(attemptResize, 50);
                        }}
                    }});
                }}, {{ threshold: 0.1 }});
                observer.observe(container);
            }}
        }}
    }})();
    </script>
    """


def fig_show_using_notebook_width(
    fig: go.Figure, width_padding_ratio: float = FIGURE_WIDTH_PADDING_RATIO
) -> None:
    """
    Display a Plotly figure with automatic width adjustment to fit the notebook.

    The figure width is calculated by measuring the notebook container width via JavaScript
    and multiplying by the width padding ratio. This ensures figures fit properly within the output cell.
    The notebook width is recalculated each time this function is called, so resizing the notebook
    and re-running a cell will update the notebook width and thus the figure width.

    Args:
        fig (go.Figure): The Plotly figure to display.
        width_padding_ratio (float, optional): Ratio of notebook width to use for the figure (0 < width_padding_ratio ≤ 1.0).
            The figure width will be set to this proportion of the notebook container width.
            Defaults to FIGURE_WIDTH_PADDING_RATIO.

    Example:
        fig = go.Figure(data=[go.Bar(x=[1, 2, 3], y=[4, 5, 6])])
        fig.update_layout(title="My Chart")
        fig_show_using_notebook_width(fig)

        # With custom padding
        fig_show_using_notebook_width(fig, width_padding_ratio=0.80)
    """

    fig_id = f"fig-{uuid.uuid4().hex[:8]}"

    fig_html = fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={
            "responsive": True,
            "displayModeBar": True,
        },
    )

    resize_js = _generate_plotly_resize_js(f"#{fig_id}", width_padding_ratio)

    wrapper_html = f"""
    <div id="{fig_id}">
        {fig_html}
    </div>
    """

    display(HTML(wrapper_html))
    display(HTML(resize_js))


def fig_widget_show_using_notebook_width(
    fig_widget: go.FigureWidget, width_padding_ratio: float = FIGURE_WIDTH_PADDING_RATIO
) -> None:
    """
    Display a Plotly FigureWidget with automatic width adjustment to fit the notebook.

    Similar to fig_show_using_notebook_width, but works with go.FigureWidget to preserve
    interactivity (click handlers, hover events, etc.). The figure is displayed in a
    full-width container and uses a combination of resize events and explicit width
    setting with retry logic to ensure proper rendering even during "Run All Cells".

    Args:
        fig_widget (go.FigureWidget): The Plotly FigureWidget to display.
        width_padding_ratio (float, optional): Ratio of notebook width to use for the figure (0 < width_padding_ratio ≤ 1.0).
            The figure width will be set to this proportion of the notebook container width.
            Defaults to FIGURE_WIDTH_PADDING_RATIO.

    Example:
        fig = go.Figure(data=[go.Bar(x=[1, 2, 3], y=[4, 5, 6])])
        fig.update_layout(title="My Chart")
        fig_widget = go.FigureWidget(fig)
        fig_widget_show_using_notebook_width(fig_widget)

        # With custom padding
        fig_widget_show_using_notebook_width(fig_widget, width_padding_ratio=0.80)
    """

    widget_id = f"figwidget-{uuid.uuid4().hex[:8]}"

    # Display the FigureWidget inside a container div with full width
    container = widgets.VBox([fig_widget], layout=widgets.Layout(width="100%"))
    container.add_class(widget_id)
    display(container)

    # Use shared resize JavaScript (class selector for widget container)
    resize_js = _generate_plotly_resize_js(f".{widget_id}", width_padding_ratio)
    display(HTML(resize_js))


def display_table(
    df: pd.DataFrame,
    caption: str = "",
    show_totals_row: bool = False,
    show_row_numbers: bool = True,
    show_controls: bool = True,
    default_sortby_column: Optional[str] = None,
    default_sort_is_descending: bool = False,
    default_page_size: int = 20,
    titled_columns: bool = True,
) -> None:
    """
    Displays a formatted table for the given DataFrame with automatic column formatting, sorting, and pagination controls, using ipywidgets.

    Long text columns (e.g., JSON data) are automatically truncated to MAX_CELL_WIDTH characters.
    Hover over truncated cells (marked with dotted underline) to see full content in a copyable tooltip.

    Args:
        df (pd.DataFrame): The DataFrame containing the data to display in the table.
        caption (str, optional): Caption text to display above the table. Defaults to "".
        show_totals_row (bool, optional): Whether to style the last row as a totals row with special formatting.
            When True, adds a border above the last row and bolds the first cell. Defaults to False.
        show_row_numbers (bool, optional): Whether to display row index numbers in the leftmost column.
            Defaults to True.
        show_controls (bool, optional): Whether to display sort and pagination controls. Defaults to True.
        default_sortby_column (str | None, optional): The column to sort by initially when the table loads.
            If None, defaults to the first column. Defaults to None.
        default_sort_is_descending (bool, optional): Whether to sort in descending order initially. Defaults to False.
        default_page_size (int, optional): Default number of rows per page when pagination is enabled. Defaults to 20.
        titled_columns (bool, optional): Whether to render column headings in Title Case.
            camelCase, snake_case and dash-separated names are split into words; acronyms
            listed in :data:`_TITLE_CASE_ACRONYMS` (NCCL, CUDA, GPU, UUID, ...) stay fully
            upper-cased. The DataFrame itself is not mutated; filter/sort arguments and
            caller-supplied formatters continue to address the original column names.
            Defaults to True.

    Example:
        # Basic table display with controls (default)
        display_table(df, caption="Performance Summary")

        # Table with custom sorting and page size
        display_table(df, caption="Performance Summary", default_sortby_column='Size', default_sort_is_descending=True, default_page_size=50)

        # Table without controls
        display_table(df, caption="Performance Summary", show_controls=False)
    """

    float_cols = df.select_dtypes(include="float").columns
    if titled_columns:
        float_cols = pd.Index([_column_to_title(c) for c in float_cols])

    def truncate_with_hover(value: Any) -> str:
        """
        Truncate long strings and add hover tooltip with full content.
        Returns HTML with custom CSS tooltip that supports text selection/copying.
        """
        # Skip pd.isna check for collection types (list, tuple, dict)
        if not isinstance(value, (list, tuple, dict)) and pd.isna(value):
            return NA_DISPLAY_VALUE

        str_value = str(value)
        if len(str_value) <= MAX_CELL_WIDTH:
            return html.escape(str_value)

        # Truncate and add ellipsis
        truncated = str_value[:MAX_CELL_WIDTH] + "..."
        # Escape HTML special characters
        escaped_truncated = html.escape(truncated)
        escaped_full = html.escape(str_value)
        # Return HTML with custom tooltip structure
        return f'<span class="truncated-cell">{escaped_truncated}<span class="tooltip-content">{escaped_full}</span></span>'

    def get_column_formatter(col: str) -> Callable[[Any], str]:
        if "bytes" in col.lower():
            return bytes_formatter
        elif "Percentage" in col:
            return percentage_formatter
        elif "Time" in col:
            return nanoseconds_formatter
        elif col in float_cols:
            return float_formatter
        else:
            # For string/object columns: truncate strings and custom objects,
            # but pass-through numerics, collections, arrays, and NaN as-is
            return lambda x: (
                truncate_with_hover(x)
                if isinstance(x, str)
                or (
                    not isinstance(x, (int, float, bool, list, tuple, dict))
                    and not hasattr(x, "__len__")  # Exclude arrays (numpy, pandas)
                    and not pd.isna(x)
                )
                else default_formatter(x)
            )

    # Base table styles
    # Note: Using list[Any] because pandas type stubs for set_table_styles are overly restrictive
    # The actual runtime accepts this format: list[dict[str, str | list[tuple[str, str]]]]
    table_styles: list[Any] = [
        {"selector": "th", "props": [("text-align", "left")]},
        {"selector": "td", "props": [("text-align", "left")]},
        {
            "selector": "caption",
            "props": [
                ("font-size", "1.4em"),
                ("font-weight", "bold"),
                ("padding", "10px"),
                ("border-bottom", f"2px solid {colors.get_color_hex('Gainsboro')}"),
            ],
        },
        # Style for truncated cells with hover tooltips
        {
            "selector": ".truncated-cell",
            "props": [
                ("position", "relative"),
                ("cursor", "help"),
                ("border-bottom", f"1px dotted {colors.get_color_hex('Gray')}"),
                ("display", "inline-block"),
            ],
        },
        # Hide tooltip content by default
        {
            "selector": ".truncated-cell .tooltip-content",
            "props": [
                ("visibility", "hidden"),
                ("position", "absolute"),
                ("z-index", "1000"),
                ("background-color", colors.get_color_hex("DarkSlateGray")),
                ("color", colors.get_color_hex("White")),
                ("padding", "8px 12px"),
                ("border-radius", "4px"),
                ("font-size", "12px"),
                ("white-space", "pre-wrap"),
                ("word-wrap", "break-word"),
                ("max-width", "500px"),
                ("max-height", "400px"),
                ("overflow", "auto"),
                ("left", "0"),
                ("top", "100%"),
                ("margin-top", "5px"),
                ("box-shadow", f"0 2px 8px {colors.get_color_rgba('Black', 0.3)}"),
                ("user-select", "text"),
                ("-webkit-user-select", "text"),
                ("-moz-user-select", "text"),
                ("-ms-user-select", "text"),
            ],
        },
        # Show tooltip on hover
        {
            "selector": ".truncated-cell:hover .tooltip-content",
            "props": [
                ("visibility", "visible"),
            ],
        },
    ]

    # Add totals row styling if requested
    if show_totals_row:
        last_row_idx = len(df) - 1
        table_styles.extend(
            [
                {
                    "selector": f"tbody tr:nth-child({last_row_idx + 1})",
                    "props": [
                        (
                            "border-top",
                            f"2px solid {colors.get_color_hex('DarkSlateGray')}",
                        )
                    ],
                },
                {
                    "selector": f"tbody tr:nth-child({last_row_idx + 1}) td:first-child",
                    "props": [("font-weight", "bold")],
                },
            ]
        )

    # Hide row numbers if requested
    if not show_row_numbers:
        table_styles.extend(
            [
                {"selector": "th:first-child", "props": [("display", "none")]},
                {"selector": "td:first-child", "props": [("display", "none")]},
            ]
        )

    if show_controls:
        # Create sorting controls
        sorting_controls, apply_sorting = create_sorting_controls(
            df, default_sortby_column, default_sort_is_descending
        )

        # Create pagination controls
        pagination_controls, apply_pagination = create_pagination_controls(
            df, default_page_size=default_page_size
        )

        output = widgets.Output()

        def update_table_display(change: Optional[dict[str, Any]] = None) -> None:
            """Update the table display with sorted and paginated data."""
            # Skip processing if we're programmatically updating the slider to prevent recursion
            if pagination_controls["_updating_slider_flag"]["value"]:
                return

            # Reset to page 1 when page size changes
            if (
                change is not None
                and change["owner"] == pagination_controls["page_size"]
            ):
                pagination_controls["_updating_slider_flag"]["value"] = True
                try:
                    pagination_controls["page_slider"].value = 1
                finally:
                    pagination_controls["_updating_slider_flag"]["value"] = False

            with output:
                # Apply sorting first
                result_df = apply_sorting(df)

                # Update pagination slider state before applying pagination
                pagination_controls["update_pagination_slider"](result_df)

                # Now apply pagination
                result_df = apply_pagination(result_df)

                display_df = (
                    result_df.rename(
                        columns={c: _column_to_title(c) for c in result_df.columns}
                    )
                    if titled_columns
                    else result_df
                )
                styled_df = (
                    display_df.style.set_table_styles(table_styles)
                    .format(
                        {col: get_column_formatter(col) for col in display_df.columns}
                    )
                    .set_caption(caption)
                )

                table_html = styled_df.to_html(index=show_row_numbers, escape=False)
                scrollable_html = f"""<div style="overflow-x:auto;
                                            scrollbar-width: thin;
                                            scrollbar-color: #888 #f1f1f1;
                                            -webkit-scrollbar-width: thin;
                                            -webkit-scrollbar-track-background: #f1f1f1;
                                            -webkit-scrollbar-thumb-background: #888;
                                            -webkit-scrollbar-thumb-hover-background: #555;">
                                        {table_html}
                                    </div>"""

                clear_output(wait=True)
                display(HTML(scrollable_html))

        # Set up observers for sorting and pagination controls
        sorting_controls["sort_column"].observe(update_table_display, names="value")
        sorting_controls["sort_descending"].observe(
            update_table_display, names="v_model"
        )
        for widget in (
            pagination_controls["page_size"],
            pagination_controls["page_slider"],
        ):
            widget.observe(update_table_display, names="value")

        # Create UI with controls in a single row and output
        controls_row = widgets.HBox(
            [
                sorting_controls["sort_controls"],
                pagination_controls["paging_controls"],
            ],
            layout=widgets.Layout(align_items="center"),
        )

        ui = widgets.VBox(
            [
                controls_row,
                output,
            ]
        )

        display(ui)

        # Initialize display
        update_table_display()
    else:
        display_df = (
            df.rename(columns={c: _column_to_title(c) for c in df.columns})
            if titled_columns
            else df
        )
        styled_df = (
            display_df.style.set_table_styles(table_styles)
            .format({col: get_column_formatter(col) for col in display_df.columns})
            .set_caption(caption)
        )

        table_html = styled_df.to_html(index=show_row_numbers, escape=False)
        scrollable_html = f"""<div style="overflow-x:auto;
                                    scrollbar-width: thin;
                                    scrollbar-color: #888 #f1f1f1;
                                    -webkit-scrollbar-width: thin;
                                    -webkit-scrollbar-track-background: #f1f1f1;
                                    -webkit-scrollbar-thumb-background: #888;
                                    -webkit-scrollbar-thumb-hover-background: #555;">
                                {table_html}
                            </div>"""

        display(HTML(scrollable_html))


def display_interactive_table(
    df: pd.DataFrame,
    search_by_column: str,
    caption: str = "",
    default_sortby_column: Optional[str] = None,
    default_sort_is_descending: bool = False,
    columns_to_filter_by: Optional[list[str]] = None,
    column_specs: Optional[list[tuple[str, str | ColumnFilterSpec]]] = None,
    external_search_box: Optional[widgets.Text] = None,
    titled_columns: bool = True,
) -> None:
    """
    Displays an interactive, paginated, filterable, and sortable table, using ipywidgets.

    Long text columns (e.g., JSON data) are automatically truncated to MAX_CELL_WIDTH characters.
    Hover over truncated cells (marked with dotted underline) to see full content in a copyable tooltip.

    Args:
        df (pd.DataFrame): The DataFrame containing the data to display in the table.
        search_by_column (str): The column name to use for the search box functionality.
        caption (str, optional): Caption text to display above the table. Defaults to "".
        default_sortby_column (str | None, optional): The column to sort by initially when the table loads.
            If None, defaults to the first column. Defaults to None.
        default_sort_is_descending (bool, optional): Whether to sort in descending order initially. Defaults to False.
        columns_to_filter_by (list[str] | None, optional):
            List of column names to create filters for.
            - If None (default), filters will be created for all filterable columns.
            - If an empty list [], no filters will be created.
            - If a list of column names, only those columns (if present in the dataframe) will have filters.
        column_specs (list[tuple[str, str | ColumnFilterSpec]], optional):
            List of tuples that define which columns can be filtered
            and their user-friendly display names or full ColumnFilterSpec settings.
            - If None (default), auto-generates specs for all DataFrame columns using column names as display names.
            - If provided, only these columns will be considered for filtering with their custom display specs.
        external_search_box (widgets.Text or None, optional):
            External search box widget to allow interactivity with the search box from the outside,
            for example to allow multiple diagrams to sync and search for the same value at once.
            If None (default), search box widget will be handled internally
        titled_columns (bool, optional): Whether to render column headings in Title Case.
            See :func:`display_table` for details. Defaults to True.

    Example:
        # Basic usage with search and sorting
        display_interactive_table(df, search_by_column='name', default_sortby_column='date', default_sort_is_descending=True)

        # With filtering and custom formatting
        display_interactive_table(
            df,
            search_by_column='processName',
            caption="Process Performance Summary"
            columns_to_filter_by=['processId'],
            column_specs=[('duration', 'Duration'), ('processId', 'Process ID'), ('processName', 'Process Name')],
        )
    """

    # Create search control
    search_box, apply_search = create_search_control(
        search_by_column, external_search_box
    )

    # Create sorting controls
    sorting_controls, apply_sorting = create_sorting_controls(
        df, default_sortby_column, default_sort_is_descending
    )

    # Create pagination controls
    pagination_controls, apply_pagination = create_pagination_controls(
        df, default_page_size=20
    )

    output = widgets.Output()

    # Store the current filtered dataframe for sorting/paging operations
    current_filtered_df = df

    def update_table_display(filtered_df: pd.DataFrame) -> None:
        """Update the table display with filtered data, applying search, sort, and pagination."""
        nonlocal current_filtered_df
        current_filtered_df = filtered_df

        with output:
            # Apply search and sorting first
            result_df = apply_search(filtered_df)
            result_df = apply_sorting(result_df)

            # Update pagination slider state before applying pagination
            # This ensures the slider max/value matches the filtered/sorted data
            pagination_controls["update_pagination_slider"](result_df)

            # Now apply pagination (which reads the slider state)
            result_df = apply_pagination(result_df)

            clear_output(wait=True)
            display_table(
                result_df,
                caption,
                show_controls=False,
                titled_columns=titled_columns,
            )

    def on_control_change(change: Optional[dict[str, Any]] = None) -> None:
        """Handle changes to search, sort, and pagination controls."""
        # Skip processing if we're programmatically updating the slider to prevent recursion
        if pagination_controls["_updating_slider_flag"]["value"]:
            return

        # Reset to page 1 when search or page size changes
        if change is not None and change["owner"] in (
            search_box,
            pagination_controls["page_size"],
        ):
            # Use the update function to set page to 1, which will respect the flag
            pagination_controls["_updating_slider_flag"]["value"] = True
            try:
                pagination_controls["page_slider"].value = 1
            finally:
                pagination_controls["_updating_slider_flag"]["value"] = False

        update_table_display(current_filtered_df)

    # Set up observers for controls
    search_box.observe(on_control_change, names="value")
    sorting_controls["sort_column"].observe(on_control_change, names="value")
    sorting_controls["sort_descending"].observe(on_control_change, names="v_model")
    for widget in (
        pagination_controls["page_size"],
        pagination_controls["page_slider"],
    ):
        widget.observe(on_control_change, names="value")

    # Create filter widgets if needed
    if columns_to_filter_by:
        filter_widgets = create_filters_controls(
            df, update_table_display, columns_to_filter_by, column_specs
        )
        filter_label = widgets.Label(
            value="Filter By Columns:", layout=widgets.Layout(margin="20px 0px 0px 0px")
        )
        ui = widgets.VBox(
            [
                sorting_controls["sort_controls"],
                search_box,
                pagination_controls["paging_controls"],
                filter_label,
                filter_widgets,
                output,
            ]
        )
    else:
        ui = widgets.VBox(
            [
                sorting_controls["sort_controls"],
                search_box,
                pagination_controls["paging_controls"],
                output,
            ]
        )

    display(ui)

    # Initialize display
    update_table_display(df)


def display_interactive_custom_chart(
    df: pd.DataFrame,
    plot_callback: Callable[[pd.DataFrame], None],
    columns_to_filter_by: Optional[list[str]] = None,
    column_specs: Optional[list[tuple[str, str | ColumnFilterSpec]]] = None,
) -> None:
    """
    Displays an interactive chart for the given DataFrame with filter controls.

    This is a generic function that handles filtering and calls a user-provided plotting callback.
    It can be used for any type of chart (histograms, bar charts, scatter plots, etc.).

    Args:
        df (pd.DataFrame): The DataFrame containing the data to plot.
        plot_callback (callable): A function that takes a filtered DataFrame and creates a plot.
            The callback should handle all the plotting logic and call fig.show() or similar.
        columns_to_filter_by (list[str], optional): List of column names to provide dropdown filters for.
            If None, all filters are shown.
        column_specs (list[tuple[str, str | ColumnFilterSpec]], optional):
            List of tuples that define which columns can be filtered
            and their user-friendly display names or full ColumnFilterSpec settings.
            - If None (default), auto-generates specs for all DataFrame columns using column names as display names.
            - If provided, only these columns will be considered for filtering with their custom display specs.

    Example:
        def my_plot_function(filtered_df):
            fig = go.Figure()
            # ... create your plot using filtered_df ...
            fig.show()

        display_interactive_custom_chart(df, my_plot_function, columns_to_filter_by=['column1', 'column2'])
    """
    if not callable(plot_callback):
        raise TypeError("plot_callback must be callable")

    output = widgets.Output()

    def update_chart(filtered_df: pd.DataFrame) -> None:
        """Wrapper that handles output widget and calls the user's plot callback."""
        with output:
            clear_output(wait=True)
            plot_callback(filtered_df)

    # Create filter widgets with automatic observer setup
    filter_widgets = create_filters_controls(
        df, update_chart, columns_to_filter_by, column_specs
    )

    # Create UI with filter widgets and output
    ui = widgets.VBox([filter_widgets, output])

    display(ui)

    # Initialize chart with unfiltered data
    update_chart(df)


def display_selectable_table(
    df: pd.DataFrame,
    selected_id: int = -1,
    caption: str = "",
    max_width: Optional[str] = None,
    selected_item_widget: Optional[widgets.Widget] = None,
    details_output_widget: Optional[widgets.Output] = None,
    selected_timestamp_widget: Optional[widgets.Widget] = None,
    display_details_func: Optional[
        Callable[[int, widgets.Output, Optional[int]], None]
    ] = None,
    update_table_func: Optional[Callable[[], None]] = None,
    on_selection_change: Optional[Callable[[], None]] = None,
    comparison_metadata: Optional[list[dict[str, Any]]] = None,
    table_class_suffix: str = "table",
    compact_mode: bool = False,
    id_column: Optional[str] = None,
    titled_columns: bool = True,
) -> None:
    """
    Display a selectable table with row selection support using ipyvuetify DataTable.

    This function creates an interactive table where rows can be clicked to select items.
    Selected rows are highlighted, and clicking on a row can trigger callbacks to display
    item details or update other UI elements.

    Args:
        df (pd.DataFrame): DataFrame to display
        selected_id (int, optional): Currently selected item ID (-1 for no selection). Defaults to -1.
        caption (str, optional): Caption text to display above the table. Defaults to "".
        max_width (str | None, optional): Maximum width of the table (e.g., "900px").
            If None, table fills the container width. Defaults to None.
        selected_item_widget (widgets.Widget | None, optional): Widget to update when row is clicked.
            Typically an IntText widget storing the selected item ID. Defaults to None.
        details_output_widget (widgets.Output | None, optional): Output widget where item details
            should be displayed. Defaults to None.
        selected_timestamp_widget (widgets.Widget | None, optional): Widget with current timestamp value
            (used for diff table to filter items by timestamp). Defaults to None.
        display_details_func (callable | None, optional): Function to call to display item details.
            Signature: func(item_id: int, output_widget: widgets.Output, timestamp: int | None) -> None.
            Defaults to None.
        update_table_func (callable | None, optional): Function to call to refresh the entire table display
            after row selection (to update highlighting). Signature: func() -> None. Defaults to None.
        on_selection_change (callable | None, optional): Additional callback function to call after
            selection changes. Signature: func() -> None. Defaults to None.
        comparison_metadata (list[dict] | None, optional): List of metadata dictionaries for each row,
            used to highlight differences in comparison mode. Each dict should have:
            - 'state': 'identical', 'different', 'one_sided_left', or 'one_sided_right'
            - 'diff_fields': set of field names that differ (for 'different' state).
            Defaults to None.
        table_class_suffix (str, optional): Suffix for CSS class names to avoid conflicts between
            multiple tables. Defaults to "table".
        compact_mode (bool, optional): Enable compact rendering with smaller fonts, narrower columns,
            and text truncation. Useful for side-by-side comparison tables. Defaults to False.
        id_column (str | None, optional): Column name to use for row identification.
            If not set, uses '_row_id' or 'ID' columns. If neither are present, rows will not be selectable.
            Note: if using '_row_id' name, this column will be automatically hidden from display.
        titled_columns (bool, optional): Whether to render column headings in Title Case.
            Only the displayed heading text is affected; the underlying row data keys,
            the ``id_column`` argument, and the ``compact_widths`` lookup all continue
            to reference the original column names. See :func:`display_table` for details.
            Defaults to True.

    Example:
        # Basic usage with row selection
        selected_id_widget = widgets.IntText(value=-1)
        details_output = widgets.Output()

        def show_details(item_id, output, timestamp):
            with output:
                clear_output(wait=True)
                display(HTML(f"<b>Item {item_id}</b>"))

        display_selectable_table(
            df,
            selected_id=selected_id_widget.value,
            caption="My Items",
            selected_item_widget=selected_id_widget,
            details_output_widget=details_output,
            display_details_func=show_details,
            table_class_suffix='my-table'
        )
    """
    import ipyvuetify as vui

    if df.empty:
        display(
            HTML(
                f'<div style="padding: 20px; text-align: center; color: #696969;"><i>No data to display</i></div>'
            )
        )
        return

    # Determine which column to use for row identification
    # Priority: id_column parameter > '_row_id' > 'ID'
    if id_column is not None:
        actual_id_column = id_column
    elif "_row_id" in df.columns:
        actual_id_column = "_row_id"
    else:
        actual_id_column = "ID"

    # Get columns to display (hide _row_id from display)
    display_columns = [col for col in df.columns if col != "_row_id"]

    def _header_text(col: str) -> str:
        return _column_to_title(col) if titled_columns else col

    # Display caption if provided
    if caption:
        caption_style = "font-size: 1.4em; font-weight: bold; padding: 10px; border-bottom: 2px solid #ddd;"
        if max_width:
            caption_style += f" max-width: {max_width};"
        display(HTML(f"<div style='{caption_style}'>{caption}</div>"))

    # Replace NaN values to avoid JSON serialization warnings
    # Convert to dict first, then handle NaN values in the records
    # In compact mode, add width hints to headers for tighter column widths
    if compact_mode:
        # Define compact column widths for common column names
        compact_widths = {
            "Heap ID": "55px",
            "Heap Name": "90px",
            "Resource ID": "55px",
            "Resource Name": "90px",
            "Name": "90px",
            "Memory Type": "80px",
            "Size (KB)": "60px",
            "Residency": "65px",
            "Format": "110px",
            "Allocated At (s)": "75px",
            "Latest Transition (s)": "75px",
        }
        headers = [
            {
                "text": _header_text(col),
                "value": col,
                "sortable": False,
                "width": compact_widths.get(col, "auto"),
            }
            for col in display_columns
        ]
    else:
        headers = [
            {"text": _header_text(col), "value": col, "sortable": False}
            for col in display_columns
        ]
    items = df.to_dict("records")

    # Clean NaN values in the items list
    for item in items:
        for key, value in item.items():
            # Skip collection types (list, tuple, dict) as pd.isna() doesn't work on them
            if isinstance(value, (list, tuple, dict)):
                continue
            if pd.isna(value):
                # Use empty string for all NaN values (preferred over 0 or NA for empty cells)
                item[key] = ""

    # Add global CSS for table styling
    table_class = f"selectable-item-{table_class_suffix}"

    # Base font size - smaller in compact mode
    cell_font_size = "10px" if compact_mode else "12px"
    header_font_size = "10px" if compact_mode else "12px"

    # Compact mode adds text truncation and tighter padding
    compact_css = ""
    if compact_mode:
        compact_css = f"""
.{table_class} thead th {{
    font-size: {header_font_size} !important;
    padding: 4px 6px !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
}}
.{table_class} tbody tr td {{
    padding: 2px 6px !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
    max-width: 120px !important;
}}
.{table_class} {{
    table-layout: fixed !important;
}}
"""

    global_css = f"""
<style>
.{table_class} {{
    border: 1px solid #ddd !important;
    border-radius: 4px !important;
}}
.{table_class} tbody tr {{
    cursor: pointer;
    transition: background-color 0.2s ease;
}}
.{table_class} tbody tr td {{
    font-size: {cell_font_size} !important;
}}
.{table_class} tbody tr:hover td {{
    background-color: #d3d3d3 !important;
}}
.item-table-container {{
    padding: 0 !important;
    margin: 0 !important;
    width: 100% !important;
}}
{compact_css}
</style>
"""
    display(HTML(global_css))

    # Build row-specific styling as one CSS block to avoid many display() calls
    row_style_rules: list[str] = []

    # Highlight selected row if present
    if isinstance(selected_id, (int, float)) and selected_id >= 0:
        try:
            ids_list = [row.get(actual_id_column) for row in items]
            if selected_id in ids_list:
                row_pos = ids_list.index(selected_id) + 1  # nth-child is 1-based
                row_style_rules.extend(
                    [
                        f".{table_class} tbody tr:nth-child({row_pos}) td {{",
                        "    background-color: rgba(100, 149, 237, 0.18) !important;",
                        "}",
                        f".{table_class} tbody tr:nth-child({row_pos}) {{",
                        "    border-left: 3px solid #6495ed !important;",
                        "}",
                        f".{table_class} tbody tr:nth-child({row_pos}):hover td {{",
                        "    background-color: rgba(100, 149, 237, 0.35) !important;",
                        "}",
                    ]
                )
        except (KeyError, ValueError, TypeError) as e:
            print(f"Warning: Could not apply row highlighting: {e}")

    # Apply comparison metadata styling if provided
    if comparison_metadata:
        try:
            headers_list = [h["value"] for h in headers]
            header_index_map = {
                field_name: col_idx + 1
                for col_idx, field_name in enumerate(headers_list)
            }

            for idx, meta in enumerate(comparison_metadata):
                row_pos = idx + 1  # nth-child is 1-based
                state = meta.get("state", "identical")
                diff_fields = meta.get("diff_fields", set())

                if state == "different":
                    # Red font color for different rows
                    row_style_rules.extend(
                        [
                            f".{table_class} tbody tr:nth-child({row_pos}) {{",
                            "    color: #ff0000 !important;",
                            "}",
                        ]
                    )

                    # Bold specific cells that differ
                    if diff_fields:
                        for field in diff_fields:
                            col_idx = header_index_map.get(field)
                            if col_idx is None:
                                continue
                            row_style_rules.extend(
                                [
                                    f".{table_class} tbody tr:nth-child({row_pos}) td:nth-child({col_idx}) {{",
                                    "    font-weight: bold !important;",
                                    "}",
                                ]
                            )

                elif state in ("one_sided_left", "one_sided_right"):
                    # Green font color for one-sided rows
                    row_style_rules.extend(
                        [
                            f".{table_class} tbody tr:nth-child({row_pos}) {{",
                            "    color: #008000 !important;",
                            "}",
                        ]
                    )

        except (KeyError, TypeError, IndexError, AttributeError) as e:
            print(f"Warning: Could not apply comparison styling: {e}")

    if row_style_rules:
        row_css = "<style>\n" + "\n".join(row_style_rules) + "\n</style>"
        display(HTML(row_css))

    # Create DataTable
    data_table = vui.DataTable(
        headers=headers,
        items=items,
        item_key=actual_id_column,
        hide_default_footer=True,
        items_per_page=-1,  # Disable internal pagination - we handle it externally
        dense=True,
        class_=f"elevation-1 {table_class}",
        style_="cursor: pointer;",
    )

    # Handle row clicks
    if selected_item_widget is not None:

        def on_row_click(_widget: Any, _event: Any, data: Any) -> None:
            """Handle row clicks to select item"""
            if data is not None and isinstance(data, dict) and actual_id_column in data:
                clicked_id = data[actual_id_column]

                # Only update if different from current selection
                if selected_item_widget.value != clicked_id:
                    selected_item_widget.value = clicked_id

                    # Refresh table to apply row highlight
                    if update_table_func:
                        try:
                            update_table_func()
                        except Exception as e:
                            import traceback

                            print(f"Warning: Could not update table display: {e}")
                            traceback.print_exc()

                    # Display item details
                    if display_details_func and details_output_widget:
                        timestamp = (
                            selected_timestamp_widget.value
                            if selected_timestamp_widget
                            else None
                        )
                        display_details_func(
                            clicked_id, details_output_widget, timestamp
                        )

                    # Call custom callback if provided
                    if on_selection_change:
                        on_selection_change()

        data_table.on_event("click:row", on_row_click)

    # Wrap table in container
    if max_width:
        container = vui.Container(
            fluid=True,
            class_="item-table-container pa-0 ma-0",
            style_=f"max-width: {max_width}; width: 100%; padding: 0; margin: 0;",
            children=[data_table],
        )
    else:
        container = vui.Container(
            fluid=True,
            class_="item-table-container pa-0 ma-0",
            style_="width: 100%; padding: 0; margin: 0;",
            children=[data_table],
        )

    display(container)
