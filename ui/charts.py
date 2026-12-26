"""Plotly chart builders. Each function takes a DataFrame from ReportGenerator /
PeakHourPredictor and returns a figure. No Streamlit drawing here (easy to test).
Titles, axes, legends, day names and levels are translated with t()."""
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from laundry import DAY_NAMES
from ui.i18n import day_name, level_label, machine_name, model_label, status_label, t
from ui.view_models import LEVEL_STYLES

TYPE_COLORS = {"washer": "#2563eb", "dryer": "#9333ea"}
TEMPLATE = "plotly_white"


def _style(fig, title, y_title=None, x_title=None, height=360):
    fig.update_layout(template=TEMPLATE, title=dict(text=title, x=0, font=dict(size=16)),
                      height=height, margin=dict(l=10, r=10, t=55, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1,
                                  title=None))
    if y_title is not None:
        fig.update_yaxes(title=y_title)
    if x_title is not None:
        fig.update_xaxes(title=x_title)
    return fig


def _type_colors():
    """{'Washers': blue, 'Dryers': purple} in the current language."""
    return {t("chart.washers"): TYPE_COLORS["washer"], t("chart.dryers"): TYPE_COLORS["dryer"]}


def _type_labels(df, column="appliance_type"):
    df = df.copy()
    df["Type"] = df[column].map({"washer": t("chart.washers"), "dryer": t("chart.dryers")})
    return df


def _localized_days(values):
    return [day_name(DAY_NAMES.index(d)) for d in values]


# ----------------------------------------------------------------------
# Live simulation
# ----------------------------------------------------------------------
def utilization_by_machine(df):
    df = _type_labels(df)
    df["machine"] = df["name"].map(machine_name)
    df["status"] = df["current_status"].map(status_label)
    fig = px.bar(df, x="machine", y="utilization_pct", color="Type", text="utilization_pct",
                 color_discrete_map=_type_colors(),
                 hover_data={"busy_minutes": True, "open_minutes": True, "status": True},
                 labels={"busy_minutes": t("chart.busy_minutes"), "open_minutes": t("chart.open_minutes"),
                         "status": t("col.status"), "machine": t("col.machine"),
                         "utilization_pct": t("chart.utilization_axis")})
    fig.update_traces(texttemplate="%{text:.1f} %", textposition="outside")
    return _style(fig, t("chart.utilization_title"), t("chart.utilization_axis"), "")


def waiting_times(df):
    df = df[df["appliance_type"] != "all"].copy()
    df = _type_labels(df)
    df["avg"] = pd.to_numeric(df["avg_wait_minutes"]).fillna(0)
    df["label"] = [t("chart.wait_label", minutes=f"{v:.1f}", count=n) if n else t("chart.no_queue_data")
                   for v, n in zip(df["avg"], df["assigned"])]
    fig = px.bar(df, x="Type", y="avg", color="Type", text="label", color_discrete_map=_type_colors(),
                 labels={"avg": t("chart.minutes"), "Type": ""})
    fig.update_traces(textposition="outside")
    fig.update_layout(showlegend=False)
    return _style(fig, t("chart.wait_title"), t("chart.minutes"), "")


def no_shows(df):
    df = _type_labels(df[df["appliance_type"] != "all"])
    long = df.melt(id_vars="Type", value_vars=["reservations_due", "no_shows", "early_cancellations"],
                   var_name="Measure", value_name="Count")
    long["Measure"] = long["Measure"].map({"reservations_due": t("chart.due"),
                                           "no_shows": t("chart.no_shows"),
                                           "early_cancellations": t("chart.early_cancellations")})
    fig = px.bar(long, x="Type", y="Count", color="Measure", barmode="group", text="Count",
                 color_discrete_sequence=["#64748b", "#dc2626", "#f59e0b"],
                 labels={"Count": t("chart.count"), "Type": ""})
    return _style(fig, t("chart.no_show_title"), t("chart.count"), "")


def student_usage(df, limits):
    long = df.melt(id_vars="name", value_vars=["washer_uses", "dryer_uses"],
                   var_name="Type", value_name="Uses")
    long["Type"] = long["Type"].map({"washer_uses": t("chart.washers"), "dryer_uses": t("chart.dryers")})
    fig = px.bar(long, x="name", y="Uses", color="Type", barmode="group",
                 color_discrete_map=_type_colors(), labels={"Uses": t("chart.uses"), "name": ""})
    for appliance_type, limit in limits.items():
        fig.add_hline(y=limit, line_dash="dash", line_color=TYPE_COLORS[appliance_type],
                      annotation_text=t(f"chart.limit_line.{appliance_type}", limit=limit),
                      annotation_position="top left")
    return _style(fig, t("chart.usage_title"), t("chart.uses"), "")


def simulation_hourly_usage(df):
    df = _type_labels(df)
    fig = px.bar(df, x="hour", y="cycles_started", color="Type", barmode="group",
                 color_discrete_map=_type_colors(),
                 labels={"hour": t("chart.hour_of_day"), "cycles_started": t("chart.cycles")})
    fig.update_xaxes(dtick=1)
    return _style(fig, t("chart.sim_hours_title"), t("chart.cycles"), t("chart.hour_of_day"))


# ----------------------------------------------------------------------
# Historical (synthetic)
# ----------------------------------------------------------------------
def historical_hourly_demand(df):
    df = _type_labels(df)
    fig = px.line(df, x="hour", y="avg_occupancy_pct", color="Type", markers=True,
                  color_discrete_map=_type_colors(),
                  labels={"hour": t("chart.hour_of_day"), "avg_occupancy_pct": t("chart.occupancy_axis")})
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(range=[0, 100])
    return _style(fig, t("chart.history_hours_title"), t("chart.occupancy_axis"), t("chart.hour_of_day"))


def weekday_distribution(df):
    df = _type_labels(df)
    df["day"] = _localized_days(df["day_name"])
    fig = px.bar(df, x="day", y="avg_machine_hours", color="Type", barmode="group",
                 color_discrete_map=_type_colors(),
                 category_orders={"day": _localized_days(DAY_NAMES)},
                 labels={"day": "", "avg_machine_hours": t("chart.machine_hours_axis")})
    return _style(fig, t("chart.history_week_title"), t("chart.machine_hours_axis"), "")


# ----------------------------------------------------------------------
# AI predictions
# ----------------------------------------------------------------------
def demand_heatmap(forecast, appliance_type):
    table = forecast[forecast["appliance_type"] == appliance_type]
    pivot = table.pivot(index="day_name", columns="hour", values="predicted_occupancy_pct")
    pivot = pivot.reindex(DAY_NAMES)
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=[f"{h:02d}:00" for h in pivot.columns], y=_localized_days(pivot.index),
        zmin=0, zmax=100, colorscale=[[0, "#16a34a"], [0.4, "#fde047"], [0.75, "#f97316"], [1, "#b91c1c"]],
        colorbar=dict(title="%"),
        hovertemplate="%{y} %{x}<br>" + t("chart.predicted_hover") + ": %{z:.1f} %<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    return _style(fig, t(f"chart.heatmap_title.{appliance_type}"), "", "", height=380)


def predicted_day_profile(forecast, appliance_type, day):
    table = forecast[(forecast["appliance_type"] == appliance_type) & (forecast["day_name"] == day)].copy()
    table["level"] = table["crowding_level"].map(level_label)
    colors = {level_label(level): style["color"] for level, style in LEVEL_STYLES.items()}
    fig = px.bar(table, x="hour", y="predicted_occupancy_pct", color="level",
                 color_discrete_map=colors,
                 category_orders={"level": [level_label(x) for x in ("Quiet", "Moderate", "Busy")]},
                 labels={"hour": t("chart.hour_of_day"), "predicted_occupancy_pct": t("chart.predicted_axis"),
                         "level": t("rec.col_crowding")})
    fig.add_hline(y=40, line_dash="dot", line_color="#a16207", annotation_text=t("chart.moderate_from"),
                  annotation_position="top left")
    fig.add_hline(y=75, line_dash="dot", line_color="#b91c1c", annotation_text=t("chart.busy_from"),
                  annotation_position="top left")
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(range=[0, 100])
    return _style(fig, t("chart.day_profile_title", day=day_name(DAY_NAMES.index(day))),
                  t("chart.predicted_axis"), t("chart.hour_of_day"))


def capacity_outlook(df, appliance_type):
    table = df[df["appliance_type"] == appliance_type].set_index("block_start")
    if not table.empty:
        # Add the closed night hours as empty rows, so the line is broken there
        # instead of drawing a misleading straight line from 23:00 to 07:00.
        all_hours = pd.date_range(table.index.min(), table.index.max(), freq="h")
        table = table.reindex(all_hours)
    table = table.rename_axis("block_start").reset_index()
    fig = go.Figure()
    fig.add_bar(x=table["block_start"], y=table["free_capacity_pct"], name=t("chart.free_capacity"),
                marker_color="#94a3b8")
    fig.add_scatter(x=table["block_start"], y=table["predicted_occupancy_pct"], name=t("chart.predicted_occupancy"),
                    mode="lines+markers", line=dict(color="#3730a3", width=3))
    fig.update_yaxes(range=[0, 105])
    return _style(fig, t("chart.capacity_title"), "%", "")


def recommendation_timeline(capacity_df, appliance_type, recommendations):
    fig = capacity_outlook(capacity_df, appliance_type)
    if recommendations:
        fig.add_scatter(
            x=[r["start_time"] for r in recommendations],
            y=[r["predicted_occupancy_pct"] for r in recommendations],
            mode="markers+text", name=t("chart.recommended_start"),
            text=[f"#{i}" for i in range(1, len(recommendations) + 1)], textposition="top center",
            marker=dict(size=16, color="#16a34a", symbol="star", line=dict(color="white", width=1)))
    fig.update_layout(title=dict(text=t("chart.recommendation_title")))
    return fig


# ----------------------------------------------------------------------
# Model comparison
# ----------------------------------------------------------------------
def model_mae(results, selected_name):
    df = pd.DataFrame(results)
    selected, not_selected = t("chart.selected"), t("chart.not_selected")
    df["Selected"] = [selected if m == selected_name else not_selected for m in df["model"]]
    df["model_label"] = df["model"].map(model_label)
    fig = px.bar(df, x="model_label", y="mae", color="Selected", text="mae",
                 color_discrete_map={selected: "#16a34a", not_selected: "#94a3b8"},
                 labels={"model_label": "", "mae": t("chart.mae_axis")})
    fig.update_traces(texttemplate="%{text:.2f}", textposition="outside")
    return _style(fig, t("chart.mae_title"), t("chart.mae_axis"), "")


def mae_by_day(df):
    table = df.copy()
    table.index = _localized_days(table.index)
    table.columns = [model_label(c) for c in table.columns]
    long = table.reset_index().rename(columns={"index": "Day"}).melt(
        id_vars="Day", var_name="Model", value_name="MAE")
    fig = px.bar(long, x="Day", y="MAE", color="Model", barmode="group",
                 color_discrete_sequence=["#16a34a", "#64748b"], labels={"Day": "", "MAE": t("chart.mae_axis")})
    return _style(fig, t("chart.mae_day_title"), t("chart.mae_axis"), "")
