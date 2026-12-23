"""Extração: baixa a curva de carga horária do bucket público do ONS (licença CC-BY)."""

import http.client
import logging
import time
import urllib.error
import urllib.request
from pathlib import Path

from pipeline import contrato

log = logging.getLogger("pipeline.extrair")

URL = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/curva-carga-ho/CURVA_CARGA_{ano}.csv"
COLUNAS_ESPERADAS = "id_subsistema;nom_subsistema;din_instante;val_cargaenergiahomwmed"
TENTATIVAS = 3


def _ler_com_tentativas(url: str, abrir, esperar=time.sleep, tentativas: int = TENTATIVAS) -> bytes:
    """Lê a URL repetindo em falhas de rede passageiras (espera 2s, 4s, ... entre tentativas).

    Erros HTTP 4xx (ex.: ano ainda não publicado) não são repetidos: tentar de novo não resolve.
    """
    for tentativa in range(1, tentativas + 1):
        try:
            with abrir(url, timeout=60) as resposta:
                return resposta.read()
        except urllib.error.HTTPError as erro:
            if erro.code < 500 or tentativa == tentativas:
                raise
            motivo = f"HTTP {erro.code}"
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as erro:
            # HTTPException cobre IncompleteRead: conexão que cai no meio do arquivo
            if tentativa == tentativas:
                raise
            motivo = str(erro)
        log.warning("Falha ao baixar %s (%s), tentativa %d/%d", url, motivo, tentativa, tentativas)
        esperar(2**tentativa)
    raise AssertionError("inalcançável")


def baixar_ano(
    ano: int, pasta: Path, forcar: bool = False, abrir=urllib.request.urlopen, esperar=time.sleep
) -> Path:
    """Baixa um ano (pula se já existe, a não ser que forcar=True) e confere o cabeçalho."""
    destino = pasta / f"CURVA_CARGA_{ano}.csv"
    if destino.exists() and not forcar:
        log.info("%s já existe, pulando", destino.name)
        return destino

    pasta.mkdir(parents=True, exist_ok=True)
    conteudo = _ler_com_tentativas(URL.format(ano=ano), abrir, esperar)

    texto = conteudo.decode("utf-8-sig")
    if not texto.strip():
        raise ValueError(f"{destino.name}: o ONS devolveu um arquivo vazio")
    cabecalho = texto.splitlines()[0].strip()
    if cabecalho != COLUNAS_ESPERADAS:
        raise ValueError(f"Formato inesperado em {ano}: {cabecalho!r}. O ONS mudou o layout?")
    # Row-level contract (types, subsystems, year, ranges). Year coverage is checked by the pipeline for
    # the whole folder, because the current year is legitimately incomplete.
    relatorio = contrato.validar_conteudo(texto, ano, destino.name, ano_completo=False)
    if not relatorio.valido:
        raise ValueError(
            f"{destino.name} viola o contrato dos dados brutos: {'; '.join(relatorio.violacoes)}"
        )

    # Grava em um temporário e renomeia: um download interrompido não deixa arquivo pela metade
    temporario = destino.with_suffix(".parcial")
    temporario.write_bytes(conteudo)
    temporario.replace(destino)
    log.info("%s baixado (%.1f MB)", destino.name, len(conteudo) / 1e6)
    return destino


def extrair(anos: range, pasta: Path, forcar_ultimo: bool = True) -> list[Path]:
    """O ano mais recente é sempre baixado de novo, porque o ONS continua atualizando."""
    return [baixar_ano(ano, pasta, forcar=forcar_ultimo and ano == anos[-1]) for ano in anos]
