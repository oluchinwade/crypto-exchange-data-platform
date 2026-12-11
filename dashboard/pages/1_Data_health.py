"""Data health: loads, freshness, tests, row-count anomalies, schema changes,
reconciliation and rate freshness."""

import streamlit as st

from dashboard.data import run_results, sql

st.set_page_config(page_title="Data health", layout="wide")
st.title("Data health")

st.subheader("Nightly loads")
loads = sql("""
    select batch_id, status, count(*) as files, sum(rows_loaded) as rows,
           max(loaded_at) as last_loaded_at
    from raw._load_log group by all order by batch_id, status""")
st.dataframe(loads, hide_index=True, width="stretch")
batches = sql("select batch_id, window_start, extracted_through, loaded_at "
              "from raw._batches order by batch_id")
if not batches.empty:
    latest = batches.iloc[-1]
    st.caption(f"Latest extract {latest.batch_id} covers data up to "
               f"{latest.extracted_through:%d %b %Y %H:%M} UTC.")

st.subheader("Row counts and anomalies")
st.caption("Each incremental load is compared with the average of previous incremental "
           "loads of the same table. A change of more than 50% is flagged. The first load "
           "of a table is a full initial load and is not compared.")
counts = sql("""
    with loads as (
        select raw_table, batch_id, sum(rows_loaded) as rows
        from raw._load_log where status in ('loaded', 'reloaded') and raw_table like 'oltp__%'
        group by all
    ),
    ranked as (
        select *, row_number() over (partition by raw_table order by batch_id) as n,
               avg(rows) over (partition by raw_table order by batch_id
                               rows between unbounded preceding and 1 preceding) as prior_avg
        from loads
    )
    select raw_table, batch_id, rows,
           case when n = 1 then 'initial load'
                when n = 2 then 'not enough history'
                when abs(rows - prior_avg) > 0.5 * prior_avg then 'ANOMALY'
                else 'ok' end as check_result
    from ranked order by raw_table, batch_id""")
st.dataframe(counts, hide_index=True, width="stretch")

st.subheader("dbt tests by tier")
results = run_results()
if results.empty:
    st.info("No dbt run results yet. Run `make build`.")
else:
    summary = results.pivot_table(index="tier", columns="status", values="test",
                                  aggfunc="count", fill_value=0)
    st.dataframe(summary, width="stretch")
    problems = results[results.status.isin(["fail", "warn", "error"])]
    if not problems.empty:
        st.dataframe(problems, hide_index=True, width="stretch")

st.subheader("Source schema changes")
st.dataframe(sql("select detected_at, version, script, severity, summary "
                 "from ops.schema_change_alerts order by detected_at desc"),
             hide_index=True, width="stretch")
st.dataframe(sql("select batch_id, raw_table, column_name, change_type, detail "
                 "from raw._schema_changes order by detected_at desc"),
             hide_index=True, width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Reconciliation")
    balances = sql("select count(*) as balances, count(*) filter (where not is_reconciled) "
                   "as breaks from marts.rpt_balance_reconciliation")
    st.metric("Balances reconciled to the ledger",
              f"{int(balances.balances[0]) - int(balances.breaks[0]):,} / "
              f"{int(balances.balances[0]):,}")
    st.dataframe(sql("select reference_type, reconciliation_status, count(*) as movements "
                     "from marts.rpt_ledger_to_source_reconciliation group by all order by 1"),
                 hide_index=True)
    st.dataframe(sql("select * from marts.rpt_source_reconciliation"), hide_index=True)
    st.dataframe(sql("select reconciliation_status, count(*) as deposits "
                     "from marts.rpt_settlement_reconciliation group by 1 order by 2 desc"),
                 hide_index=True)
with right:
    st.subheader("Rate freshness behind GBP conversions")
    fresh = sql("""select activity_date, rate_freshness_bucket, sum(conversions) as conversions
                   from marts.rpt_conversion_freshness where rate_type <> 'none'
                   group by all order by 1""")
    if not fresh.empty:
        st.bar_chart(fresh, x="activity_date", y="conversions", color="rate_freshness_bucket")
