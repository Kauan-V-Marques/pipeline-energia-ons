import pytest

from pipeline.__main__ import main


def test_intervalo_de_anos_invertido_e_rejeitado(capsys):
    with pytest.raises(SystemExit) as erro:
        main(["--inicio", "2025", "--fim", "2020", "--sem-download"])

    assert erro.value.code == 2
    assert "não pode ser maior que --fim" in capsys.readouterr().err
