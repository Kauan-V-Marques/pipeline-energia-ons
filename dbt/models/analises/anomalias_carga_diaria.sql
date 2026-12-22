-- Anomaly detection on the daily SIN energy.
--
-- 1. Expected energy: median of the same weekday over the previous N weeks (holidays and optional days
--    off are excluded from the baseline, so Carnival doesn't pull the next Mondays down).
-- 2. Deviation: actual / expected - 1.
-- 3. z-score of the deviation against the trailing year of ordinary days (at least ~6 months of history,
--    so the first weeks of the period don't get a z-score from a handful of points). |z| above the limit
--    is an anomaly.
-- Holidays are flagged too, but marked as explained: a holiday is expected to be low.

{% set semanas = var('semanas_linha_base') %}

with diario as (
    select
        data,
        ano,
        mes,
        dia_semana,
        tipo_dia,
        feriado,
        energia_gwh,
        tipo_dia in ('Dia útil', 'Fim de semana') as dia_comum
    from {{ ref('agg_sin_diario') }}
),

linha_base as (
    select
        *,
        median(energia_gwh) filter (where dia_comum) over (
            partition by dia_semana order by data rows between {{ semanas }} preceding and 1 preceding
        ) as energia_esperada_gwh,
        count(energia_gwh) filter (where dia_comum) over (
            partition by dia_semana order by data rows between {{ semanas }} preceding and 1 preceding
        ) as semanas_na_base
    from diario
),

desvios as (
    select
        *,
        case when semanas_na_base >= {{ semanas // 2 }} then energia_gwh / energia_esperada_gwh - 1 end
            as desvio
    from linha_base
),

escores as (
    select
        *,
        avg(desvio) filter (where dia_comum) over ultimo_ano as desvio_medio,
        stddev_samp(desvio) filter (where dia_comum) over ultimo_ano as desvio_padrao,
        count(desvio) filter (where dia_comum) over ultimo_ano as dias_no_historico
    from desvios
    window ultimo_ano as (order by data rows between 364 preceding and 1 preceding)
),

final as (
    select
        *,
        case when dias_no_historico >= 180 then (desvio - desvio_medio) / nullif(desvio_padrao, 0) end as z
    from escores
)

select
    data,
    ano,
    mes,
    dia_semana,
    tipo_dia,
    feriado,
    energia_gwh,
    round(energia_esperada_gwh, 3) as energia_esperada_gwh,
    round(100 * desvio, 2) as desvio_pct,
    round(z, 2) as escore_z,
    coalesce(abs(z) > {{ var('limite_z_anomalia') }}, false) as anomalia,
    case
        when desvio is null then null
        when not dia_comum then 'Feriado ou ponto facultativo'
        when desvio < 0 then 'Queda'
        else 'Alta'
    end as tipo_desvio
from final
