import math
import random
from datetime import date, timedelta

import numpy as np
import pytest

from pipeline import previsao


def serie_sintetica(inicio=date(2019, 1, 1), anos=4, ruido=0.01, semente=1):
    """Daily energy with known effects: +3%/year, Sunday -15%, holiday -12%."""
    aleatorio = random.Random(semente)
    datas = [inicio + timedelta(days=i) for i in range(int(anos * 365.25))]
    tipos = previsao.tipos_de_dia(datas)
    energias = []
    for d in datas:
        t = (d - inicio).days / 365.25
        valor = 1500 * 1.03**t * (1 + 0.05 * math.cos(2 * math.pi * d.timetuple().tm_yday / 365.25))
        valor *= 0.85 if d.isoweekday() == 7 else 1.0
        valor *= 0.88 if tipos[d] == "feriado" else 1.0
        energias.append(valor * aleatorio.gauss(1, ruido))
    return datas, energias


def test_matriz_tem_uma_coluna_por_variavel():
    datas = [date(2024, 1, 1), date(2024, 12, 25), date(2020, 4, 1)]

    x = previsao.matriz(datas, origem=date(2020, 1, 1))

    nomes = previsao.nomes_variaveis()
    assert x.shape == (3, len(nomes))
    assert x[1, nomes.index("feriado")] == 1  # Christmas
    assert x[1, nomes.index("fim_de_ano")] == 1
    assert x[2, nomes.index("pandemia")] == 1
    assert x[0, nomes.index("intercepto")] == 1


def test_tipos_de_dia_do_calendario():
    # Tiradentes is a holiday, Corpus Christi (2026-06-04) an optional day off
    tipos = previsao.tipos_de_dia([date(2026, 4, 21), date(2026, 6, 4), date(2026, 6, 5)])

    assert tipos[date(2026, 4, 21)] == "feriado"
    assert tipos[date(2026, 6, 4)] == "ponto facultativo"
    assert tipos[date(2026, 6, 5)] == ""


def test_ajuste_recupera_os_efeitos_conhecidos():
    datas, energias = serie_sintetica()

    modelo = previsao.ajustar(datas, energias)

    efeitos = modelo.efeitos_pct()
    assert efeitos["domingo"] == pytest.approx(-15, abs=1)
    assert efeitos["feriado"] == pytest.approx(-12, abs=1.5)
    assert efeitos["terça"] == pytest.approx(0, abs=1)
    assert modelo.crescimento_anual_pct() == pytest.approx(3, abs=0.5)
    assert modelo.sigma == pytest.approx(0.01, abs=0.003)


def test_backtest_supera_o_ingenuo_e_o_intervalo_cobre_o_real():
    datas, energias = serie_sintetica()
    ano_teste = datas[-1].year

    linhas = previsao.backtest(datas, energias, ano_teste)

    assert {linha["data"].year for linha in linhas} == {ano_teste}
    real = [linha["energia_real_gwh"] for linha in linhas]
    mape_modelo = previsao.mape(real, [linha["energia_prevista_gwh"] for linha in linhas])
    mape_ingenuo = previsao.mape(real, [linha["energia_ingenua_gwh"] for linha in linhas])
    assert mape_modelo < mape_ingenuo / 2
    dentro = [
        lin["limite_inferior_gwh"] <= lin["energia_real_gwh"] <= lin["limite_superior_gwh"] for lin in linhas
    ]
    cobertura = np.mean(dentro)
    assert cobertura > 0.9


def test_backtest_sem_dados_do_ano_de_teste():
    datas, energias = serie_sintetica()

    with pytest.raises(ValueError, match="não há dados de 2030"):
        previsao.backtest(datas, energias, 2030)


def test_previsao_futura_cobre_o_horizonte_com_intervalo_ordenado():
    datas, energias = serie_sintetica()

    linhas = previsao.previsao_futura(datas, energias, horizonte_dias=30)

    assert len(linhas) == 30
    assert linhas[0]["data"] == datas[-1] + timedelta(days=1)
    assert all(
        0 < linha["limite_inferior_gwh"] <= linha["energia_prevista_gwh"] <= linha["limite_superior_gwh"]
        for linha in linhas
    )


def test_previsao_futura_marca_os_feriados():
    datas, energias = serie_sintetica(inicio=date(2020, 1, 1), anos=3)  # ends on 2022-12-31

    linhas = {linha["data"]: linha for linha in previsao.previsao_futura(datas, energias, horizonte_dias=10)}

    assert linhas[date(2023, 1, 1)]["tipo_feriado"] == "feriado"
    assert linhas[date(2023, 1, 3)]["tipo_feriado"] is None


@pytest.mark.parametrize(
    ("datas", "energias", "mensagem"),
    [
        ([date(2024, 1, 1)] * 3, [1.0, 2.0], "tamanhos diferentes"),
        ([date(2024, 1, 1) + timedelta(days=i) for i in range(100)], [1.0] * 100, "pelo menos 2 anos"),
        ([date(2020, 1, 1) + timedelta(days=i) for i in range(800)], [1.0] * 799 + [-1.0], "positivos"),
    ],
)
def test_ajuste_recusa_entradas_invalidas(datas, energias, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        previsao.ajustar(datas, energias)


def test_horizonte_invalido():
    datas, energias = serie_sintetica()

    with pytest.raises(ValueError, match="horizonte_dias"):
        previsao.previsao_futura(datas, energias, horizonte_dias=0)


def test_mape():
    assert previsao.mape([100, 200], [110, 180]) == pytest.approx(10)
    with pytest.raises(ValueError):
        previsao.mape([], [])
