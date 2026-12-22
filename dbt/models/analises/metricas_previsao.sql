-- Backtest metrics of the daily forecast: the model against the seasonal naive baseline
-- (same weekday one year earlier, the usual "do nothing smart" benchmark)

with erros as (
    select
        abs(energia_prevista_gwh / energia_real_gwh - 1) as erro_modelo,
        abs(energia_ingenua_gwh / energia_real_gwh - 1) as erro_ingenuo,
        energia_prevista_gwh - energia_real_gwh as diferenca_modelo,
        energia_real_gwh between limite_inferior_gwh and limite_superior_gwh as dentro_do_intervalo
    from {{ ref('backtest_previsao') }}
)

select
    count(*) as dias,
    round(100 * avg(erro_modelo), 2) as mape_modelo_pct,
    round(100 * avg(erro_ingenuo), 2) as mape_ingenuo_pct,
    round(100 * (1 - avg(erro_modelo) / avg(erro_ingenuo)), 1) as ganho_sobre_ingenuo_pct,
    round(sqrt(avg(diferenca_modelo * diferenca_modelo)), 2) as rmse_modelo_gwh,
    round(avg(diferenca_modelo), 2) as vies_modelo_gwh,
    round(100 * avg(dentro_do_intervalo::int), 1) as cobertura_intervalo_pct
from erros
