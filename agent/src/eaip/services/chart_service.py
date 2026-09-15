"""
EAIP Chart Service

Generates Plotly charts from analytics data.
Charts are returned as JSON for inline rendering in Streamlit.

Supported chart types:
- bar: Comparison charts (periods, categories, departments)
- line: Trend and time-series charts
- pie: Distribution charts
- area: Stacked area for cumulative data
"""

import json
from datetime import datetime
from typing import Any

import plotly.express as px
import plotly.graph_objects as go
from plotly.io import to_json

import structlog

logger = structlog.get_logger()


# Chart color palette (EAIP brand colors)
CHART_COLORS = [
    "#4F46E5",  # Primary indigo
    "#10B981",  # Green
    "#F59E0B",  # Amber
    "#EF4444",  # Red
    "#8B5CF6",  # Purple
    "#06B6D4",  # Cyan
    "#EC4899",  # Pink
    "#6366F1",  # Indigo light
]


def create_bar_chart(
    data: list[dict],
    x_field: str,
    y_field: str,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    color_field: str | None = None,
    horizontal: bool = False,
) -> dict:
    """
    Create a bar chart.

    Args:
        data: List of data points [{x_field: value, y_field: value}]
        x_field: Field name for X axis
        y_field: Field name for Y axis
        title: Chart title
        x_label: X axis label
        y_label: Y axis label
        color_field: Optional field for color grouping
        horizontal: If True, create horizontal bar chart

    Returns:
        Plotly chart JSON
    """
    if not data:
        return _empty_chart(title or "No Data")

    orientation = "h" if horizontal else "v"

    if color_field and color_field in data[0]:
        fig = px.bar(
            data,
            x=x_field if not horizontal else y_field,
            y=y_field if not horizontal else x_field,
            color=color_field,
            title=title,
            color_discrete_sequence=CHART_COLORS,
            orientation=orientation,
        )
    else:
        fig = px.bar(
            data,
            x=x_field if not horizontal else y_field,
            y=y_field if not horizontal else x_field,
            title=title,
            color_discrete_sequence=CHART_COLORS,
            orientation=orientation,
        )

    _apply_chart_styling(fig, x_label, y_label)

    return json.loads(to_json(fig))


def create_line_chart(
    data: list[dict],
    x_field: str,
    y_field: str,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    group_field: str | None = None,
    markers: bool = True,
) -> dict:
    """
    Create a line chart.

    Args:
        data: List of data points
        x_field: Field name for X axis (typically date/period)
        y_field: Field name for Y axis
        title: Chart title
        x_label: X axis label
        y_label: Y axis label
        group_field: Optional field for multiple lines
        markers: If True, show data point markers

    Returns:
        Plotly chart JSON
    """
    if not data:
        return _empty_chart(title or "No Data")

    if group_field and group_field in data[0]:
        fig = px.line(
            data,
            x=x_field,
            y=y_field,
            color=group_field,
            title=title,
            markers=markers,
            color_discrete_sequence=CHART_COLORS,
        )
    else:
        fig = px.line(
            data,
            x=x_field,
            y=y_field,
            title=title,
            markers=markers,
            color_discrete_sequence=CHART_COLORS,
        )

    _apply_chart_styling(fig, x_label, y_label)

    return json.loads(to_json(fig))


def create_pie_chart(
    data: list[dict],
    labels_field: str,
    values_field: str,
    title: str = "",
    hole: float = 0.3,
) -> dict:
    """
    Create a pie/donut chart.

    Args:
        data: List of data points
        labels_field: Field name for labels
        values_field: Field name for values
        title: Chart title
        hole: Hole size (0 = pie, >0 = donut)

    Returns:
        Plotly chart JSON
    """
    if not data:
        return _empty_chart(title or "No Data")

    fig = px.pie(
        data,
        names=labels_field,
        values=values_field,
        title=title,
        hole=hole,
        color_discrete_sequence=CHART_COLORS,
    )

    fig.update_traces(textposition="inside", textinfo="percent+label")
    fig.update_layout(
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=-0.2),
    )

    return json.loads(to_json(fig))


def create_area_chart(
    data: list[dict],
    x_field: str,
    y_field: str,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    group_field: str | None = None,
    stacked: bool = True,
) -> dict:
    """
    Create an area chart.

    Args:
        data: List of data points
        x_field: Field name for X axis
        y_field: Field name for Y axis
        title: Chart title
        x_label: X axis label
        y_label: Y axis label
        group_field: Optional field for stacked areas
        stacked: If True, stack multiple areas

    Returns:
        Plotly chart JSON
    """
    if not data:
        return _empty_chart(title or "No Data")

    if group_field and group_field in data[0]:
        fig = px.area(
            data,
            x=x_field,
            y=y_field,
            color=group_field,
            title=title,
            color_discrete_sequence=CHART_COLORS,
            line_group=group_field if stacked else None,
        )
    else:
        fig = px.area(
            data,
            x=x_field,
            y=y_field,
            title=title,
            color_discrete_sequence=CHART_COLORS,
        )

    _apply_chart_styling(fig, x_label, y_label)

    return json.loads(to_json(fig))


def create_trend_chart(
    historical_data: list[dict],
    forecast_data: list[dict] | None,
    x_field: str,
    y_field: str,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
) -> dict:
    """
    Create a trend chart with optional forecast.

    Args:
        historical_data: Historical data points
        forecast_data: Optional forecast data points
        x_field: Field name for X axis (period)
        y_field: Field name for Y axis
        title: Chart title
        x_label: X axis label
        y_label: Y axis label

    Returns:
        Plotly chart JSON
    """
    if not historical_data:
        return _empty_chart(title or "No Data")

    fig = go.Figure()

    # Historical line
    x_hist = [d[x_field] for d in historical_data]
    y_hist = [d[y_field] for d in historical_data]

    fig.add_trace(go.Scatter(
        x=x_hist,
        y=y_hist,
        mode="lines+markers",
        name="Actual",
        line=dict(color=CHART_COLORS[0], width=2),
        marker=dict(size=8),
    ))

    # Forecast line (if provided)
    if forecast_data:
        x_forecast = [d[x_field] for d in forecast_data]
        y_forecast = [d[y_field] for d in forecast_data]

        fig.add_trace(go.Scatter(
            x=x_forecast,
            y=y_forecast,
            mode="lines+markers",
            name="Forecast",
            line=dict(color=CHART_COLORS[1], dash="dash", width=2),
            marker=dict(size=8, symbol="diamond"),
        ))

        # Confidence interval (if present)
        if "lower" in forecast_data[0] and "upper" in forecast_data[0]:
            y_lower = [d["lower"] for d in forecast_data]
            y_upper = [d["upper"] for d in forecast_data]

            fig.add_trace(go.Scatter(
                x=x_forecast + x_forecast[::-1],
                y=y_upper + y_lower[::-1],
                fill="toself",
                fillcolor="rgba(16,185,129,0.2)",
                line=dict(color="rgba(255,255,255,0)"),
                name="Confidence Interval",
                showlegend=True,
            ))

    fig.update_layout(
        title=title,
        xaxis_title=x_label or x_field,
        yaxis_title=y_label or y_field,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )

    _apply_chart_styling(fig, x_label, y_label)

    return json.loads(to_json(fig))


def create_kpi_comparison(
    current_value: float,
    previous_value: float,
    label: str,
    format_str: str = ",.0f",
) -> dict:
    """
    Create a KPI comparison indicator.

    Args:
        current_value: Current period value
        previous_value: Previous period value
        label: KPI label
        format_str: Number format string

    Returns:
        Plotly indicator JSON
    """
    delta = current_value - previous_value
    delta_pct = (delta / previous_value * 100) if previous_value != 0 else 0

    fig = go.Figure()

    fig.add_trace(go.Indicator(
        mode="number+delta",
        value=current_value,
        delta={
            "reference": previous_value,
            "relative": False,
            "valueformat": format_str,
            "increasing": {"color": CHART_COLORS[1]},
            "decreasing": {"color": CHART_COLORS[3]},
        },
        number={"valueformat": format_str},
        title={"text": label},
    ))

    fig.update_layout(
        height=150,
        margin=dict(l=20, r=20, t=40, b=20),
    )

    return json.loads(to_json(fig))


def detect_chart_type(intent: str, data: list[dict]) -> str:
    """
    Auto-detect best chart type based on intent and data.

    Args:
        intent: Query intent
        data: Data to visualize

    Returns:
        Chart type: "bar", "line", "pie", "area", "trend"
    """
    # Intent-based detection
    intent_chart_map = {
        "data_trend": "line",
        "data_forecast": "trend",
        "data_compare": "bar",
        "data_kpi": "bar",
        "data_query": "bar",
    }

    if intent in intent_chart_map:
        return intent_chart_map[intent]

    # Data-based detection
    if not data:
        return "bar"

    sample = data[0]
    fields = list(sample.keys())

    # If there's a period/date field and numeric values, use line
    date_fields = {"period", "date", "month", "year"}
    if any(f in date_fields for f in fields):
        return "line"

    # If there are few categories, pie chart works
    if len(data) <= 5 and len(data) > 1:
        return "pie"

    return "bar"


def create_chart_from_analytics(
    data: list[dict],
    intent: str,
    title: str = "",
    chart_type: str | None = None,
) -> dict:
    """
    Create chart from analytics engine output.

    Auto-detects chart type if not specified.

    Args:
        data: Analytics data
        intent: Query intent
        title: Chart title
        chart_type: Optional explicit chart type

    Returns:
        Plotly chart JSON
    """
    if not data:
        return _empty_chart(title or "No Data")

    log = logger.bind(intent=intent, data_count=len(data))
    log.info("creating_chart")

    # Auto-detect chart type if not specified
    if not chart_type:
        chart_type = detect_chart_type(intent, data)

    sample = data[0]
    fields = list(sample.keys())

    # Find X and Y fields
    x_field = _find_field(fields, ["period", "date", "month", "category", "department", "name"])
    y_field = _find_field(fields, ["amount", "total", "count", "value", "revenue", "expense"])

    if chart_type == "bar":
        return create_bar_chart(data, x_field, y_field, title=title)
    elif chart_type == "line":
        return create_line_chart(data, x_field, y_field, title=title)
    elif chart_type == "pie":
        return create_pie_chart(data, x_field, y_field, title=title)
    elif chart_type == "area":
        return create_area_chart(data, x_field, y_field, title=title)
    elif chart_type == "trend":
        # For trend, split into historical and forecast
        hist = [d for d in data if not d.get("is_forecast")]
        forecast = [d for d in data if d.get("is_forecast")]
        return create_trend_chart(hist, forecast if forecast else None, x_field, y_field, title=title)
    else:
        return create_bar_chart(data, x_field, y_field, title=title)


def _empty_chart(title: str) -> dict:
    """Create empty chart placeholder."""
    fig = go.Figure()
    fig.add_annotation(
        text="No data available",
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=16, color="gray"),
    )
    fig.update_layout(
        title=title,
        xaxis=dict(showgrid=False, showticklabels=False, zeroline=False),
        yaxis=dict(showgrid=False, showticklabels=False, zeroline=False),
    )
    return json.loads(to_json(fig))


def _apply_chart_styling(fig: go.Figure, x_label: str = "", y_label: str = "") -> None:
    """Apply consistent EAIP styling to chart."""
    fig.update_layout(
        font=dict(family="Inter, sans-serif", size=12),
        title_font=dict(size=16),
        plot_bgcolor="white",
        paper_bgcolor="white",
        xaxis=dict(
            title=x_label,
            showgrid=True,
            gridcolor="rgba(0,0,0,0.1)",
        ),
        yaxis=dict(
            title=y_label,
            showgrid=True,
            gridcolor="rgba(0,0,0,0.1)",
        ),
        margin=dict(l=60, r=40, t=60, b=60),
        hovermode="x unified",
    )


def _find_field(fields: list[str], candidates: list[str]) -> str:
    """Find first matching field from candidates."""
    for candidate in candidates:
        for field in fields:
            if candidate.lower() in field.lower():
                return field
    return fields[0] if fields else "value"

