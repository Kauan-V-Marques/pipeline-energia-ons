-- The seasonality indices of each subsystem average to 1 (they are relative to the annual mean)
select id_subsistema, avg(indice_sazonal) as media
from {{ ref('agg_sazonalidade_mensal') }}
group by id_subsistema
having abs(avg(indice_sazonal) - 1) > 0.01
