"""Calendar effects learned by the forecast model: % change in daily energy for each dummy variable."""

import pandas as pd

from pipeline import previsao


def model(dbt, session):
    dbt.config(materialized="table")
    diario = dbt.ref("agg_sin_diario").df().sort_values("data")
    datas = [d.date() if hasattr(d, "date") else d for d in diario["data"]]
    modelo = previsao.ajustar(datas, diario["energia_gwh"].tolist())
    efeitos = [{"variavel": nome, "efeito_pct": valor} for nome, valor in modelo.efeitos_pct().items()]
    efeitos.append({"variavel": "crescimento_anual", "efeito_pct": modelo.crescimento_anual_pct()})
    return pd.DataFrame(efeitos)
