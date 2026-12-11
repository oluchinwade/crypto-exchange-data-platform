"""Every question the agent answered, and how it scores on the eval set by category."""

import streamlit as st

from dashboard.data import ops_sql

st.set_page_config(page_title="Agent runs", layout="wide")
st.title("AI agent")

st.subheader("Eval accuracy by category")
evals = ops_sql("""
    select run_id, run_at, model, category, count(*) as questions,
           avg(cast(passed as integer)) as accuracy
    from ops.agent_eval_results group by all order by run_at desc, category""")
if evals.empty:
    st.info("No eval runs yet. Run `make evals` (needs ANTHROPIC_API_KEY).")
else:
    st.dataframe(evals, hide_index=True, width="stretch")

st.subheader("Recent questions")
runs = ops_sql("""select started_at, question, status, answer, metrics_used, latency_ms, model
              from ops.agent_runs order by started_at desc limit 200""")
if runs.empty:
    st.info("The agent has not answered any questions yet.")
else:
    st.dataframe(runs, hide_index=True, width="stretch")
