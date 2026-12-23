"""El dinero como criterio de preferencia no pide un importe; preguntar una cantidad, si."""
from __future__ import annotations

import pytest


@pytest.mark.parametrize("q", [
    "Que prefiere cuando chocan rapidez, coste y calidad",
    "¿Qué pesa más, el precio o la calidad?",
    "priorizamos coste o velocidad",
    "what matters more, cost or quality",
    "do we prefer speed over cost",
])
def test_preferencia_no_pide_importe(motor, q):
    assert motor.tipo_pedido(q) == "" and motor.subtipo_pedido(q) == ""


@pytest.mark.parametrize("q", [
    "cuanto cuesta el sello de calidad",
    "que precio tiene la caja de calidad que prefiere Ana",
    "cual es el coste del envio con prioridad y seguridad",
    "precio del control de calidad",
    "coste de la revision de seguridad",
    "tarifa que prefiere el cliente",
    "what is the cost of the quality audit we prefer",
    "how much does the priority safety check cost",
])
def test_una_cantidad_sigue_pidiendo_importe(motor, q):
    assert motor.tipo_pedido(q) == "cifra" and motor.subtipo_pedido(q) == "importe"


def test_encuentra_la_preferencia_aunque_se_nombre_el_coste(proyecto, motor):
    rec = motor.add_decision(proyecto, title="Cuando chocan rapidez, coste y calidad",
                             decision="Primero rapidez, siempre que la calidad sea suficiente",
                             why="lo dijo el usuario", git=False)
    r = motor.ask(proyecto, "Que prefiere cuando chocan rapidez, coste y calidad")
    assert (r.get("top") or {}).get("id") == rec["id"]
