"""Exchange overview. Every number on this page comes from the semantic layer."""

from datetime import date

import altair as alt
import streamlit as st

from dashboard.data import metric_frame

st.set_page_config(page_title="Exchange overview", layout="wide")
st.title("Exchange overview")
st.caption("Every figure comes from the dbt semantic layer, the same definitions the "
           "notebook and the AI agent use.")

KPIS = ("trading_volume_gbp", "trades", "active_traders", "average_trade_size_gbp",
        "fee_revenue_gbp", "deposits_gbp", "withdrawals_gbp", "net_flows_gbp")
LABELS = {"trading_volume_gbp": "Trading volume", "trades": "Trades",
          "active_traders": "Active traders", "average_trade_size_gbp": "Average trade size",
          "fee_revenue_gbp": "Fee revenue", "deposits_gbp": "Deposits",
          "withdrawals_gbp": "Withdrawals", "net_flows_gbp": "Net flows"}
MONEY = {"trading_volume_gbp", "average_trade_size_gbp", "fee_revenue_gbp", "deposits_gbp",
         "withdrawals_gbp", "net_flows_gbp"}

monthly = metric_frame(KPIS, ("metric_time__month",))
# Internal accounts were set up before launch; show only months with customer activity.
monthly = monthly.dropna(subset=["trading_volume_gbp"]).reset_index(drop=True)
months = monthly["metric_time__month"].dt.date.tolist()
month = st.selectbox("Month", months[::-1], format_func=lambda d: d.strftime("%B %Y"))
idx = months.index(month)
row = monthly.iloc[idx]
prev = monthly.iloc[idx - 1] if idx > 0 else None

cols = st.columns(4)
for i, k in enumerate(KPIS):
    value = row[k]
    delta = None
    if prev is not None and prev[k]:
        delta = f"{(value - prev[k]) / abs(prev[k]):+.1%} vs previous month"
    shown = f"£{value:,.0f}" if k in MONEY else f"{value:,.0f}"
    cols[i % 4].metric(LABELS[k], shown, delta)

st.subheader("Daily trading volume by asset")
daily = metric_frame(("trading_volume_gbp",), ("metric_time__day", "trade__base_asset"),
                     start=date(2026, 9, 1))
st.altair_chart(
    alt.Chart(daily).mark_area().encode(
        x=alt.X("metric_time__day:T", title=None),
        y=alt.Y("trading_volume_gbp:Q", title="GBP", stack=True),
        color=alt.Color("trade__base_asset:N", title="Asset")),
    width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Net flows by month")
    flows = metric_frame(("deposits_gbp", "withdrawals_gbp", "net_flows_gbp"),
                         ("metric_time__month",))
    st.bar_chart(flows.set_index("metric_time__month")[["deposits_gbp", "withdrawals_gbp"]])
with right:
    st.subheader("Volume and traders by region")
    region = metric_frame(("trading_volume_gbp", "active_traders", "average_trade_size_gbp"),
                          ("customer__region",))
    st.dataframe(region, hide_index=True, width="stretch")
