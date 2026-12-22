"""Daily SIN energy forecast: a transparent regression model (numpy only), backtested against a baseline.

Model, fitted on log(daily energy) by least squares:

- linear trend (load grows a few % per year)
- annual seasonality as Fourier terms (smooth curve: summer peak, winter dip in the North/Northeast...)
- weekday dummies (weekends drop ~15-20%)
- holiday, optional day off and Christmas/New Year week dummies (calendar from ``pipeline.feriados``)
- a dummy for the 2020 COVID restrictions, so the dip doesn't bend the trend; it is 0 in the future

Fitting in log space turns the effects into percentages (a holiday is "-x%", not "-y GWh"), which keeps
them stable while the load grows. The prediction interval comes from the residual spread of the fit.

The backtest trains on every year before the last one and forecasts the last year day by day, compared
to the seasonal naive baseline (same weekday 364 days earlier). The dbt models ``backtest_previsao`` and
``previsao_carga_diaria`` call this module, and ``metricas_previsao`` summarizes the backtest.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from pipeline import feriados

HARMONICOS = 4  # Fourier pairs for the annual cycle
Z_95 = 1.96
PANDEMIA = (date(2020, 3, 16), date(2020, 7, 31))
DIAS_SEMANA = ["terça", "quarta", "quinta", "sexta", "sábado", "domingo"]  # Monday is the base level


def tipos_de_dia(datas: Iterable[date]) -> dict[date, str]:
    """Holiday type of each date: 'feriado', 'ponto facultativo' or '' for ordinary days."""
    datas = list(datas)
    calendario: dict[date, str] = {}
    for ano in sorted({d.year for d in datas}):
        for dia, _, tipo in feriados.feriados(ano):
            # "feriado" wins when a holiday and an optional day off fall on the same date
            if calendario.get(dia) != "feriado":
                calendario[dia] = tipo
    return {d: calendario.get(d, "") for d in datas}


def nomes_variaveis() -> list[str]:
    fourier = [f"{f}{k}" for k in range(1, HARMONICOS + 1) for f in ("sen", "cos")]
    return [
        "intercepto",
        "tendencia",
        *fourier,
        *DIAS_SEMANA,
        "feriado",
        "ponto_facultativo",
        "fim_de_ano",
        "pandemia",
    ]


def matriz(datas: Sequence[date], origem: date) -> np.ndarray:
    """Design matrix (one row per date, columns in ``nomes_variaveis()`` order)."""
    tipos = tipos_de_dia(datas)
    linhas = []
    for d in datas:
        t = (d - origem).days / 365.25
        dia_do_ano = d.timetuple().tm_yday / 365.25
        fourier = []
        for k in range(1, HARMONICOS + 1):
            fourier += [np.sin(2 * np.pi * k * dia_do_ano), np.cos(2 * np.pi * k * dia_do_ano)]
        semana = [float(d.isoweekday() == i) for i in range(2, 8)]
        fim_de_ano = float((d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 2))
        linhas.append(
            [
                1.0,
                t,
                *fourier,
                *semana,
                float(tipos[d] == "feriado"),
                float(tipos[d] == "ponto facultativo"),
                fim_de_ano,
                float(PANDEMIA[0] <= d <= PANDEMIA[1]),
            ]
        )
    return np.array(linhas)


@dataclass(frozen=True)
class Modelo:
    coeficientes: np.ndarray
    sigma: float  # residual standard deviation in log space
    origem: date

    def efeitos_pct(self) -> dict[str, float]:
        """Multiplicative effect of each calendar dummy in % (e.g. holiday -> -18.5)."""
        nomes = nomes_variaveis()
        dummies = [*DIAS_SEMANA, "feriado", "ponto_facultativo", "fim_de_ano", "pandemia"]
        return {n: round(100 * float(np.expm1(self.coeficientes[nomes.index(n)])), 2) for n in dummies}

    def crescimento_anual_pct(self) -> float:
        return round(100 * float(np.expm1(self.coeficientes[1])), 2)


def ajustar(datas: Sequence[date], energias: Sequence[float]) -> Modelo:
    """Fit the model on daily energies (any positive unit, e.g. GWh)."""
    datas, y = list(datas), np.asarray(energias, dtype=float)
    if len(datas) != len(y):
        raise ValueError(f"datas ({len(datas)}) e energias ({len(y)}) têm tamanhos diferentes")
    if len(datas) < 2 * 365:
        raise ValueError(f"são necessários pelo menos 2 anos de dados (recebido {len(datas)} dias)")
    if not np.all(np.isfinite(y)) or np.any(y <= 0):
        raise ValueError("as energias devem ser números positivos")
    origem = min(datas)
    x = matriz(datas, origem)
    coef, *_ = np.linalg.lstsq(x, np.log(y), rcond=None)
    residuos = np.log(y) - x @ coef
    sigma = float(np.sqrt(residuos @ residuos / max(len(y) - x.shape[1], 1)))
    return Modelo(coeficientes=coef, sigma=sigma, origem=origem)


def prever(modelo: Modelo, datas: Sequence[date]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Point forecast and 95% interval (lower, upper) for each date."""
    log_previsto = matriz(list(datas), modelo.origem) @ modelo.coeficientes
    margem = Z_95 * modelo.sigma
    return np.exp(log_previsto), np.exp(log_previsto - margem), np.exp(log_previsto + margem)


def backtest(datas: Sequence[date], energias: Sequence[float], ano_teste: int) -> list[dict]:
    """Train on the years before ``ano_teste`` and forecast every day of ``ano_teste``.

    Each row has the actual value, the model forecast with its interval and the seasonal naive forecast.
    """
    serie = dict(zip(datas, map(float, energias), strict=True))
    treino = sorted(d for d in serie if d.year < ano_teste)
    teste = sorted(d for d in serie if d.year == ano_teste)
    if not teste:
        raise ValueError(f"não há dados de {ano_teste} para o backtest")
    modelo = ajustar(treino, [serie[d] for d in treino])
    previsto, inferior, superior = prever(modelo, teste)
    linhas = []
    for d, p, li, ls in zip(teste, previsto, inferior, superior, strict=True):
        ingenuo = serie.get(d - timedelta(days=364))
        if ingenuo is None:
            continue
        linhas.append(
            {
                "data": d,
                "energia_real_gwh": round(serie[d], 3),
                "energia_prevista_gwh": round(float(p), 3),
                "limite_inferior_gwh": round(float(li), 3),
                "limite_superior_gwh": round(float(ls), 3),
                "energia_ingenua_gwh": round(ingenuo, 3),
            }
        )
    return linhas


def previsao_futura(
    datas: Sequence[date], energias: Sequence[float], horizonte_dias: int = 365
) -> list[dict]:
    """Fit on the whole history and forecast the ``horizonte_dias`` days after the last date."""
    if horizonte_dias < 1:
        raise ValueError(f"horizonte_dias deve ser >= 1 (recebido {horizonte_dias})")
    modelo = ajustar(datas, energias)
    ultimo = max(datas)
    futuro = [ultimo + timedelta(days=i) for i in range(1, horizonte_dias + 1)]
    previsto, inferior, superior = prever(modelo, futuro)
    tipos = tipos_de_dia(futuro)
    return [
        {
            "data": d,
            "ano": d.year,
            "mes": d.month,
            "tipo_feriado": tipos[d] or None,
            "energia_prevista_gwh": round(float(p), 3),
            "limite_inferior_gwh": round(float(li), 3),
            "limite_superior_gwh": round(float(ls), 3),
        }
        for d, p, li, ls in zip(futuro, previsto, inferior, superior, strict=True)
    ]


def mape(real: Sequence[float], previsto: Sequence[float]) -> float:
    """Mean absolute percentage error, in %."""
    real, previsto = np.asarray(real, dtype=float), np.asarray(previsto, dtype=float)
    if len(real) == 0 or len(real) != len(previsto):
        raise ValueError("real e previsto devem ter o mesmo tamanho, maior que zero")
    return float(100 * np.mean(np.abs(previsto / real - 1)))
