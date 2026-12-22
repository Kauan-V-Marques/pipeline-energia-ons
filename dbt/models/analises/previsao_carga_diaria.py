"""Daily SIN energy forecast for the next year, with a 95% interval, fitted on the whole history."""

import pandas as pd

from pipeline import previsao


def model(dbt, session):
    dbt.config(materialized="table")
    diario = dbt.ref("agg_sin_diario").df().sort_values("data")
    datas = [d.date() if hasattr(d, "date") else d for d in diario["data"]]
    horizonte = int(dbt.config.get("horizonte_dias") or 365)
    tabela = pd.DataFrame(previsao.previsao_futura(datas, diario["energia_gwh"].tolist(), horizonte))
    tabela["data"] = pd.to_datetime(tabela["data"]).dt.date
    return tabela
