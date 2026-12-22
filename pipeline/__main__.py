"""Roda o pipeline inteiro: python -m pipeline [--inicio 2016 --fim 2025]

1. extrai os CSV do ONS e valida o contrato dos dados brutos
2. gera o calendário de feriados (seed do dbt)
3. dbt build: modelos + testes de qualidade + análises (sazonalidade, anomalias, previsão)
4. exporta as tabelas para o Power BI (Parquet)
5. gera o relatório web
"""

import argparse
import logging
import subprocess
import sys
from datetime import date
from pathlib import Path

from pipeline import contrato, exportar, extrair, feriados, qualidade, relatorio

RAIZ = Path(__file__).resolve().parent.parent
PASTA_RAW = RAIZ / "dados" / "raw"
BANCO = RAIZ / "dados" / "energia.duckdb"


def comando_dbt(inicio: int, fim: int, pasta_raw: Path | None = None) -> list[str]:
    """`dbt build` (models + data tests) for the given years; pasta_raw overrides the raw CSV folder."""
    variaveis = f"ano_inicio: {inicio}, ano_fim: {fim}"
    if pasta_raw is not None:
        variaveis += f", pasta_raw: '{pasta_raw.as_posix()}'"
    return [
        sys.executable,
        "-m",
        "dbt.cli.main",
        "build",
        "--project-dir",
        str(RAIZ / "dbt"),
        "--profiles-dir",
        str(RAIZ / "dbt"),
        "--vars",
        f"{{{variaveis}}}",
    ]


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--inicio", type=int, default=2016)
    parser.add_argument("--fim", type=int, default=date.today().year - 1, help="último ano completo")
    parser.add_argument("--sem-download", action="store_true")
    args = parser.parse_args(argv)
    if args.inicio > args.fim:
        parser.error(f"--inicio ({args.inicio}) não pode ser maior que --fim ({args.fim})")
    anos = range(args.inicio, args.fim + 1)

    if not args.sem_download:
        extrair.extrair(anos, PASTA_RAW)
    relatorios_contrato = contrato.validar_pasta(PASTA_RAW, anos, ano_corrente=date.today().year)
    contrato.exigir(relatorios_contrato)
    feriados.gerar_seed(anos, RAIZ / "dbt" / "seeds" / "feriados.csv")

    # Absolute raw path: the staging view then also works when queried from outside dbt/
    subprocess.run(comando_dbt(args.inicio, args.fim, PASTA_RAW), check=True, cwd=RAIZ / "dbt")

    exportar.exportar(BANCO, RAIZ / "powerbi" / "dados")
    resumo = qualidade.resumir(BANCO, RAIZ / "dbt" / "target" / "run_results.json", relatorios_contrato)
    qualidade.salvar(resumo, RAIZ / "site" / "qualidade.json")
    relatorio.gerar(BANCO, RAIZ / "site" / "index.html", resumo)
    logging.getLogger("pipeline").info(
        "Pronto: powerbi/dados/, site/index.html e site/qualidade.json atualizados"
    )


if __name__ == "__main__":
    main()
