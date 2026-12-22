"""Builds the web report (static HTML with Plotly charts) from the dbt marts and analyses."""

from datetime import date, timedelta
from pathlib import Path

import duckdb
import plotly.graph_objects as go

from pipeline.feriados import pascoa

CORES = {"SE": "#2563eb", "S": "#16a34a", "NE": "#f59e0b", "N": "#dc2626"}
NOMES = {"SE": "Sudeste/Centro-Oeste", "S": "Sul", "NE": "Nordeste", "N": "Norte"}
TIPOS_DIA = {"Dia útil": "#2563eb", "Fim de semana": "#16a34a", "Feriado": "#dc2626"}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
# Known events that explain some anomalies (shown next to the detected days)
EVENTOS = [
    (date(2018, 5, 21), date(2018, 6, 3), "Greve dos caminhoneiros"),
    (date(2020, 3, 16), date(2020, 7, 31), "Restrições da pandemia"),
]
EFEITOS_ROTULOS = {
    "terça": "Terça (vs segunda)",
    "quarta": "Quarta (vs segunda)",
    "quinta": "Quinta (vs segunda)",
    "sexta": "Sexta (vs segunda)",
    "sábado": "Sábado (vs segunda)",
    "domingo": "Domingo (vs segunda)",
    "feriado": "Feriado nacional",
    "ponto_facultativo": "Ponto facultativo",
    "fim_de_ano": "Semana do Natal ao Ano-Novo",
    "pandemia": "Restrições da pandemia (2020)",
}
LAYOUT = dict(
    template="plotly_white",
    font=dict(family="Inter, system-ui, sans-serif", size=13),
    margin=dict(l=60, r=20, t=50, b=50),
    hovermode="x unified",
    legend=dict(orientation="h", y=-0.18),
)


def _consulta(conn, sql: str) -> list[tuple]:
    return conn.execute(sql).fetchall()


def grafico_energia_anual(conn) -> go.Figure:
    linhas = _consulta(
        conn,
        """
        SELECT ano, id_subsistema, sum(energia_gwh) / 1000 AS twh
        FROM main_marts.agg_carga_mensal GROUP BY ALL ORDER BY ano
    """,
    )
    fig = go.Figure()
    for sub in ["SE", "S", "NE", "N"]:
        pontos = [(a, v) for a, s, v in linhas if s == sub]
        fig.add_bar(
            x=[a for a, _ in pontos], y=[v for _, v in pontos], name=NOMES[sub], marker_color=CORES[sub]
        )
    fig.update_layout(barmode="stack", title="Energia consumida por ano (TWh)", yaxis_title="TWh", **LAYOUT)
    return fig


def grafico_perfil_diario(conn, ano: int) -> go.Figure:
    linhas = _consulta(
        conn,
        f"""
        SELECT tipo_dia, hora, carga_media_mwmed / 1000 FROM main_marts.agg_perfil_horario
        WHERE ano = {ano} AND tipo_dia IN ('Dia útil', 'Fim de semana', 'Feriado') ORDER BY hora
    """,
    )
    fig = go.Figure()
    for tipo, cor in TIPOS_DIA.items():
        pontos = [(h, v) for t, h, v in linhas if t == tipo]
        fig.add_scatter(
            x=[h for h, _ in pontos],
            y=[v for _, v in pontos],
            name=tipo,
            line=dict(color=cor, width=3),
            mode="lines",
        )
    fig.update_layout(
        title=f"Curva típica do dia no SIN em {ano} (GWmed)",
        xaxis_title="Hora",
        yaxis_title="GWmed",
        xaxis=dict(dtick=2),
        **LAYOUT,
    )
    return fig


def grafico_mapa_calor(conn, ano: int) -> go.Figure:
    linhas = _consulta(
        conn,
        f"""
        SELECT mes, hora, avg(carga_mwmed) / 1000 FROM main_marts.agg_sin_horario
        WHERE ano = {ano} GROUP BY ALL ORDER BY mes, hora
    """,
    )
    matriz = [[0.0] * 24 for _ in range(12)]
    for mes, hora, valor in linhas:
        matriz[mes - 1][hora] = round(valor, 1)
    meses = MESES
    fig = go.Figure(
        go.Heatmap(
            z=matriz,
            x=list(range(24)),
            y=meses,
            colorscale="YlOrRd",
            colorbar=dict(title="GWmed"),
            hovertemplate="%{y}, %{x}h: %{z} GWmed<extra></extra>",
        )
    )
    fig.update_layout(
        title=f"Carga média do SIN por mês e hora em {ano}",
        xaxis_title="Hora",
        **{**LAYOUT, "hovermode": "closest"},
    )
    fig.update_yaxes(autorange="reversed")
    return fig


def grafico_pandemia(conn) -> go.Figure:
    linhas = _consulta(
        conn,
        """
        SELECT ano, data, avg(carga_mwmed) / 1000
        FROM main_marts.agg_sin_horario
        WHERE ano IN (2019, 2020) AND mes BETWEEN 2 AND 7
        GROUP BY ALL ORDER BY data
    """,
    )
    fig = go.Figure()
    for ano, cor in ((2019, "#94a3b8"), (2020, "#dc2626")):
        # Os dois anos no mesmo calendário (2020, bissexto) para as datas se alinharem no eixo
        pontos = [(date(2020, d.month, d.day), v) for a, d, v in linhas if a == ano]
        fig.add_scatter(
            x=[d for d, _ in pontos],
            y=[v for _, v in pontos],
            name=str(ano),
            line=dict(color=cor, width=2),
            mode="lines",
        )
    fig.add_vline(x="2020-03-23", line_dash="dash", line_color="#475569")
    fig.add_annotation(
        x="2020-03-23", y=1, yref="paper", text=" início das restrições", showarrow=False, xanchor="left"
    )
    fig.update_layout(
        title="Pandemia: carga diária do SIN em 2020 vs 2019 (GWmed)",
        yaxis_title="GWmed",
        xaxis=dict(tickformat="%d/%m", dtick="M1"),
        **LAYOUT,
    )
    return fig


def grafico_sazonalidade(conn) -> go.Figure:
    """Seasonality index by month for each subsystem and for the SIN (1 = annual average)."""
    linhas = _consulta(
        conn,
        """
        SELECT id_subsistema, mes, indice_sazonal FROM main_analises.agg_sazonalidade_mensal
        ORDER BY id_subsistema, mes
    """,
    )
    fig = go.Figure()
    for sub in ["SIN", "SE", "S", "NE", "N"]:
        pontos = [(MESES[m - 1], v) for s, m, v in linhas if s == sub]
        fig.add_scatter(
            x=[m for m, _ in pontos],
            y=[v for _, v in pontos],
            name="SIN (Brasil)" if sub == "SIN" else NOMES[sub],
            line=dict(color=CORES.get(sub, "#0f172a"), width=4 if sub == "SIN" else 2),
            mode="lines+markers",
        )
    fig.add_hline(y=1, line_dash="dot", line_color="#94a3b8")
    fig.update_layout(
        title="Sazonalidade: carga de cada mês em relação à média do ano",
        yaxis_title="índice (1 = média anual)",
        yaxis=dict(tickformat=".2f"),
        **LAYOUT,
    )
    return fig


def grafico_efeitos_calendario(conn) -> go.Figure:
    """Calendar effects learned by the forecast model (% change in the daily energy)."""
    linhas = _consulta(
        conn,
        "SELECT variavel, efeito_pct FROM main_analises.efeitos_calendario WHERE variavel <> 'crescimento_anual'",
    )
    linhas = sorted(linhas, key=lambda linha: linha[1])
    fig = go.Figure(
        go.Bar(
            x=[v for _, v in linhas],
            y=[EFEITOS_ROTULOS.get(n, n) for n, _ in linhas],
            orientation="h",
            marker_color=["#dc2626" if v < 0 else "#2563eb" for _, v in linhas],
            text=[f"{v:+.1f}%".replace(".", ",") for _, v in linhas],
            textposition="outside",
            hovertemplate="%{y}: %{x:.1f}%<extra></extra>",
        )
    )
    valores = [v for _, v in linhas] or [0]
    fig.update_xaxes(range=[min(valores + [0]) - 4, max(valores + [0]) + 4])
    fig.update_layout(
        title="Efeito do calendário na energia diária (modelo de previsão)",
        xaxis_title="variação na energia do dia (%)",
        **{**LAYOUT, "hovermode": "closest", "margin": dict(l=220, r=40, t=50, b=50)},
    )
    return fig


def _evento(dia: date) -> str:
    for inicio, fim, nome in EVENTOS:
        if inicio <= dia <= fim:
            return nome
    if (dia.month, dia.day) in ((12, 24), (12, 31)):
        return "Véspera de Natal / Ano-Novo"
    if dia == pascoa(dia.year) - timedelta(days=1):
        return "Sábado de Aleluia (feriadão da Páscoa)"
    return ""


def grafico_anomalias(conn) -> go.Figure:
    """Daily SIN energy with the detected anomalies highlighted."""
    linhas = _consulta(
        conn,
        """
        SELECT data, energia_gwh, energia_esperada_gwh, anomalia, tipo_desvio, desvio_pct, escore_z
        FROM main_analises.anomalias_carga_diaria ORDER BY data
    """,
    )
    fig = go.Figure()
    fig.add_scatter(
        x=[d for d, *_ in linhas],
        y=[e for _, e, *_ in linhas],
        name="Energia do dia",
        line=dict(color="#94a3b8", width=1),
        mode="lines",
    )
    grupos = (
        ("Queda anômala", "Queda", "#dc2626"),
        ("Alta anômala", "Alta", "#16a34a"),
        ("Feriado (esperado)", "Feriado ou ponto facultativo", "#f59e0b"),
    )
    for nome, tipo, cor in grupos:
        pontos = [linha for linha in linhas if linha[3] and linha[4] == tipo]
        fig.add_scatter(
            x=[p[0] for p in pontos],
            y=[p[1] for p in pontos],
            name=nome,
            mode="markers",
            marker=dict(color=cor, size=8, line=dict(color="#fff", width=1)),
            customdata=[[p[2], p[5], p[6]] for p in pontos],
            hovertemplate="%{x|%d/%m/%Y}: %{y:,.0f} GWh<br>esperado %{customdata[0]:,.0f} GWh"
            " (%{customdata[1]:+.1f}%, z = %{customdata[2]:.1f})<extra></extra>",
        )
    fig.update_layout(
        title="Detecção de anomalias na energia diária do SIN (GWh)",
        yaxis_title="GWh/dia",
        **{**LAYOUT, "hovermode": "closest"},
    )
    return fig


def tabela_anomalias(conn, limite: int = 15) -> str:
    """The most extreme anomalies that are not explained by a holiday, with known events next to them."""
    linhas = _consulta(
        conn,
        f"""
        SELECT data, tipo_dia, energia_gwh, energia_esperada_gwh, desvio_pct, escore_z
        FROM main_analises.anomalias_carga_diaria
        WHERE anomalia AND tipo_desvio <> 'Feriado ou ponto facultativo'
        ORDER BY abs(escore_z) DESC LIMIT {limite}
    """,
    )
    corpo = "".join(
        f"<tr><td>{d:%d/%m/%Y}</td><td>{tipo}</td><td>{_br(real, 0)}</td><td>{_br(esperado, 0)}</td>"
        f"<td>{'+' if desvio >= 0 else ''}{_br(desvio)}%</td><td>{_br(z)}</td><td>{_evento(d)}</td></tr>"
        for d, tipo, real, esperado, desvio, z in sorted(linhas)
    )
    return (
        "<table><thead><tr><th>Dia</th><th>Tipo de dia</th><th>GWh</th><th>Esperado</th><th>Desvio</th>"
        f"<th>z</th><th>Contexto</th></tr></thead><tbody>{corpo}</tbody></table>"
    )


def grafico_previsao(conn) -> go.Figure:
    """Backtest of the last year (actual vs forecast vs naive) followed by the forecast for the next year."""
    backtest = _consulta(
        conn,
        """
        SELECT data, energia_real_gwh, energia_prevista_gwh, energia_ingenua_gwh
        FROM main_analises.backtest_previsao ORDER BY data
    """,
    )
    futuro = _consulta(
        conn,
        """
        SELECT data, energia_prevista_gwh, limite_inferior_gwh, limite_superior_gwh
        FROM main_analises.previsao_carga_diaria ORDER BY data
    """,
    )
    fig = go.Figure()
    fig.add_scatter(
        x=[d for d, *_ in backtest],
        y=[r for _, r, _, _ in backtest],
        name="Real",
        line=dict(color="#0f172a", width=1.5),
    )
    fig.add_scatter(
        x=[d for d, *_ in backtest],
        y=[i for *_, i in backtest],
        name="Ingênuo (mesmo dia da semana, ano anterior)",
        line=dict(color="#94a3b8", width=1, dash="dot"),
    )
    fig.add_scatter(
        x=[d for d, *_ in backtest],
        y=[p for _, _, p, _ in backtest],
        name="Modelo (backtest)",
        line=dict(color="#2563eb", width=1.5),
    )
    datas = [d for d, *_ in futuro]
    fig.add_scatter(
        x=datas, y=[i for _, _, i, _ in futuro], line=dict(width=0), showlegend=False, hoverinfo="skip"
    )
    fig.add_scatter(
        x=datas,
        y=[s for *_, s in futuro],
        fill="tonexty",
        fillcolor="rgba(245, 158, 11, 0.25)",
        line=dict(width=0),
        name="Intervalo de 95%",
        hoverinfo="skip",
    )
    fig.add_scatter(
        x=datas, y=[p for _, p, _, _ in futuro], name="Previsão", line=dict(color="#f59e0b", width=1.5)
    )
    if futuro:
        inicio = futuro[0][0] - timedelta(hours=12)
        fig.add_vline(x=inicio, line_dash="dash", line_color="#475569")
    fig.update_layout(
        title="Previsão da energia diária do SIN: backtest no último ano e próximos 12 meses (GWh)",
        yaxis_title="GWh/dia",
        **LAYOUT,
    )
    return fig


def tabela_picos(conn) -> str:
    linhas = _consulta(
        conn,
        """
        SELECT ano, data_hora, tipo_dia, carga_mwmed FROM main_marts.agg_picos_sin
        WHERE posicao = 1 ORDER BY ano
    """,
    )
    corpo = (
        "".join(
            f"<tr><td>{ano}</td><td>{dh:%d/%m/%Y %Hh}</td><td>{tipo}</td><td>{carga / 1000:,.1f}</td></tr>"
            for ano, dh, tipo, carga in linhas
        )
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )
    return (
        "<table><thead><tr><th>Ano</th><th>Hora do pico</th><th>Tipo de dia</th><th>GWmed</th></tr></thead>"
        f"<tbody>{corpo}</tbody></table>"
    )


def indicadores(conn) -> dict:
    ano, anterior = _consulta(conn, "SELECT max(ano), max(ano) - 1 FROM main_marts.agg_carga_mensal")[0]
    energia = dict(
        _consulta(
            conn,
            f"""
        SELECT ano, sum(energia_gwh) / 1000 FROM main_marts.agg_carga_mensal
        WHERE ano IN ({ano}, {anterior}) GROUP BY ano
    """,
        )
    )
    pico = _consulta(
        conn, f"SELECT max(carga_mwmed) / 1000 FROM main_marts.agg_sin_horario WHERE ano = {ano}"
    )[0][0]
    imputadas = _consulta(conn, "SELECT count(*) FROM main_marts.fato_carga_horaria WHERE imputado")[0][0]
    previsao_twh, ano_previsao = _consulta(
        conn,
        """
        SELECT sum(energia_prevista_gwh) / 1000, min(ano) FROM main_analises.previsao_carga_diaria
        WHERE ano = (SELECT min(ano) FROM main_analises.previsao_carga_diaria)
    """,
    )[0]
    mape_modelo, mape_ingenuo = _consulta(
        conn, "SELECT mape_modelo_pct, mape_ingenuo_pct FROM main_analises.metricas_previsao"
    )[0]
    anomalias = _consulta(
        conn,
        """
        SELECT count(*) FROM main_analises.anomalias_carga_diaria
        WHERE anomalia AND tipo_desvio <> 'Feriado ou ponto facultativo'
    """,
    )[0][0]
    linhas = _consulta(conn, "SELECT count(*) FROM main_marts.fato_carga_horaria")[0][0]
    return {
        "ano": ano,
        "energia_twh": energia[ano],
        "crescimento_pct": 100 * (energia[ano] / energia[anterior] - 1),
        "pico_gw": pico,
        "linhas": linhas,
        "imputadas": imputadas,
        "previsao_twh": previsao_twh,
        "ano_previsao": ano_previsao,
        "mape_modelo": mape_modelo,
        "mape_ingenuo": mape_ingenuo,
        "anomalias": anomalias,
    }


def _br(valor: float, casas: int = 1) -> str:
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def secao_qualidade(resumo: dict | None) -> str:
    """'Qualidade dos dados' section: raw contract, dbt tests and per-year completeness."""
    if not resumo:
        return ""
    testes = resumo.get("dbt", {}).get("testes", {})
    total = sum(testes.values())
    aprovados = testes.get("pass", 0)
    avisos = testes.get("warn", 0)
    contrato = resumo.get("contrato_bruto", [])
    validos = sum(c["valido"] for c in contrato)
    anos = resumo.get("anos", [])
    linhas = sum(a["linhas"] for a in anos)
    esperadas = sum(a["linhas_esperadas"] for a in anos) or 1
    corpo = "".join(
        f"<tr><td>{a['ano']}</td><td>{_br(a['linhas'], 0)}</td><td>{_br(a['completude_pct'], 1)}%</td>"
        f"<td>{a['horas_estimadas']}</td><td>{a['horas_duplicadas_na_origem'] if a['horas_duplicadas_na_origem'] is not None else '–'}</td>"
        f"<td>{_br(a['carga_minima_mwmed'], 0)} – {_br(a['carga_maxima_mwmed'], 0)}</td></tr>"
        for a in anos
    )
    aviso = f" · {avisos} aviso(s)" if avisos else ""
    return f"""<h2 class="secao">Qualidade dos dados</h2>
<p class="nota">Cada execução valida o contrato dos arquivos brutos, roda os testes do dbt e publica o resumo em
<a href="qualidade.json">qualidade.json</a>.</p>
<div class="kpis">
  <div class="kpi"><strong>{aprovados}/{total}</strong><span>testes do dbt aprovados{aviso}</span></div>
  <div class="kpi"><strong>{validos}/{len(contrato)}</strong><span>arquivos do ONS dentro do contrato</span></div>
  <div class="kpi"><strong>{_br(100 * linhas / esperadas, 2)}%</strong><span>das horas esperadas presentes</span></div>
</div>
<section class="card"><h2 style="margin-top:0;font-size:18px">Completude por ano</h2>
<table><thead><tr><th>Ano</th><th>Leituras</th><th>Completude</th><th>Horas estimadas</th>
<th>Duplicadas na origem</th><th>Carga horária mín. – máx. (MWmed)</th></tr></thead><tbody>{corpo}</tbody></table></section>"""


def gerar(banco: Path, destino: Path, qualidade: dict | None = None) -> Path:
    with duckdb.connect(str(banco), read_only=True) as conn:
        ind = indicadores(conn)
        ano = ind["ano"]
        figuras = [
            grafico_energia_anual(conn),
            grafico_perfil_diario(conn, ano),
            grafico_mapa_calor(conn, ano),
            grafico_pandemia(conn),
        ]
        analises = [
            grafico_sazonalidade(conn),
            grafico_efeitos_calendario(conn),
            grafico_anomalias(conn),
        ]
        anomalias = tabela_anomalias(conn)
        previsao = grafico_previsao(conn)
        picos = tabela_picos(conn)

    def card(fig: go.Figure, primeiro: bool = False) -> str:
        html_fig = fig.to_html(full_html=False, include_plotlyjs="cdn" if primeiro else False)
        return f'<section class="card">{html_fig}</section>'

    graficos = "".join(card(fig, i == 0) for i, fig in enumerate(figuras))
    graficos_analises = "".join(card(fig) for fig in analises)
    variacao_previsao = 100 * (ind["previsao_twh"] / ind["energia_twh"] - 1)
    html = f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Carga de Energia no Brasil</title>
<style>
body {{ margin: 0; font-family: Inter, system-ui, sans-serif; background: #f1f5f9; color: #0f172a; }}
header {{ background: linear-gradient(120deg, #0f172a, #1e3a8a); color: #fff; padding: 32px 20px; }}
header h1 {{ margin: 0 0 6px; font-size: 28px; }} header p {{ margin: 0; color: #cbd5e1; }}
main {{ max-width: 1100px; margin: 0 auto; padding: 20px 16px 40px; display: grid; gap: 18px; }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; }}
.kpi, .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px; }}
.kpi strong {{ display: block; font-size: 26px; }} .kpi span {{ color: #64748b; font-size: 13px; }}
h2.secao {{ margin: 18px 0 0; font-size: 22px; }} p.nota {{ margin: 0; color: #475569; }}
table {{ width: 100%; border-collapse: collapse; }} th, td {{ padding: 8px; border-bottom: 1px solid #e2e8f0; text-align: left; }}
footer {{ color: #64748b; font-size: 13px; text-align: center; padding-bottom: 30px; }} a {{ color: #2563eb; }}
</style></head><body>
<header><div style="max-width:1100px;margin:auto">
<h1>Carga de energia elétrica no Brasil</h1>
<p>Sistema Interligado Nacional · dados horários do ONS · gerado em {date.today():%d/%m/%Y}</p>
</div></header>
<main>
<div class="kpis">
  <div class="kpi"><strong>{_br(ind["energia_twh"])} TWh</strong><span>energia consumida em {ano}</span></div>
  <div class="kpi"><strong>{"+" if ind["crescimento_pct"] >= 0 else ""}{_br(ind["crescimento_pct"])}%</strong>
    <span>em relação a {ano - 1}</span></div>
  <div class="kpi"><strong>{_br(ind["pico_gw"])} GW</strong><span>maior carga horária em {ano}</span></div>
  <div class="kpi"><strong>{_br(ind["linhas"], 0)}</strong><span>leituras horárias ({ind["imputadas"]} estimadas)</span></div>
</div>
{graficos}
<section class="card"><h2 style="margin-top:0;font-size:18px">Maior pico de cada ano</h2>{picos}</section>
<h2 class="secao">Sazonalidade, anomalias e previsão</h2>
<p class="nota">Análises feitas no dbt (SQL e modelos Python) sobre a carga diária do SIN.</p>
<div class="kpis">
  <div class="kpi"><strong>{_br(ind["previsao_twh"])} TWh</strong>
    <span>previsão para {ind["ano_previsao"]} ({"+" if variacao_previsao >= 0 else ""}{_br(variacao_previsao)}% sobre {ano})</span></div>
  <div class="kpi"><strong>{_br(ind["mape_modelo"], 2)}%</strong>
    <span>erro médio do modelo no backtest de {ano} (ingênuo: {_br(ind["mape_ingenuo"], 2)}%)</span></div>
  <div class="kpi"><strong>{ind["anomalias"]}</strong><span>dias anômalos fora de feriados</span></div>
</div>
{card(previsao)}
{graficos_analises}
<section class="card"><h2 style="margin-top:0;font-size:18px">Dias mais anômalos (fora de feriados)</h2>
<p class="nota">Energia comparada com a mediana do mesmo dia da semana nas 8 semanas anteriores.</p>{anomalias}</section>
{secao_qualidade(qualidade)}
</main>
<footer>Fonte: <a href="https://dados.ons.org.br/dataset/curva-carga">ONS · Curva de Carga Horária</a> (CC-BY).
Pipeline: <a href="https://github.com/Kauan-V-Marques/pipeline-energia-ons">pipeline-energia-ons</a>.</footer>
</body></html>"""
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(html, encoding="utf-8")
    return destino
