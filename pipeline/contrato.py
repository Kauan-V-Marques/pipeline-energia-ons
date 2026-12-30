"""Data contract of the raw layer: what every ONS CSV must look like before dbt reads it.

The header check in ``extrair`` catches a renamed column; this contract also catches the subtler
problems that would otherwise surface deep inside dbt (or not at all): a file truncated halfway, rows
from another year, an unknown subsystem, a value that is not a number, a timestamp in a new format.

    python -m pipeline.contrato            # validate the CSV files already in dados/raw
"""

import argparse
import csv
import io
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("pipeline.contrato")

COLUNAS = ["id_subsistema", "nom_subsistema", "din_instante", "val_cargaenergiahomwmed"]
SUBSISTEMAS = {"N", "NE", "S", "SE"}
FORMATO_INSTANTE = "%Y-%m-%d %H:%M:%S"
# Variants DuckDB also reads as TIMESTAMP: accepted, so the contract is not stricter than the loader
FORMATOS_ACEITOS = (FORMATO_INSTANTE, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M")
CARGA_MAXIMA_MWMED = 100_000  # no subsystem comes close: above this the unit or the decimal separator changed
# A complete year has 4 subsystems x 8,760 (or 8,784) hours; a few missing hours are tolerated
COBERTURA_MINIMA = 0.99
MAX_EXEMPLOS = 5


@dataclass
class Relatorio:
    """Result of validating one file."""

    arquivo: str
    ano: int
    linhas: int = 0
    valores_vazios: int = 0
    horas_esperadas: int = 0
    cobertura: float = 0.0
    ultimo_instante: str | None = None
    violacoes: list[str] = field(default_factory=list)

    @property
    def valido(self) -> bool:
        return not self.violacoes

    def violar(self, mensagem: str) -> None:
        self.violacoes.append(mensagem)


def _ler_instante(texto: str) -> datetime | None:
    for formato in FORMATOS_ACEITOS:
        try:
            return datetime.strptime(texto.strip(), formato)
        except ValueError:
            continue
    return None


def _horas_no_ano(ano: int) -> int:
    return (datetime(ano + 1, 1, 1) - datetime(ano, 1, 1)).days * 24


def validar_conteudo(conteudo: str, ano: int, arquivo: str = "", ano_completo: bool = True) -> Relatorio:
    """Validate the text of one yearly CSV against the contract.

    Args:
        ano_completo: past years must cover (almost) every hour; the current year is still being published.
    """
    relatorio = Relatorio(arquivo=arquivo or f"CURVA_CARGA_{ano}.csv", ano=ano)
    leitor = csv.reader(io.StringIO(conteudo.lstrip("\ufeff")), delimiter=";")
    cabecalho = next(leitor, None)
    if cabecalho != COLUNAS:
        relatorio.violar(f"cabeçalho inesperado: {cabecalho}")
        return relatorio

    problemas: dict[str, list[str]] = {}

    def anotar(tipo: str, exemplo: str) -> None:
        problemas.setdefault(tipo, []).append(exemplo)

    vistos: set[tuple[str, datetime]] = set()
    ultimo: datetime | None = None
    for numero, linha in enumerate(leitor, start=2):
        if not linha:
            continue
        relatorio.linhas += 1
        if len(linha) != len(COLUNAS):
            anotar("número de campos diferente de 4", f"linha {numero}")
            continue
        subsistema, _, instante_txt, valor = linha
        if subsistema not in SUBSISTEMAS:
            anotar("subsistema desconhecido", f"linha {numero}: {subsistema!r}")
        instante = _ler_instante(instante_txt)
        if instante is None:
            anotar("instante fora do formato AAAA-MM-DD HH:MM:SS", f"linha {numero}: {instante_txt!r}")
            continue
        if instante.year != ano:
            anotar(f"instante fora de {ano}", f"linha {numero}: {instante_txt}")
        if instante.minute or instante.second:
            anotar("instante fora da hora cheia", f"linha {numero}: {instante_txt}")
        ultimo = instante if ultimo is None or instante > ultimo else ultimo
        vistos.add((subsistema, instante))
        if valor.strip() == "":
            relatorio.valores_vazios += 1  # a missing reading: staging fills it in and flags it
            continue
        try:
            carga = float(valor)
        except ValueError:
            anotar("carga não numérica", f"linha {numero}: {valor!r}")
            continue
        if not 0 <= carga <= CARGA_MAXIMA_MWMED:
            anotar(f"carga fora de [0, {CARGA_MAXIMA_MWMED}]", f"linha {numero}: {carga}")

    for tipo, exemplos in problemas.items():
        extras = f" (+{len(exemplos) - MAX_EXEMPLOS})" if len(exemplos) > MAX_EXEMPLOS else ""
        relatorio.violar(f"{tipo}: {', '.join(exemplos[:MAX_EXEMPLOS])}{extras}")

    relatorio.horas_esperadas = len(SUBSISTEMAS) * _horas_no_ano(ano)
    relatorio.cobertura = round(len(vistos) / relatorio.horas_esperadas, 5)
    relatorio.ultimo_instante = ultimo.strftime(FORMATO_INSTANTE) if ultimo else None
    if relatorio.linhas == 0:
        relatorio.violar("arquivo sem linhas de dados")
    elif ano_completo and relatorio.cobertura < COBERTURA_MINIMA:
        relatorio.violar(
            f"cobertura de {100 * relatorio.cobertura:.1f}% das horas do ano "
            f"(mínimo {100 * COBERTURA_MINIMA:.0f}%): arquivo truncado?"
        )
    return relatorio


def validar_arquivo(caminho: Path, ano_completo: bool = True) -> Relatorio:
    ano = int(caminho.stem.rsplit("_", 1)[-1])
    return validar_conteudo(caminho.read_text(encoding="utf-8-sig"), ano, caminho.name, ano_completo)


def validar_pasta(pasta: Path, anos: range, ano_corrente: int | None = None) -> list[Relatorio]:
    """Validate every expected yearly file; ``ano_corrente`` (still being published) may be incomplete."""
    relatorios = []
    for ano in anos:
        caminho = pasta / f"CURVA_CARGA_{ano}.csv"
        if not caminho.is_file():
            relatorio = Relatorio(arquivo=caminho.name, ano=ano)
            relatorio.violar("arquivo ausente")
        else:
            relatorio = validar_arquivo(caminho, ano_completo=ano != ano_corrente)
        relatorios.append(relatorio)
    return relatorios


class ContratoVioladoError(ValueError):
    """At least one raw file breaks the contract."""


def exigir(relatorios: list[Relatorio]) -> None:
    """Raise with every violation listed, so a single run shows all the problems at once."""
    invalidos = [r for r in relatorios if not r.valido]
    if invalidos:
        detalhes = "\n".join(f"  {r.arquivo}: {v}" for r in invalidos for v in r.violacoes)
        raise ContratoVioladoError(
            f"{len(invalidos)} arquivo(s) violam o contrato dos dados brutos:\n{detalhes}"
        )


def salvar(relatorios: list[Relatorio], destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    conteudo = [{**asdict(r), "valido": r.valido} for r in relatorios]
    destino.write_text(json.dumps(conteudo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return destino


def main(argv: list[str] | None = None) -> int:
    from datetime import date

    from pipeline.__main__ import PASTA_RAW

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Valida os CSV brutos do ONS contra o contrato de dados")
    parser.add_argument("--pasta", type=Path, default=PASTA_RAW)
    parser.add_argument("--inicio", type=int, default=2016)
    parser.add_argument("--fim", type=int, default=date.today().year - 1)
    args = parser.parse_args(argv)
    if args.inicio > args.fim:  # an empty range would validate nothing and still report success
        parser.error(f"--inicio ({args.inicio}) não pode ser maior que --fim ({args.fim})")
    relatorios = validar_pasta(args.pasta, range(args.inicio, args.fim + 1), ano_corrente=date.today().year)
    for r in relatorios:
        estado = "ok" if r.valido else "VIOLADO"
        log.info("%s: %s (%d linhas, cobertura %.2f%%)", r.arquivo, estado, r.linhas, 100 * r.cobertura)
    try:
        exigir(relatorios)
    except ContratoVioladoError as erro:
        log.error("%s", erro)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
