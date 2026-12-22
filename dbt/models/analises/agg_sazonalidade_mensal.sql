-- Monthly seasonality index per subsystem and for the whole SIN.
-- index = mean load of the month / mean load of its year; averaged over the years of the period.
-- 1.05 means that month runs 5% above the annual average.

with mensal as (
    select ano, mes, id_subsistema, carga_media_mwmed
    from {{ ref('agg_carga_mensal') }}
    union all
    select ano, mes, 'SIN' as id_subsistema, avg(carga_mwmed) as carga_media_mwmed
    from {{ ref('agg_sin_horario') }}
    group by all
),

-- Only complete years enter the index, otherwise a partial year would skew its months
anos_completos as (
    select ano, id_subsistema
    from mensal
    group by all
    having count(*) = 12
),

indices as (
    select
        m.id_subsistema,
        m.ano,
        m.mes,
        m.carga_media_mwmed / avg(m.carga_media_mwmed) over (partition by m.id_subsistema, m.ano) as indice
    from mensal as m
    join anos_completos using (ano, id_subsistema)
)

select
    id_subsistema,
    mes,
    ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'][mes] as nome_mes,
    round(avg(indice), 4) as indice_sazonal,
    round(min(indice), 4) as indice_minimo,
    round(max(indice), 4) as indice_maximo,
    round(stddev_samp(indice), 4) as desvio_padrao,
    count(*) as anos
from indices
group by all
