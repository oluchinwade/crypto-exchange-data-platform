"""Builds notebooks/churn_model.ipynb (run once, then execute the notebook to refresh outputs)."""
from pathlib import Path

import nbformat as nbf

nb = nbf.v4.new_notebook()
md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
nb.cells = [
md("""# Churn model on point-in-time features

This notebook shows that the `ml` layer is ready to use: it trains a simple churn model on
`ml.ml_churn_training` and scores current customers from `ml.ml_customer_features_latest`.

What makes the data trustworthy:

* **Point in time.** Every feature for `as_of_date` D uses only activity strictly before D.
  A dbt test (`assert_no_feature_leakage`) fails the build if any feature used a later event.
* **Complete labels.** A customer is labelled churned if they traded in the 30 days before D
  and made no settled trade in the 14 days from D. Labels are only produced when the whole
  14-day window is inside the data (`assert_labels_have_complete_windows`).
* **One definition.** Training and scoring read the same feature model, so they cannot drift.
* **No personal data.** Customers are identified only by a pseudonymised `customer_key`.

The point is the data, not the model: a logistic regression is enough to show the features
carry signal."""),
code("""import os
import sys
from pathlib import Path

# Find the repository root (the folder with pyproject.toml), wherever Jupyter started.
ROOT = Path(os.environ.get("PLATFORM_ROOT", Path.cwd())).resolve()
while not (ROOT / "pyproject.toml").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import duckdb
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from common.settings import warehouse_path

con = duckdb.connect(str(warehouse_path()), read_only=True)
training = con.execute("select * from ml.ml_churn_training").df()
print(f"{len(training):,} labelled customer-weeks, churn rate {training.is_churned.mean():.1%}")
training.head()"""),
md("""## Split by time, not at random

A random split would put a customer's later weeks in training and earlier weeks in test,
which leaks the future. Training uses as-of dates before 1 November; testing uses the rest."""),
code("""NUMERIC = ["days_since_signup", "trades_7d", "trades_30d", "volume_gbp_7d", "volume_gbp_30d",
           "deposits_gbp_30d", "withdrawals_gbp_30d", "days_since_last_trade"]
CATEGORICAL = ["region", "signup_channel", "age_band_at_signup"]

def prepare(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df[NUMERIC] = df[NUMERIC].astype(float)
    df["days_since_last_trade"] = df["days_since_last_trade"].fillna(999)
    return df

data = prepare(training)
cutoff = pd.Timestamp("2026-11-01")
train = data[pd.to_datetime(data.as_of_date) < cutoff]
test = data[pd.to_datetime(data.as_of_date) >= cutoff]
print(f"train: {len(train):,} rows up to {train.as_of_date.max()}")
print(f"test:  {len(test):,} rows from {test.as_of_date.min()}")"""),
code("""model = Pipeline([
    ("features", ColumnTransformer([
        ("numeric", StandardScaler(), NUMERIC),
        ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
    ])),
    ("classifier", LogisticRegression(max_iter=1000, class_weight="balanced")),
])
model.fit(train[NUMERIC + CATEGORICAL], train.is_churned)
scores = model.predict_proba(test[NUMERIC + CATEGORICAL])[:, 1]
print(f"Test ROC AUC: {roc_auc_score(test.is_churned, scores):.3f}")
print(classification_report(test.is_churned, scores > 0.5, digits=3))"""),
code("""names = model.named_steps["features"].get_feature_names_out()
coefs = model.named_steps["classifier"].coef_[0]
pd.DataFrame({"feature": names, "coefficient": coefs}).sort_values("coefficient")"""),
md("""## Score current customers

Scoring uses `ml.ml_customer_features_latest`: the same feature definitions, as of the latest
date. Only customers who traded in the last 30 days are scored, matching the label population."""),
code("""latest = prepare(con.execute(
    "select * from ml.ml_customer_features_latest where trades_30d > 0").df())
latest["churn_risk"] = model.predict_proba(latest[NUMERIC + CATEGORICAL])[:, 1]
print(f"Scored {len(latest):,} active customers as of {latest.as_of_date.max()}")
latest[["customer_key", "trades_30d", "days_since_last_trade", "churn_risk"]] \\
    .sort_values("churn_risk", ascending=False).head(10)"""),
md("""## The same numbers as the dashboard

Business metrics come from the semantic layer, not from SQL written in the notebook, so the
figure below matches the dashboard and the agent exactly."""),
code("""from datetime import date
from semantic.client import SemanticLayer

result = SemanticLayer().query(["trading_volume_gbp", "active_traders"], ["metric_time__month"],
                               order_by=["metric_time__month"])
pd.DataFrame(result.rows, columns=result.columns)"""),
]
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nbf.write(nb, str(Path(__file__).resolve().parent.parent / "notebooks" / "churn_model.ipynb"))
