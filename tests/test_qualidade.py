import json

from pipeline import qualidade


def test_resumo_dos_resultados_do_dbt(tmp_path):
    caminho = tmp_path / "run_results.json"
    caminho.write_text(
        json.dumps(
            {
                "metadata": {"generated_at": "2026-01-01T00:00:00Z"},
                "elapsed_time": 3.21,
                "results": [
                    {"unique_id": "model.energia.a", "status": "success"},
                    {"unique_id": "model.energia.b", "status": "success"},
                    {"unique_id": "test.energia.t1", "status": "pass", "failures": 0},
                    {"unique_id": "test.energia.t2", "status": "warn", "failures": 3},
                    {"unique_id": "seed.energia.s", "status": "success"},
                ],
            }
        ),
        encoding="utf-8",
    )

    resumo = qualidade.resultados_dbt(caminho)

    assert resumo["modelos"] == 2
    assert resumo["testes"] == {"pass": 1, "warn": 1}
    assert resumo["duracao_s"] == 3.2
    assert resumo["problemas"] == [{"no": "test.energia.t2", "status": "warn", "falhas": 3}]


def test_sem_run_results(tmp_path):
    assert qualidade.resultados_dbt(tmp_path / "nada.json") == {}
