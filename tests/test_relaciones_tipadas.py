"""Pruebas de #4: relaciones tipadas multi-salto con vigencia temporal [desde, hasta)."""
from __future__ import annotations

from pathlib import Path

import certeza


def _proyecto_relaciones(tmp_path: Path) -> Path:
    proj = tmp_path / "despacho"
    notas = proj / "memoria" / "notas"
    notas.mkdir(parents=True)
    (proj / "memoria" / "estado.md").write_text("# Estado\n", encoding="utf-8")
    (proj / "memoria" / "lecciones.md").write_text("# Lecciones\n", encoding="utf-8")

    (notas / "cliente-norte.md").write_text(
        "---\ntitle: Cliente Norte\nconfirmada: 2026-01-10\nfuente: CRM\n---\n"
        "rel: contrato -> [[Contrato 204]] | desde: 2025-01-01 | hasta: 2026-01-01\n"
        "rel: contrato -> [[Contrato 305]] | desde: 2026-01-01\n",
        encoding="utf-8",
    )
    (notas / "contrato-204.md").write_text(
        "---\ntitle: Contrato 204\nconfirmada: 2025-01-15\nfuente: Legal\n---\n"
        "rel: tarifa -> [[Tarifa Base 2025]] | desde: 2025-01-01 | hasta: 2026-01-01\n",
        encoding="utf-8",
    )
    (notas / "contrato-305.md").write_text(
        "---\ntitle: Contrato 305\nconfirmada: 2026-01-02\nfuente: Legal\n---\n"
        "rel: tarifa -> [[Tarifa 2026]] | desde: 2026-01-01\n",
        encoding="utf-8",
    )
    (notas / "tarifas.md").write_text(
        "---\ntitle: Tarifas\nconfirmada: 2026-01-02\nfuente: Finanzas\n---\n"
        "rel: Tarifa Base 2025 | importe -> 80 EUR/h | desde: 2025-01-01 | hasta: 2026-01-01\n"
        "rel: Tarifa 2026 | importe -> 95 EUR/h | desde: 2026-01-01\n",
        encoding="utf-8",
    )
    return proj


def test_recorrido_multisal_vigencia_y_reconstruccion(tmp_path: Path) -> None:
    m = certeza.motor()
    proj = _proyecto_relaciones(tmp_path)
    m.build_index(proj)

    # En marzo de 2025: Cliente Norte -> Contrato 204 -> Tarifa Base 2025 -> 80 EUR/h
    r2025 = m.relaciones_recorrer(proj, "Cliente Norte", saltos=4, vigente_en="2025-03-15")
    destinos_2025 = {c[-1]["destino"] for c in r2025["caminos"]}
    assert "80 EUR/h" in destinos_2025
    assert "95 EUR/h" not in destinos_2025
    assert r2025["conflictos"] == []
    assert r2025["incompleto"] is False

    # Extremo exacto hasta: 2026-01-01 es EXCLUSIVO para Contrato 204 e INCLUSIVO para Contrato 305
    r2026 = m.relaciones_recorrer(proj, "Cliente Norte", saltos=4, vigente_en="2026-01-01")
    destinos_2026 = {c[-1]["destino"] for c in r2026["caminos"]}
    assert "95 EUR/h" in destinos_2026
    assert "80 EUR/h" not in destinos_2026

    # Reconstruccion forzada produce exactamente los mismos caminos
    m.build_index(proj, force=True)
    r2026_force = m.relaciones_recorrer(proj, "Cliente Norte", saltos=4, vigente_en="2026-01-01")
    assert r2026_force["caminos"] == r2026["caminos"]


def test_ciclos_presupuesto_y_conflictos(tmp_path: Path) -> None:
    m = certeza.motor()
    proj = tmp_path / "ciclo"
    notas = proj / "memoria" / "notas"
    notas.mkdir(parents=True)
    (proj / "memoria" / "estado.md").write_text("# Estado\n", encoding="utf-8")
    (proj / "memoria" / "lecciones.md").write_text("# Lecciones\n", encoding="utf-8")
    (notas / "ciclo.md").write_text(
        "---\ntitle: Nodo A\n---\n"
        "rel: Nodo A | enlaza -> [[Nodo B]]\n"
        "rel: Nodo B | enlaza -> [[Nodo A]]\n"
        "rel: Nodo A | precio -> 50 EUR | desde: 2026-01-01\n"
        "rel: Nodo A | precio -> 70 EUR | desde: 2026-01-01\n",
        encoding="utf-8",
    )
    m.build_index(proj)
    res = m.relaciones_recorrer(proj, "Nodo A", saltos=5, vigente_en="2026-06-01")
    assert len(res["conflictos"]) == 1
    assert set(res["conflictos"][0]["valores"]) == {"50 EUR", "70 EUR"}

    # Presupuesto estricto marca incompleto sin colgarse
    res_lim = m.relaciones_recorrer(proj, "Nodo A", saltos=5, max_caminos=1)
    assert res_lim["incompleto"] is True
