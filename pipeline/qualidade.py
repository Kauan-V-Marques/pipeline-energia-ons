"""Data quality summary of a pipeline run: raw-layer contract, dbt test results and per-year completeness.

Written to ``site/qualidade.json`` (machine-readable, published next to the report) and rendered as the
"Qualidade dos dados" section of the web report, so anyone can see how trustworthy the numbers are.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

from pipeline.contrato import Relatorio


def resultados_dbt(caminho: Path) -> dict[str, Any]:
    """Summary of dbt's ``target/run_results.json``: status count per resource type and failing nodes."""
    if not caminho.is_file():
        return {}
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    contagem: Counter[str] = Counter()
    problemas = []
    for resultado in dados.get("results", []):
        tipo = resultado["unique_id"].split(".")[0]
        status = resultado["status"]
        contagem[f"{tipo}:{status}"] += 1
        if status in ("fail", "warn", "error"):
            problemas.append(
                {"no": resultado["unique_id"], "status": status, "falhas": resultado.get("failures")}
            )
    testes = {s.split(":")[1]: n for s, n in contagem.items() if s.startswith("test:")}
    modelos = sum(n for s, n in contagem.items() if s.startswith("model:"))
    return {
        "gerado_em": dados.get("metadata", {}).get("generated_at"),
        "duracao_s": round(float(dados.get("elapsed_time", 0)), 1),
        "modelos": modelos,
        "testes": testes,
        "problemas": problemas,
    }


def _duplicadas_na_origem(conn) -> dict[int, int]:
    """Duplicated hours per year in the source files (the staging view reads the raw CSV files)."""
    try:
        linhas = conn.execute(
            "SELECT year(data), sum(duplicado_na_origem::int) "
            "FROM main_staging.stg_carga_horaria GROUP BY ALL"
        ).fetchall()
    except duckdb.Error:  # raw files not reachable from here (e.g. relative path): leave it out
        return {}
    return {ano: int(n) for ano, n in linhas}


def completude_por_ano(conn) -> list[dict[str, Any]]:
    """Rows, expected rows, estimated hours and source duplicates per year."""
    duplicadas = _duplicadas_na_origem(conn)
    linhas = conn.execute(
        """
        WITH fato AS (
            SELECT year(data) AS ano, count(*) AS linhas, count(DISTINCT data) * 96 AS esperadas,
                   sum(imputado::int) AS imputadas, min(carga_mwmed) AS minima, max(carga_mwmed) AS maxima
            FROM main_marts.fato_carga_horaria GROUP BY ALL
        )
        SELECT ano, linhas, esperadas, imputadas, minima, maxima FROM fato ORDER BY ano
        """
    ).fetchall()
    return [
        {
            "ano": ano,
            "linhas": linhas,
            "linhas_esperadas": esperadas,
            "completude_pct": round(100 * linhas / esperadas, 3),
            "horas_estimadas": int(imputadas),
            "horas_duplicadas_na_origem": duplicadas.get(ano),
            "carga_minima_mwmed": round(minima, 1),
            "carga_maxima_mwmed": round(maxima, 1),
        }
        for ano, linhas, esperadas, imputadas, minima, maxima in linhas
    ]


def resumir(banco: Path, run_results: Path, contrato: list[Relatorio] | None = None) -> dict[str, Any]:
    with duckdb.connect(str(banco), read_only=True) as conn:
        anos = completude_por_ano(conn)
    resumo: dict[str, Any] = {"dbt": resultados_dbt(run_results), "anos": anos}
    if contrato is not None:
        resumo["contrato_bruto"] = [
            {
                "arquivo": r.arquivo,
                "valido": r.valido,
                "linhas": r.linhas,
                "valores_vazios": r.valores_vazios,
                "cobertura_pct": round(100 * r.cobertura, 3),
                "violacoes": r.violacoes,
            }
            for r in contrato
        ]
    return resumo


def salvar(resumo: dict[str, Any], destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(resumo, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return destino
