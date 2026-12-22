-- Reconciliation: the daily mart adds up to the same energy as the hourly fact table (per year)
with diario as (
    select ano, sum(energia_gwh) as gwh from {{ ref('agg_sin_diario') }} group by ano
),
horario as (
    select year(data) as ano, sum(carga_mwmed) / 1000 as gwh from {{ ref('fato_carga_horaria') }} group by all
)
select d.ano, d.gwh as diario, h.gwh as horario
from diario as d
join horario as h using (ano)
where abs(d.gwh - h.gwh) > 1
