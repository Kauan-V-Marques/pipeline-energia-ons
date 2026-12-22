-- Fact table: one row per subsystem and hour.
-- Incremental: the first run (or --full-refresh) loads everything; later runs only reprocess the last
-- `dias_reprocessamento` days, because the ONS keeps revising the current year's file. Years that fall
-- outside the configured range are removed after each run.
{{
    config(
        materialized='incremental',
        unique_key=['id_subsistema', 'data_hora'],
        incremental_strategy='delete+insert',
        on_schema_change='fail',
        post_hook="delete from {{ this }} where year(data) not between {{ var('ano_inicio') }} and {{ var('ano_fim') }}"
    )
}}

select
    data,
    hora,
    data_hora,
    id_subsistema,
    carga_mwmed,
    imputado
from {{ ref('stg_carga_horaria') }}
{% if is_incremental() %}
where data_hora > (select max(data_hora) from {{ this }}) - interval {{ var('dias_reprocessamento') }} day
    -- a range extended backwards (smaller ano_inicio) must load the new early years too
    or data < (select min(data) from {{ this }})
{% endif %}
