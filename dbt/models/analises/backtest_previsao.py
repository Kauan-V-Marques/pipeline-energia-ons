"""Backtest of the daily forecast: trained on every year before the last one, scored on the last year."""

import pandas as pd

from pipeline import previsao


def model(dbt, session):
    dbt.config(materialized="table")
    diario = dbt.ref("agg_sin_diario").df().sort_values("data")
    datas = [d.date() if hasattr(d, "date") else d for d in diario["data"]]
    ano_teste = max(d.year for d in datas)
    linhas = previsao.backtest(datas, diario["energia_gwh"].tolist(), ano_teste)
    tabela = pd.DataFrame(linhas)
    tabela["data"] = pd.to_datetime(tabela["data"]).dt.date
    return tabela
