"""Pruebas de #5: perfiles aislados por organizacion+user_id, supersede, bloqueo sensible y supresion operativa."""
from __future__ import annotations

from conftest import auth


def test_perfiles_aislamiento_supersede_y_supresion(servidor) -> None:
    cli, _, _, k = servidor
    k_a_w, k_a_r = k["a_escritura"], k["a_lectura"]
    k_b_r = k["b_escritura"]

    # 1. Consultar un usuario inexistente devuelve sin_resultados
    r0 = cli.post("/v1/users/alice/ask", json={"clave": "idioma"}, headers=auth(k_a_r))
    assert r0.status_code == 200
    assert r0.json()["estado"] == "sin_resultados"

    # 2. Clave de solo lectura no puede escribir ni borrar
    assert cli.post("/v1/users/alice/remember", json={"clave": "idioma", "valor": "es"},
                    headers=auth(k_a_r)).status_code == 403
    assert cli.delete("/v1/users/alice", headers=auth(k_a_r)).status_code == 403

    # 3. Guardar preferencia + nota en org-a para alice
    r1 = cli.post("/v1/users/alice/remember",
                  json={"clave": "idioma", "valor": "es",
                        "nota": "Prefiere entregas por la manana antes de las 11:00."},
                  headers=auth(k_a_w))
    assert r1.status_code == 200, r1.text
    assert r1.json()["version"] == 1

    # 4. Aislamiento total: org-b consulta a su propia "alice" y NO ve nada de org-a
    rb = cli.post("/v1/users/alice/ask", json={"clave": "idioma"}, headers=auth(k_b_r))
    assert rb.status_code == 200 and rb.json()["estado"] == "sin_resultados"
    rb_q = cli.post("/v1/users/alice/ask", json={"q": "entregas por la manana"}, headers=auth(k_b_r))
    assert rb_q.status_code == 200 and rb_q.json()["estado"] == "sin_resultados"

    # 5. Conflicto de version (412) si expected_version no coincide; supersede automatico si coincide
    r_conf = cli.post("/v1/users/alice/remember",
                      json={"clave": "idioma", "valor": "en", "expected_version": 0},
                      headers=auth(k_a_w))
    assert r_conf.status_code == 412
    r2 = cli.post("/v1/users/alice/remember",
                  json={"clave": "idioma", "valor": "en", "expected_version": 1},
                  headers=auth(k_a_w))
    assert r2.status_code == 200
    assert r2.json()["version"] == 2 and r2.json()["sustituyo"] == 1

    # Lectura exacta devuelve la v2 y ask encuentra la nota
    ra_pref = cli.post("/v1/users/alice/ask", json={"clave": "idioma"}, headers=auth(k_a_r))
    assert ra_pref.json()["preferencia"]["valor"] == "en"
    ra_q = cli.post("/v1/users/alice/ask", json={"q": "entregas por la manana"}, headers=auth(k_a_r))
    assert "11:00" in ra_q.json()["texto"]

    # 6. Categorias clinicas/sensibles y secretos bloqueados
    assert cli.post("/v1/users/alice/remember",
                    json={"clave": "diagnostico", "valor": "asma"},
                    headers=auth(k_a_w)).status_code == 403
    assert cli.post("/v1/users/alice/remember",
                    json={"clave": "token_app", "valor": "ghp_1234567890abcdefghijklmnopqrstuvwxyz1234"},
                    headers=auth(k_a_w)).status_code == 422

    # 7. Supresion operativa completa + recibo honesto
    r_del = cli.delete("/v1/users/alice", headers=auth(k_a_w))
    assert r_del.status_code == 200
    recibo = r_del.json()
    assert recibo["ok"] is True and recibo["existia"] is True and recibo["purgado"] is True
    assert recibo["respaldos_externos"] == "no_cubiertos_automaticamente"
    assert "no constituye certificacion juridica" in recibo["aviso"]

    # Tras borrar, ya no consta nada
    r_post = cli.post("/v1/users/alice/ask", json={"clave": "idioma"}, headers=auth(k_a_r))
    assert r_post.json()["estado"] == "sin_resultados"
