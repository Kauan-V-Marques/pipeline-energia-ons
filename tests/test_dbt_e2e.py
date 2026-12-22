"""End-to-end: dbt build (models, analyses and data tests) on synthetic CSVs, then the web report.

Runs the same dbt project as the real pipeline, but on three years of synthetic ONS-like data written to
a temporary folder and a temporary DuckDB file, so it needs no network access.
"""

import os
import subprocess

import duckdb
import pytest
from sintetico import gerar_csvs

from pipeline import contrato, exportar, qualidade, relatorio
from pipeline.__main__ import RAIZ, comando_dbt


def dbt_build(pasta, caminho):
    ambiente = {**os.environ, "ENERGIA_DUCKDB": str(caminho), "DO_NOT_TRACK": "1"}
    resultado = subprocess.run(
        comando_dbt(2022, 2024, pasta_raw=pasta / "raw"),
        cwd=RAIZ / "dbt",
        env=ambiente,
        capture_output=True,
        text=True,
    )
    assert resultado.returncode == 0, resultado.stdout[-4000:]


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("e2e")
    gerar_csvs(pasta / "raw", range(2022, 2025))
    return pasta


@pytest.fixture(scope="module")
def banco(pasta):
    caminho = pasta / "energia.duckdb"
    dbt_build(pasta, caminho)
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


def test_dados_sinteticos_respeitam_o_contrato_bruto(pasta):
    relatorios = contrato.validar_pasta(pasta / "raw", range(2022, 2025))

    contrato.exigir(relatorios)  # does not raise
    assert all(r.cobertura == 1 for r in relatorios)


def test_contratos_dos_marts_viram_restricoes_no_banco(banco):
    restricoes = consulta(
        banco,
        "SELECT table_name, constraint_type FROM duckdb_constraints() WHERE schema_name = 'main_marts'",
    )
    assert ("dim_calendario", "PRIMARY KEY") in restricoes
    assert ("dim_subsistema", "PRIMARY KEY") in restricoes
    assert ("agg_sin_diario", "CHECK") in restricoes
    assert ("fato_carga_horaria", "NOT NULL") in restricoes


def test_carga_incremental_e_idempotente(pasta, banco):
    antes = consulta(banco, "SELECT count(*), sum(carga_mwmed) FROM main_marts.fato_carga_horaria")[0]

    dbt_build(pasta, banco)  # second run: incremental path (only the last days are reprocessed)

    depois = consulta(banco, "SELECT count(*), sum(carga_mwmed) FROM main_marts.fato_carga_horaria")[0]
    assert depois[0] == antes[0]
    assert depois[1] == pytest.approx(antes[1])


def test_relatorio_e_exportacao(banco, pasta, tmp_path):
    resumo = qualidade.resumir(
        banco,
        RAIZ / "dbt" / "target" / "run_results.json",
        contrato.validar_pasta(pasta / "raw", range(2022, 2025)),
    )
    assert [a["completude_pct"] for a in resumo["anos"]] == [100.0, 100.0, 100.0]
    assert resumo["dbt"]["testes"].get("fail", 0) == 0

    destino = relatorio.gerar(banco, tmp_path / "site" / "index.html", resumo)
    html = destino.read_text(encoding="utf-8")
    for trecho in (
        "Sazonalidade, anomalias e previsão",
        "previsão para 2025",
        "Dias mais anômalos",
        "Qualidade dos dados",
        "3/3</strong><span>arquivos do ONS dentro do contrato",
    ):
        assert trecho in html
    assert html.count('class="plotly-graph-div"') == 8

    arquivos = exportar.exportar(banco, tmp_path / "powerbi")
    assert all(a.stat().st_size > 0 for a in arquivos)
