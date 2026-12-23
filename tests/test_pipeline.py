import http.client
import io
import urllib.error
from datetime import date

import pytest

from pipeline import extrair, feriados


@pytest.mark.parametrize(
    ("ano", "esperado"),
    [
        (2016, date(2016, 3, 27)),
        (2019, date(2019, 4, 21)),
        (2024, date(2024, 3, 31)),
        (2025, date(2025, 4, 20)),
    ],
)
def test_pascoa(ano, esperado):
    assert feriados.pascoa(ano) == esperado


def test_feriados_moveis_dependem_da_pascoa():
    lista = {nome: data for data, nome, _ in feriados.feriados(2025)}

    assert lista["Carnaval (terça)"] == date(2025, 3, 4)
    assert lista["Sexta-feira Santa"] == date(2025, 4, 18)
    assert lista["Corpus Christi"] == date(2025, 6, 19)


def test_consciencia_negra_so_vira_feriado_nacional_em_2024():
    nomes = lambda ano: {nome for _, nome, _ in feriados.feriados(ano)}  # noqa: E731

    assert "Consciência Negra" not in nomes(2023)
    assert "Consciência Negra" in nomes(2024)


def test_seed_de_feriados(tmp_path):
    destino = tmp_path / "feriados.csv"

    total = feriados.gerar_seed(range(2016, 2026), destino)

    linhas = destino.read_text(encoding="utf-8").splitlines()
    assert linhas[0] == "data,nome,tipo"
    assert len(linhas) == total + 1
    assert total == 10 * 12 + 2  # 12 por ano + Consciência Negra em 2024 e 2025


CSV_OK = "\n".join([extrair.COLUNAS_ESPERADAS, "N;NORTE;2024-01-01 00:00:00;6539.56", ""]).encode()


class ServidorFalso:
    def __init__(self, conteudo: bytes):
        self.conteudo = conteudo
        self.urls: list[str] = []

    def __call__(self, url, timeout):
        self.urls.append(url)
        return io.BytesIO(self.conteudo)


def test_baixa_o_ano_e_confere_o_cabecalho(tmp_path):
    servidor = ServidorFalso(CSV_OK)

    destino = extrair.baixar_ano(2024, tmp_path, abrir=servidor)

    assert destino.read_bytes() == CSV_OK
    assert servidor.urls == [extrair.URL.format(ano=2024)]
    assert not list(tmp_path.glob("*.parcial"))


def test_nao_baixa_de_novo_o_que_ja_existe(tmp_path):
    (tmp_path / "CURVA_CARGA_2024.csv").write_bytes(CSV_OK)
    servidor = ServidorFalso(CSV_OK)

    extrair.baixar_ano(2024, tmp_path, abrir=servidor)

    assert servidor.urls == []


def test_layout_diferente_interrompe_sem_deixar_arquivo(tmp_path):
    servidor = ServidorFalso(b"coluna_nova;outra\n1;2\n")

    with pytest.raises(ValueError, match="mudou o layout"):
        extrair.baixar_ano(2024, tmp_path, abrir=servidor)

    assert list(tmp_path.iterdir()) == []


def test_arquivo_vazio_tem_erro_claro(tmp_path):
    with pytest.raises(ValueError, match="arquivo vazio"):
        extrair.baixar_ano(2024, tmp_path, abrir=ServidorFalso(b""))

    assert list(tmp_path.iterdir()) == []


class ServidorInstavel(ServidorFalso):
    """Falha nas primeiras chamadas com o erro dado e depois responde normalmente."""

    def __init__(self, conteudo: bytes, falhas: list[Exception]):
        super().__init__(conteudo)
        self.falhas = list(falhas)

    def __call__(self, url, timeout):
        self.urls.append(url)
        if self.falhas:
            raise self.falhas.pop(0)
        return io.BytesIO(self.conteudo)


def erro_http(codigo: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://ons", codigo, "erro", {}, None)


def test_repete_o_download_em_falha_passageira(tmp_path):
    servidor = ServidorInstavel(CSV_OK, [urllib.error.URLError("timeout"), erro_http(503)])
    esperas: list[float] = []

    destino = extrair.baixar_ano(2024, tmp_path, abrir=servidor, esperar=esperas.append)

    assert destino.read_bytes() == CSV_OK
    assert len(servidor.urls) == 3
    assert esperas == [2, 4]


def test_repete_quando_a_conexao_cai_no_meio_do_arquivo(tmp_path):
    class RespostaCortada(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"id_sub", 1000)

    respostas = [RespostaCortada(), io.BytesIO(CSV_OK)]
    esperas: list[float] = []

    destino = extrair.baixar_ano(
        2024, tmp_path, abrir=lambda url, timeout: respostas.pop(0), esperar=esperas.append
    )

    assert destino.read_bytes() == CSV_OK
    assert esperas == [2]


def test_nao_repete_erro_http_do_cliente(tmp_path):
    servidor = ServidorInstavel(CSV_OK, [erro_http(404)])

    with pytest.raises(urllib.error.HTTPError):
        extrair.baixar_ano(2024, tmp_path, abrir=servidor, esperar=lambda _: None)

    assert len(servidor.urls) == 1


def test_desiste_depois_do_limite_de_tentativas(tmp_path):
    falhas = [urllib.error.URLError("fora do ar")] * extrair.TENTATIVAS
    servidor = ServidorInstavel(CSV_OK, falhas)

    with pytest.raises(urllib.error.URLError):
        extrair.baixar_ano(2024, tmp_path, abrir=servidor, esperar=lambda _: None)

    assert len(servidor.urls) == extrair.TENTATIVAS
    assert list(tmp_path.iterdir()) == []
