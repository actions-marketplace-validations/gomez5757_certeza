"""Pruebas de #3: concurrencia en buzon (limite 4 KB, op_id, secretos) y estado condicional (If-Match)."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

import certeza


def _crear_proyecto(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    (proj / "memoria" / "notas").mkdir(parents=True)
    (proj / "memoria" / "estado.md").write_text("# Estado\n\nInicial.\n", encoding="utf-8")
    (proj / "memoria" / "lecciones.md").write_text("# Lecciones\n", encoding="utf-8")
    return proj


def test_update_state_condicional_y_barrera_concurrencia(tmp_path: Path) -> None:
    m = certeza.motor()
    proj = _crear_proyecto(tmp_path)
    rev0 = m.estado_revision(proj)
    assert len(rev0) == 64

    # Carrera de 6 hilos con la misma revision esperada: exactamente 1 gana y 5 reciben EstadoEnConflicto
    barrera = threading.Barrier(6)
    ganadores: list[int] = []
    conflictos: list[int] = []
    lock = threading.Lock()

    def trabajador(i: int) -> None:
        barrera.wait()
        try:
            m.update_state(proj, f"# Estado\n\nActualizado por hilo {i}.\n", rev0)
            with lock:
                ganadores.append(i)
        except m.EstadoEnConflicto as exc:
            assert exc.actual_rev != rev0
            with lock:
                conflictos.append(i)

    hilos = [threading.Thread(target=trabajador, args=(i,)) for i in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert len(ganadores) == 1
    assert len(conflictos) == 5

    # Con la nueva revision si permite actualizar
    rev1 = m.estado_revision(proj)
    res = m.update_state(proj, "# Estado\n\nPaso 2.\n", rev1)
    assert res["ok"] is True
    assert res["revision"] != rev1


def test_update_state_limites_unicode_y_secretos(tmp_path: Path) -> None:
    m = certeza.motor()
    proj = _crear_proyecto(tmp_path)
    rev = m.estado_revision(proj)

    # Exactamente 4096 bytes con caracteres multibyte UTF-8 -> permitido
    justo = "á" * 2048  # 4096 bytes UTF-8
    assert len(justo.encode("utf-8")) == 4096
    res = m.update_state(proj, justo, rev)
    assert res["bytes"] == 4096

    # 4097 bytes -> rechazado
    with pytest.raises(ValueError, match="limite"):
        m.update_state(proj, justo + "x", res["revision"])

    # Secreto -> rechazado
    with pytest.raises(ValueError, match="secreto"):
        m.update_state(proj, "TOKEN=ghp_1234567890abcdefghijklmnopqrstuvwxyz1234\n", res["revision"])


def test_inbox_idempotencia_op_id_y_limite_4kb_sin_truncar(tmp_path: Path) -> None:
    m = certeza.motor()
    proj = _crear_proyecto(tmp_path)

    # op_id idempotente
    p1 = m.inbox_add(proj, "codex", "Plan", "Avance A", op_id="op-1")
    p2 = m.inbox_add(proj, "codex", "Plan", "Avance A", op_id="op-1")
    assert p1 == p2

    # mismo op_id con contenido distinto -> conflicto
    with pytest.raises(m.ClaveEnConflicto):
        m.inbox_add(proj, "codex", "Plan", "Avance B distinto", op_id="op-1")

    # secreto en inbox_add -> bloqueado
    with pytest.raises(ValueError, match="secreto"):
        m.inbox_add(proj, "codex", "Plan", "ghp_1234567890abcdefghijklmnopqrstuvwxyz1234")

    # Llenar estado.md casi hasta 4096 bytes y probar inbox_flush sin truncar
    estado_path = proj / "memoria" / "estado.md"
    estado_path.write_text("# Estado\n" + ("a" * 3900) + "\n", encoding="utf-8")
    m.inbox_add(proj, "agente1", "Sec", "Texto corto que cabe")
    m.inbox_add(proj, "agente2", "Sec", "Texto largo " + ("z" * 250))

    integrados = m.inbox_flush(proj)
    assert integrados >= 1
    assert len(estado_path.read_bytes()) <= 4096
    # El aviso que no cupo sigue en inbox/ sin haberse borrado ni truncado
    restantes = list((proj / "memoria" / ".mem" / "inbox").glob("*.md"))
    assert len(restantes) >= 1
