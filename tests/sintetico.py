"""Synthetic ONS-like hourly load (same CSV layout as the ONS bucket) for end-to-end tests."""

import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from pipeline import feriados
from pipeline.extrair import COLUNAS_ESPERADAS

PARTICIPACAO = {"N": 0.08, "NE": 0.16, "S": 0.17, "SE": 0.59}
NOMES = {"N": "NORTE", "NE": "NORDESTE", "S": "SUL", "SE": "SUDESTE"}


def carga_sin(instante: datetime, inicio: date, ruido: random.Random) -> float:
    """SIN load in MWmed: trend + annual + weekly + holiday + daily profile + noise."""
    dia = instante.date()
    anos = (dia - inicio).days / 365.25
    tipos = {d: t for d, _, t in feriados.feriados(dia.year)}
    nivel = 70000 * (1.03**anos)
    anual = 1 + 0.05 * math.cos(2 * math.pi * (dia.timetuple().tm_yday - 45) / 365.25)
    semanal = {6: 0.93, 7: 0.85}.get(dia.isoweekday(), 1.0)
    feriado = {"feriado": 0.88, "ponto facultativo": 0.9}.get(tipos.get(dia, ""), 1.0)
    horario = 1 + 0.12 * math.sin(2 * math.pi * (instante.hour - 8) / 24)
    return nivel * anual * semanal * feriado * horario * ruido.gauss(1, 0.01)


def gerar_csvs(pasta: Path, anos: range, semente: int = 7) -> list[Path]:
    ruido = random.Random(semente)
    inicio = date(anos[0], 1, 1)
    pasta.mkdir(parents=True, exist_ok=True)
    arquivos = []
    for ano in anos:
        linhas = [COLUNAS_ESPERADAS]
        instante = datetime(ano, 1, 1)
        while instante.year == ano:
            sin = carga_sin(instante, inicio, ruido)
            for sub, parte in PARTICIPACAO.items():
                linhas.append(f"{sub};{NOMES[sub]};{instante:%Y-%m-%d %H:%M:%S};{sin * parte:.3f}")
            instante += timedelta(hours=1)
        destino = pasta / f"CURVA_CARGA_{ano}.csv"
        destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        arquivos.append(destino)
    return arquivos
