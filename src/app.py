"""
Polymarket Arbitrage Bot — Management Dashboard
Real-time monitoring and control GUI built with Dash.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import logging
import dash
import dash_bootstrap_components as dbc
from dash import dcc, html, Input, Output, State, callback_context
import plotly.graph_objects as go

import config
from bot.engine import start_bot, stop_bot, is_running
from bot.state import bot_state

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# App init
# ─────────────────────────────────────────────
app = dash.Dash(
    __name__,
    external_stylesheets=[dbc.themes.DARKLY],
    title="Polymarket Arb Bot",
    suppress_callback_exceptions=True,
)
server = app.server  # expose for gunicorn


# ─────────────────────────────────────────────
# Helper components
# ─────────────────────────────────────────────
def stat_card(title: str, value_id: str, subtitle: str = "", color: str = "secondary"):
    return dbc.Card(
        dbc.CardBody([
            html.P(title, className="text-muted mb-1",
                   style={"fontSize": "0.75rem", "textTransform": "uppercase", "letterSpacing": "1px"}),
            html.H3(id=value_id, className="mb-0 fw-bold"),
            html.Small(subtitle, className="text-muted") if subtitle else html.Span(),
        ]),
        className="h-100",
        style={"borderLeft": f"3px solid var(--bs-{color})"},
    )


def price_card(symbol: str, price_id: str, change_id: str):
    return dbc.Card(
        dbc.CardBody([
            html.Div([
                html.Span(symbol, className="fw-bold me-2", style={"fontSize": "1.1rem"}),
                html.Span("USDT", className="text-muted", style={"fontSize": "0.8rem"}),
            ]),
            html.H4(id=price_id, className="mb-0 font-monospace"),
            html.Small(id=change_id),
        ]),
    )


# ─────────────────────────────────────────────
# Layout
# ─────────────────────────────────────────────
app.layout = dbc.Container(
    fluid=True,
    style={"minHeight": "100vh", "backgroundColor": "#1a1a2e"},
    children=[
        dcc.Interval(id="interval-fast", interval=2000, n_intervals=0),
        dcc.Interval(id="interval-slow", interval=5000, n_intervals=0),

        # ── Header ──
        dbc.Row(
            dbc.Col(
                html.Div([
                    html.H2("⚡ Polymarket Arbitrage Bot", className="mb-0 fw-bold"),
                    html.Small(
                        "Latency arbitrage on BTC/ETH short-duration contracts",
                        className="text-muted",
                    ),
                ], className="d-flex flex-column py-3"),
            ),
            className="mb-2",
        ),

        # ── Status bar ──
        dbc.Row([
            dbc.Col(stat_card("Status", "stat-status", color="success"), md=2),
            dbc.Col(stat_card("Balance", "stat-balance", "USDC", color="info"), md=2),
            dbc.Col(stat_card("Total PnL", "stat-pnl", color="warning"), md=2),
            dbc.Col(stat_card("Win Rate", "stat-winrate", color="success"), md=2),
            dbc.Col(stat_card("Total Trades", "stat-trades", color="secondary"), md=2),
            dbc.Col(stat_card("Drawdown", "stat-drawdown", color="danger"), md=2),
        ], className="mb-3 g-2"),

        # ── Live prices + controls ──
        dbc.Row([
            dbc.Col(price_card("BTC", "price-btc", "change-btc"), md=3),
            dbc.Col(price_card("ETH", "price-eth", "change-eth"), md=3),
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.P("Risk Meters", className="text-muted mb-2",
                               style={"fontSize": "0.75rem", "textTransform": "uppercase"}),
                        html.Div([
                            html.Small("Daily PnL", className="text-muted"),
                            dbc.Progress(id="bar-daily", value=0, color="success",
                                         className="mb-2", style={"height": "8px"}),
                        ]),
                        html.Div([
                            html.Small("Total Drawdown", className="text-muted"),
                            dbc.Progress(id="bar-drawdown", value=0, color="danger",
                                         style={"height": "8px"}),
                        ]),
                    ]),
                ),
                md=3,
            ),
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.P("Controls", className="text-muted mb-2",
                               style={"fontSize": "0.75rem", "textTransform": "uppercase"}),
                        dbc.Row([
                            dbc.Col(
                                dbc.Button("▶ Start", id="btn-start", color="success",
                                           size="sm", className="w-100"),
                                width=6,
                            ),
                            dbc.Col(
                                dbc.Button("■ Stop", id="btn-stop", color="danger",
                                           size="sm", className="w-100"),
                                width=6,
                            ),
                        ], className="mb-2"),
                        dbc.Switch(id="switch-paper", label="Paper Mode", value=True, className="mb-0"),
                        html.Div(id="ctrl-feedback", className="mt-1"),
                    ]),
                ),
                md=3,
            ),
        ], className="mb-3 g-2"),

        # ── PnL chart + trades table ──
        dbc.Row([
            dbc.Col(
                dbc.Card([
                    dbc.CardHeader("Portfolio Growth", className="fw-bold"),
                    dbc.CardBody(
                        dcc.Graph(id="chart-pnl", config={"displayModeBar": False},
                                  style={"height": "300px"}),
                        className="p-1",
                    ),
                ]),
                md=7,
            ),
            dbc.Col(
                dbc.Card([
                    dbc.CardHeader("Recent Trades", className="fw-bold"),
                    dbc.CardBody(
                        html.Div(id="table-trades",
                                 style={"overflowY": "auto", "maxHeight": "300px"}),
                        className="p-1",
                    ),
                ]),
                md=5,
            ),
        ], className="mb-3 g-2"),

        # ── Config panel ──
        dbc.Row(
            dbc.Col(
                dbc.Card([
                    dbc.CardHeader(
                        dbc.Button(
                            "⚙ Configuration",
                            id="btn-collapse",
                            color="link",
                            className="text-decoration-none fw-bold p-0",
                        ),
                    ),
                    dbc.Collapse(
                        dbc.CardBody([
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Edge Threshold", className="text-muted small"),
                                    dcc.Slider(
                                        id="slider-edge",
                                        min=0.01, max=0.10, step=0.005,
                                        value=config.EDGE_THRESHOLD,
                                        marks={0.01: "1%", 0.05: "5%", 0.10: "10%"},
                                        tooltip={"placement": "bottom"},
                                    ),
                                ], md=4),
                                dbc.Col([
                                    html.Label("Max Position Size", className="text-muted small"),
                                    dcc.Slider(
                                        id="slider-maxpos",
                                        min=0.02, max=0.15, step=0.01,
                                        value=config.MAX_POSITION_PCT,
                                        marks={0.02: "2%", 0.08: "8%", 0.15: "15%"},
                                        tooltip={"placement": "bottom"},
                                    ),
                                ], md=4),
                                dbc.Col([
                                    html.Label("Daily Loss Limit", className="text-muted small"),
                                    dcc.Slider(
                                        id="slider-dailyloss",
                                        min=0.05, max=0.50, step=0.05,
                                        value=config.DAILY_LOSS_LIMIT,
                                        marks={0.05: "5%", 0.20: "20%", 0.50: "50%"},
                                        tooltip={"placement": "bottom"},
                                    ),
                                ], md=4),
                            ]),
                            dbc.Row(
                                dbc.Col(
                                    dbc.Button("Apply Settings", id="btn-apply", color="primary",
                                               size="sm", className="mt-3"),
                                ),
                            ),
                            html.Div(id="config-feedback", className="mt-2"),
                        ]),
                        id="collapse-config",
                        is_open=False,
                    ),
                ]),
            ),
            className="mb-3",
        ),

        # ── Footer ──
        dbc.Row(
            dbc.Col(
                html.P(
                    "Paper mode uses real Binance prices with simulated trades. "
                    "Live mode requires Polymarket API credentials via environment variables.",
                    className="text-muted text-center small",
                ),
            ),
        ),
    ],
)


# ─────────────────────────────────────────────
# Callbacks
# ─────────────────────────────────────────────

@app.callback(
    [
        Output("stat-status", "children"),
        Output("stat-status", "style"),
        Output("stat-balance", "children"),
        Output("stat-pnl", "children"),
        Output("stat-pnl", "style"),
        Output("stat-winrate", "children"),
        Output("stat-trades", "children"),
        Output("stat-drawdown", "children"),
        Output("price-btc", "children"),
        Output("change-btc", "children"),
        Output("change-btc", "style"),
        Output("price-eth", "children"),
        Output("change-eth", "children"),
        Output("change-eth", "style"),
        Output("bar-daily", "value"),
        Output("bar-daily", "color"),
        Output("bar-drawdown", "value"),
    ],
    Input("interval-fast", "n_intervals"),
)
def update_stats(_):
    s = bot_state.get()

    status_colors = {
        "stopped": "#6c757d",
        "paper": "#0dcaf0",
        "live": "#198754",
        "halted": "#dc3545",
    }
    status_labels = {
        "stopped": "● STOPPED",
        "paper": "● PAPER",
        "live": "● LIVE",
        "halted": "⚠ HALTED",
    }
    color = status_colors.get(s.status, "#6c757d")
    label = status_labels.get(s.status, s.status.upper())

    pnl_color = "#198754" if s.total_pnl >= 0 else "#dc3545"
    pnl_sign = "+" if s.total_pnl >= 0 else ""

    btc_price = f"${s.btc_price:,.2f}" if s.btc_price else "—"
    btc_change = f"{s.btc_change_30s:+.3f}%" if s.btc_price else "—"
    btc_change_color = {"color": "#198754"} if s.btc_change_30s >= 0 else {"color": "#dc3545"}

    eth_price = f"${s.eth_price:,.2f}" if s.eth_price else "—"
    eth_change = f"{s.eth_change_30s:+.3f}%" if s.eth_price else "—"
    eth_change_color = {"color": "#198754"} if s.eth_change_30s >= 0 else {"color": "#dc3545"}

    daily_pct = abs(s.daily_pnl_pct) * 100
    daily_color = "success" if s.daily_pnl >= 0 else "danger"
    drawdown_pct = s.drawdown * 100

    return (
        label,
        {"color": color},
        f"${s.balance:,.2f}",
        f"{pnl_sign}${s.total_pnl:,.2f} ({pnl_sign}{s.total_pnl_pct:.1f}%)",
        {"color": pnl_color},
        f"{s.win_rate:.1f}%",
        f"{s.total_trades:,}",
        f"{drawdown_pct:.1f}%",
        btc_price,
        btc_change,
        btc_change_color,
        eth_price,
        eth_change,
        eth_change_color,
        min(daily_pct, 100),
        daily_color,
        min(drawdown_pct, 100),
    )


@app.callback(
    [Output("chart-pnl", "figure"), Output("table-trades", "children")],
    Input("interval-slow", "n_intervals"),
)
def update_charts(_):
    s = bot_state.get()

    # ── PnL chart ──
    if s.pnl_history:
        xs = [h["ts"] for h in s.pnl_history]
        ys = [h["balance"] for h in s.pnl_history]
    else:
        xs, ys = [], []

    fig = go.Figure()
    if xs:
        fig.add_trace(go.Scatter(
            x=xs,
            y=ys,
            mode="lines",
            line={"color": "#0dcaf0", "width": 2},
            fill="tozeroy",
            fillcolor="rgba(13,202,240,0.08)",
            hovertemplate="$%{y:,.2f}<extra></extra>",
        ))
        fig.add_hline(
            y=s.initial_balance,
            line_dash="dash",
            line_color="rgba(255,255,255,0.2)",
            annotation_text=f"Start ${s.initial_balance:,.0f}",
            annotation_font_color="rgba(255,255,255,0.4)",
        )

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 40, "r": 10, "t": 10, "b": 30},
        xaxis={"showgrid": False, "color": "#6c757d", "tickfont": {"size": 10}},
        yaxis={"showgrid": True, "gridcolor": "rgba(255,255,255,0.05)",
               "color": "#6c757d", "tickprefix": "$"},
        showlegend=False,
    )

    # ── Trades table ──
    recent = list(reversed(s.trades[-20:])) if s.trades else []
    if not recent:
        table = html.P("No trades yet. Start the bot to begin.",
                       className="text-muted text-center mt-4")
    else:
        rows = []
        for t in recent:
            row_color = "rgba(25,135,84,0.15)" if t.win else "rgba(220,53,69,0.15)"
            icon = "✓" if t.win else "✗"
            pnl_text = f"+${t.pnl:.2f}" if t.pnl >= 0 else f"-${abs(t.pnl):.2f}"
            pnl_color = "#198754" if t.pnl >= 0 else "#dc3545"
            ts_short = t.timestamp[11:19] if len(t.timestamp) > 19 else t.timestamp

            rows.append(
                html.Tr([
                    html.Td(icon, style={"color": "#198754" if t.win else "#dc3545", "fontWeight": "bold"}),
                    html.Td(f"{t.symbol} {t.direction}", className="font-monospace small"),
                    html.Td(f"${t.size_usdc:.2f}", className="small text-muted"),
                    html.Td(f"{t.entry_prob:.3f}", className="small text-muted"),
                    html.Td(pnl_text, style={"color": pnl_color}, className="fw-bold small"),
                    html.Td(ts_short, className="small text-muted"),
                ], style={"backgroundColor": row_color})
            )

        table = dbc.Table(
            [
                html.Thead(html.Tr([
                    html.Th(""), html.Th("Market"), html.Th("Size"),
                    html.Th("Entry"), html.Th("PnL"), html.Th("Time"),
                ], className="small text-muted")),
                html.Tbody(rows),
            ],
            size="sm",
            bordered=False,
            dark=True,
            hover=True,
            responsive=True,
            className="mb-0",
        )

    return fig, table


@app.callback(
    Output("ctrl-feedback", "children"),
    [Input("btn-start", "n_clicks"), Input("btn-stop", "n_clicks")],
    [State("switch-paper", "value")],
    prevent_initial_call=True,
)
def handle_controls(start_clicks, stop_clicks, paper_mode):
    ctx = callback_context
    if not ctx.triggered:
        return ""
    btn_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if btn_id == "btn-start":
        if is_running():
            return dbc.Alert("Bot is already running.", color="warning",
                             className="py-1 mb-0 small")
        try:
            start_bot(paper_mode=paper_mode)
            mode_label = "paper" if paper_mode else "live"
            return dbc.Alert(f"Bot started in {mode_label} mode.", color="success",
                             className="py-1 mb-0 small")
        except Exception as e:
            return dbc.Alert(f"Error: {e}", color="danger", className="py-1 mb-0 small")

    elif btn_id == "btn-stop":
        stop_bot()
        return dbc.Alert("Bot stopped.", color="secondary", className="py-1 mb-0 small")

    return ""


@app.callback(
    Output("collapse-config", "is_open"),
    Input("btn-collapse", "n_clicks"),
    State("collapse-config", "is_open"),
    prevent_initial_call=True,
)
def toggle_config(n, is_open):
    return not is_open


@app.callback(
    Output("config-feedback", "children"),
    Input("btn-apply", "n_clicks"),
    [
        State("slider-edge", "value"),
        State("slider-maxpos", "value"),
        State("slider-dailyloss", "value"),
    ],
    prevent_initial_call=True,
)
def apply_config(n, edge, maxpos, dailyloss):
    config.EDGE_THRESHOLD = edge
    config.MAX_POSITION_PCT = maxpos
    config.DAILY_LOSS_LIMIT = dailyloss
    return dbc.Alert(
        f"Applied: edge={edge*100:.1f}% | max pos={maxpos*100:.0f}% | daily limit={dailyloss*100:.0f}%",
        color="success",
        className="py-1 mb-0 small",
    )


# ─────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────
if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=8050)
