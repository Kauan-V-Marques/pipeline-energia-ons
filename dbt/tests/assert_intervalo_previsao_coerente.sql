-- Every forecast lies inside its own interval, and the interval is positive
select *
from {{ ref('previsao_carga_diaria') }}
where not (0 < limite_inferior_gwh and limite_inferior_gwh <= energia_prevista_gwh
           and energia_prevista_gwh <= limite_superior_gwh)
