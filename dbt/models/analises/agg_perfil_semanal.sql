-- Weekly profile of the SIN: energy of each weekday relative to the mean of its year.
-- Holidays and optional days off are left out so they don't drag their weekday down.

with dias as (
    select ano, dia_semana, nome_dia_semana, energia_gwh
    from {{ ref('agg_sin_diario') }}
    where tipo_dia in ('Dia útil', 'Fim de semana')
),

indices as (
    select
        ano,
        dia_semana,
        nome_dia_semana,
        avg(energia_gwh) as energia_media_gwh
    from dias
    group by all
)

select
    ano,
    dia_semana,
    nome_dia_semana,
    round(energia_media_gwh, 1) as energia_media_gwh,
    round(energia_media_gwh / avg(energia_media_gwh) over (partition by ano), 4) as indice_dia_semana
from indices
