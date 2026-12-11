{#
  Convert an amount in any currency to GBP, as of the moment it happened, and record how
  fresh the rate was.

  * The rate is the latest one observed at or before the transaction (an as-of join).
    A rate observed afterwards is never used: that would be looking into the future.
  * Crypto goes through two rates (USD price, then GBP per USD). The older of the two
    observations decides the freshness, because the conversion is only as fresh as its
    stalest input.
  * Freshness buckets come from the rate_freshness_buckets seed, not from code.

  Adds: gbp_per_unit, amount_gbp, rate_observed_at, rate_age_minutes, rate_type,
  rate_freshness_bucket.
#}
{% macro with_gbp_conversion(relation, amount_col, currency_col, at_col) -%}
with _base as (
    select *, {{ at_col }} as _conv_at, {{ currency_col }} as _conv_ccy from {{ relation }}
),
_usd as (
    select observed_at, rate from {{ ref('stg_market__fx_rates') }} where quote_currency = 'USD'
),
_eur as (
    select observed_at, rate from {{ ref('stg_market__fx_rates') }} where quote_currency = 'EUR'
),
_px as (
    select asset_code, observed_at, close_price from {{ ref('stg_market__prices') }}
),
_joined as (
    select
        _base.*,
        _usd.observed_at as _usd_at, _usd.rate as _gbp_usd,
        _eur.observed_at as _eur_at, _eur.rate as _gbp_eur,
        _px.observed_at as _px_at, _px.close_price as _px_usd
    from _base
    asof left join _usd on _base._conv_at >= _usd.observed_at
    asof left join _eur on _base._conv_at >= _eur.observed_at
    asof left join _px on _base._conv_ccy = _px.asset_code and _base._conv_at >= _px.observed_at
),
_rated as (
    select
        *,
        -- DuckDB returns DOUBLE from a decimal division, so the rate is cast back to an
        -- exact DECIMAL(38, 12). Ledgers are reconciled in native currency, never in GBP.
        cast(case _conv_ccy
            when 'GBP' then 1
            when 'USD' then 1 / _gbp_usd
            when 'EUR' then 1 / _gbp_eur
            else _px_usd / _gbp_usd
        end as decimal(38, 12)) as gbp_per_unit,
        case _conv_ccy
            when 'GBP' then _conv_at
            when 'USD' then _usd_at
            when 'EUR' then _eur_at
            else least(_px_at, _usd_at)
        end as rate_observed_at,
        case
            when _conv_ccy = 'GBP' then 'none'
            when _conv_ccy in ('USD', 'EUR') then 'fx_rate'
            when _px_at <= _usd_at then 'crypto_price'
            else 'fx_rate'
        end as rate_type
    from _joined
)
select
    _rated.* exclude (_conv_at, _conv_ccy, _usd_at, _gbp_usd, _eur_at, _gbp_eur, _px_at, _px_usd),
    cast(round(_rated.{{ amount_col }} * _rated.gbp_per_unit, 2) as decimal(38, 2)) as amount_gbp,
    date_diff('minute', _rated.rate_observed_at, _rated.{{ at_col }}) as rate_age_minutes,
    case
        when _rated.rate_type = 'none' then 'present'
        when _rated.rate_observed_at is null then 'no_rate'
        else _buckets.freshness_bucket
    end as rate_freshness_bucket
from _rated
left join {{ ref('rate_freshness_buckets') }} as _buckets
    on _buckets.rate_type = _rated.rate_type
    and date_diff('minute', _rated.rate_observed_at, _rated.{{ at_col }}) >= _buckets.min_age_minutes
    and (
        _buckets.max_age_minutes is null
        or date_diff('minute', _rated.rate_observed_at, _rated.{{ at_col }}) < _buckets.max_age_minutes
    )
{%- endmacro %}
