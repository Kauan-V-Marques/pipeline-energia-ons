from datetime import date

import duckdb

from pipeline import exportar, extrair


def criar_banco_fake(caminho):
    """Banco mínimo com o schema main_marts que o dbt gera, só com as colunas usadas aqui."""
    with duckdb.connect(str(caminho)) as conn:
        conn.execute("CREATE SCHEMA main_marts")
        conn.execute(
            "CREATE TABLE main_marts.fato_carga_horaria AS "
            "SELECT * FROM (VALUES ('N', TIMESTAMP '2024-01-01 00:00:00', 6539.56), "
            "('SE', TIMESTAMP '2024-01-01 00:00:00', 38000.0)) t(id_subsistema, instante, carga_mwmed)"
        )
        conn.execute(
            "CREATE TABLE main_marts.dim_calendario AS SELECT DATE '2024-01-01' AS data, true AS feriado"
        )
        conn.execute(
            "CREATE TABLE main_marts.dim_subsistema AS "
            "SELECT * FROM (VALUES ('N', 'Norte'), ('SE', 'Sudeste/Centro-Oeste')) t(id_subsistema, nome)"
        )


def test_exporta_uma_parquet_por_tabela_com_os_mesmos_dados(tmp_path):
    banco = tmp_path / "energia.duckdb"
    criar_banco_fake(banco)
    pasta = tmp_path / "powerbi" / "dados"  # ainda não existe: exportar precisa criar

    arquivos = exportar.exportar(banco, pasta)

    assert [a.name for a in arquivos] == [f"{t}.parquet" for t in exportar.TABELAS]
    with duckdb.connect() as conn:
        fato = conn.execute(f"SELECT * FROM '{arquivos[0].as_posix()}' ORDER BY id_subsistema").fetchall()
        calendario = conn.execute(f"SELECT * FROM '{arquivos[1].as_posix()}'").fetchall()
    assert [linha[0] for linha in fato] == ["N", "SE"]
    assert float(fato[0][2]) == 6539.56
    assert calendario == [(date(2024, 1, 1), True)]


def test_extrair_so_forca_download_do_ultimo_ano(tmp_path, monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        extrair,
        "baixar_ano",
        lambda ano, pasta, forcar=False: chamadas.append((ano, forcar)) or pasta / f"{ano}.csv",
    )

    arquivos = extrair.extrair(range(2022, 2025), tmp_path)

    assert chamadas == [(2022, False), (2023, False), (2024, True)]
    assert [a.name for a in arquivos] == ["2022.csv", "2023.csv", "2024.csv"]


def test_extrair_sem_forcar_respeita_o_cache(tmp_path, monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        extrair, "baixar_ano", lambda ano, pasta, forcar=False: chamadas.append(forcar) or pasta
    )

    extrair.extrair(range(2023, 2025), tmp_path, forcar_ultimo=False)

    assert chamadas == [False, False]
