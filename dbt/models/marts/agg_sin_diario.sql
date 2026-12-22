-- Daily SIN load: energy, mean/peak/minimum load and load factor for every day of the period
select
    c.data,
    c.ano,
    c.mes,
    c.dia_semana,
    c.nome_dia_semana,
    c.tipo_dia,
    c.feriado,
    round(sum(s.carga_mwmed) / 1000, 3) as energia_gwh,
    round(avg(s.carga_mwmed), 1) as carga_media_mwmed,
    round(max(s.carga_mwmed), 1) as carga_maxima_mwmed,
    round(min(s.carga_mwmed), 1) as carga_minima_mwmed,
    -- Load factor: how flat the day is (1 = constant load, low = peaky day)
    round(avg(s.carga_mwmed) / max(s.carga_mwmed), 4) as fator_carga,
    arg_max(s.hora, s.carga_mwmed) as hora_pico
from {{ ref('agg_sin_horario') }} as s
join {{ ref('dim_calendario') }} as c using (data)
group by all
