-- The forecast model must beat the seasonal naive baseline in the backtest, otherwise it is not worth having
select *
from {{ ref('metricas_previsao') }}
where ganho_sobre_ingenuo_pct < {{ var('ganho_minimo_previsao_pct') }}
