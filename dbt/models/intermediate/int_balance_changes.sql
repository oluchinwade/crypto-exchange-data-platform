{{ config(materialized='view') }}
-- Compares each balance row's delivery with the previous night's. A row whose hash changed
-- but whose updated_at is still before this extract's window started was changed without
-- its timestamp being bumped: the application bug that makes incremental extraction unsafe
-- for this table, and the reason it is extracted in full every night.
with deliveries as (
    select
        s.*,
        cast(b.window_start as timestamp) as window_start,
        lag(row_hash) over (partition by balance_snapshot_id order by _batch_id) as previous_hash
    from {{ ref('stg_oltp__balance_snapshots') }} as s
    inner join {{ source('oltp', 'batches') }} as b on b.batch_id = s._batch_id
)

select
    balance_snapshot_id,
    _batch_id,
    previous_hash is null as is_new_balance,
    previous_hash is not null and row_hash <> previous_hash as is_changed,
    previous_hash is not null and row_hash <> previous_hash
    and updated_at < window_start as is_updated_at_not_bumped
from deliveries
