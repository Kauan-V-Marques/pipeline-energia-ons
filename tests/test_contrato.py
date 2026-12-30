import json

import pytest

from pipeline import contrato, extrair
from pipeline.contrato import COLUNAS

CABECALHO = ";".join(COLUNAS)


def csv_de(*linhas: str) -> str:
    return "\n".join([CABECALHO, *linhas, ""])


def ano_inteiro(ano: int) -> str:
    """A complete year: 4 subsystems x every hour."""
    from datetime import datetime, timedelta

    linhas, instante = [], datetime(ano, 1, 1)
    while instante.year == ano:
        for sub in ("N", "NE", "S", "SE"):
            linhas.append(f"{sub};X;{instante:%Y-%m-%d %H:%M:%S};1000.5")
        instante += timedelta(hours=1)
    return csv_de(*linhas)


def test_arquivo_completo_respeita_o_contrato():
    relatorio = contrato.validar_conteudo(ano_inteiro(2023), 2023)

    assert relatorio.valido, relatorio.violacoes
    assert relatorio.linhas == 4 * 8760
    assert relatorio.cobertura == 1.0
    assert relatorio.ultimo_instante == "2023-12-31 23:00:00"


def test_variantes_de_instante_que_o_duckdb_le_sao_aceitas():
    conteudo = csv_de("N;NORTE;2024-01-01T01:00:00;1", "N;NORTE;2024-01-01 02:00;1")

    assert contrato.validar_conteudo(conteudo, 2024, ano_completo=False).valido


def test_valor_vazio_e_lacuna_tolerada_nao_viola():
    relatorio = contrato.validar_conteudo(csv_de("N;NORTE;2024-01-01 00:00:00;"), 2024, ano_completo=False)

    assert relatorio.valido
    assert relatorio.valores_vazios == 1


@pytest.mark.parametrize(
    ("linha", "trecho"),
    [
        ("XX;NOVO;2024-01-01 00:00:00;10", "subsistema desconhecido"),
        ("N;NORTE;2023-12-31 23:00:00;10", "instante fora de 2024"),
        ("N;NORTE;01/01/2024 00:00;10", "formato"),
        ("N;NORTE;2024-01-01 00:30:00;10", "hora cheia"),
        ("N;NORTE;2024-01-01 00:00:00;dez", "não numérica"),
        ("N;NORTE;2024-01-01 00:00:00;-5", "carga fora"),
        ("N;NORTE;2024-01-01 00:00:00;6539560", "carga fora"),
        ("N;NORTE;2024-01-01 00:00:00", "número de campos"),
    ],
)
def test_violacoes_por_linha(linha, trecho):
    relatorio = contrato.validar_conteudo(csv_de(linha), 2024, ano_completo=False)

    assert not relatorio.valido
    assert any(trecho in v for v in relatorio.violacoes), relatorio.violacoes


def test_ano_passado_truncado_viola_a_cobertura():
    metade = "\n".join(ano_inteiro(2023).splitlines()[: 4 * 4380])

    relatorio = contrato.validar_conteudo(metade, 2023)

    assert any("arquivo truncado" in v for v in relatorio.violacoes)
    assert relatorio.cobertura == pytest.approx(0.5, abs=0.01)
    # the same file is fine for the year still being published
    assert contrato.validar_conteudo(metade, 2023, ano_completo=False).valido


def test_cabecalho_e_arquivo_vazio():
    assert not contrato.validar_conteudo("a;b\n1;2\n", 2024).valido
    assert "sem linhas" in contrato.validar_conteudo(csv_de(), 2024, ano_completo=False).violacoes[0]


def test_exemplos_sao_limitados():
    linhas = [f"ZZ;X;2024-01-01 {h:02d}:00:00;1" for h in range(20)]

    violacao = contrato.validar_conteudo(csv_de(*linhas), 2024, ano_completo=False).violacoes[0]

    assert violacao.endswith(f"(+{20 - contrato.MAX_EXEMPLOS})")


def test_validar_pasta_exigir_e_salvar(tmp_path):
    (tmp_path / "CURVA_CARGA_2023.csv").write_text(ano_inteiro(2023), encoding="utf-8")
    (tmp_path / "CURVA_CARGA_2024.csv").write_text(csv_de("N;N;2024-01-01 00:00:00;1"), encoding="utf-8")

    relatorios = contrato.validar_pasta(tmp_path, range(2022, 2025), ano_corrente=2024)

    assert [r.valido for r in relatorios] == [False, True, True]
    assert relatorios[0].violacoes == ["arquivo ausente"]
    with pytest.raises(contrato.ContratoVioladoError, match="CURVA_CARGA_2022.csv: arquivo ausente"):
        contrato.exigir(relatorios)
    salvo = json.loads(contrato.salvar(relatorios, tmp_path / "out" / "c.json").read_text("utf-8"))
    assert [r["valido"] for r in salvo] == [False, True, True]


def test_cli_do_contrato(tmp_path):
    (tmp_path / "CURVA_CARGA_2023.csv").write_text(ano_inteiro(2023), encoding="utf-8")

    assert contrato.main(["--pasta", str(tmp_path), "--inicio", "2023", "--fim", "2023"]) == 0
    assert contrato.main(["--pasta", str(tmp_path), "--inicio", "2022", "--fim", "2023"]) == 1


def test_cli_do_contrato_rejeita_intervalo_invertido(tmp_path, capsys):
    with pytest.raises(SystemExit) as erro:
        contrato.main(["--pasta", str(tmp_path), "--inicio", "2024", "--fim", "2020"])

    assert erro.value.code == 2
    assert "não pode ser maior que --fim" in capsys.readouterr().err


class Servidor:
    def __init__(self, conteudo: bytes):
        self.conteudo = conteudo

    def __call__(self, url, timeout):
        import io

        return io.BytesIO(self.conteudo)


def test_download_que_viola_o_contrato_nao_e_gravado(tmp_path):
    conteudo = csv_de("N;NORTE;2024-01-01 00:00:00;abc").encode()

    with pytest.raises(ValueError, match="viola o contrato"):
        extrair.baixar_ano(2024, tmp_path, abrir=Servidor(conteudo))

    assert list(tmp_path.iterdir()) == []
