"""End-to-end: dbt build (models, analyses and data tests) on synthetic CSVs, then the web report.

Runs the same dbt project as the real pipeline, but on three years of synthetic ONS-like data written to
a temporary folder and a temporary DuckDB file, so it needs no network access.
"""

import os
import subprocess

import duckdb
import pytest
from sintetico import gerar_csvs

from pipeline import exportar, relatorio
from pipeline.__main__ import RAIZ, comando_dbt


@pytest.fixture(scope="module")
def banco(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("e2e")
    gerar_csvs(pasta / "raw", range(2022, 2025))
    caminho = pasta / "energia.duckdb"
    ambiente = {**os.environ, "ENERGIA_DUCKDB": str(caminho), "DO_NOT_TRACK": "1"}
    resultado = subprocess.run(
        comando_dbt(2022, 2024, pasta_raw=pasta / "raw"),
        cwd=RAIZ / "dbt",
        env=ambiente,
        capture_output=True,
        text=True,
    )
    assert resultado.returncode == 0, resultado.stdout[-4000:]
    return caminho


def consulta(banco, sql):
    with duckdb.connect(str(banco), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def test_marts_e_analises_sao_criados(banco):
    assert consulta(banco, "SELECT count(*) FROM main_marts.fato_carga_horaria")[0][0] == 1096 * 96
    assert consulta(banco, "SELECT count(*) FROM main_marts.agg_sin_diario")[0][0] == 1096
    assert consulta(banco, "SELECT count(*) FROM main_analises.previsao_carga_diaria")[0][0] == 365


def test_sazonalidade_reflete_o_pico_de_verao(banco):
    indices = dict(
        consulta(
            banco,
            "SELECT mes, indice_sazonal FROM main_analises.agg_sazonalidade_mensal "
            "WHERE id_subsistema = 'SIN'",
        )
    )
    # The synthetic load peaks in February and bottoms out in August (+-5% around the mean)
    assert indices[2] - indices[8] > 0.05
    assert min(indices, key=indices.get) in (7, 8, 9)


def test_efeitos_do_calendario_recuperados(banco):
    efeitos = dict(consulta(banco, "SELECT variavel, efeito_pct FROM main_analises.efeitos_calendario"))
    assert efeitos["domingo"] == pytest.approx(-15, abs=1.5)
    assert efeitos["feriado"] == pytest.approx(-12, abs=2)


def test_previsao_supera_o_ingenuo(banco):
    mape_modelo, mape_ingenuo = consulta(
        banco, "SELECT mape_modelo_pct, mape_ingenuo_pct FROM main_analises.metricas_previsao"
    )[0]
    assert mape_modelo < mape_ingenuo


def test_feriados_aparecem_como_anomalias_explicadas(banco):
    tipos = dict(
        consulta(
            banco,
            "SELECT tipo_desvio, count(*) FROM main_analises.anomalias_carga_diaria "
            "WHERE anomalia GROUP BY ALL",
        )
    )
    assert tipos.get("Feriado ou ponto facultativo", 0) > 0
    # Synthetic data has no strikes or pandemics: (almost) nothing unexplained should be flagged
    assert tipos.get("Queda", 0) + tipos.get("Alta", 0) <= 3


def test_relatorio_e_exportacao(banco, tmp_path):
    destino = relatorio.gerar(banco, tmp_path / "site" / "index.html")
    html = destino.read_text(encoding="utf-8")
    for trecho in ("Sazonalidade, anomalias e previsão", "previsão para 2025", "Dias mais anômalos"):
        assert trecho in html
    assert html.count('class="plotly-graph-div"') == 8

    arquivos = exportar.exportar(banco, tmp_path / "powerbi")
    assert all(a.stat().st_size > 0 for a in arquivos)
