"""Pruebas de captura continua (#1), borrador cifrado en nube, lecciones al arrancar y limpiador simple."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import certeza
from ingesta import captura
import registro


def _crear_proyecto(tmp_path: Path, nombre: str = "proy") -> Path:
    root = tmp_path / nombre
    (root / "memoria" / "notas").mkdir(parents=True, exist_ok=True)
    (root / "memoria" / "estado.md").write_text("# Estado\n", encoding="utf-8")
    (root / "memoria" / "lecciones.md").write_text("# Lecciones\n", encoding="utf-8")
    (root / "memoria" / "decisiones.jsonl").write_text("", encoding="utf-8")
    return root


class _BackendMemoria:
    def __init__(self) -> None:
        self.objetos: dict[tuple[str, str], bytes] = {}

    def subir(self, rid: str, nombre: str, datos: bytes) -> None:
        self.objetos[(rid, nombre)] = bytes(datos)

    def listar(self, rid: str) -> list[dict]:
        return [{"nombre": n} for r, n in self.objetos if r == rid]

    def bajar(self, rid: str, nombre: str) -> bytes | None:
        return self.objetos.get((rid, nombre))


def test_prueba_estrella_corte_a_mitad_y_continuidad_en_otra_ia(tmp_path: Path):
    """Corrige un acuerdo a mitad de chat, corta antes de acabar, reabre en otra IA:
    ve la correccion con fuente, sin duplicados y sin pisar la decision vigente."""
    root = _crear_proyecto(tmp_path)
    m = registro.cargar_motor()
    vig_id = m.add_decision(root, title="tarifa base", decision="80 EUR", why="acuerdo inicial 2026-12-01", git=False)["id"]

    # Chat en Claude con 1 mensaje de correccion + 1 linea JSON truncada (cierre brusco)
    log_claude = tmp_path / "claude-session-1.jsonl"
    linea_ok = json.dumps({
        "type": "user",
        "timestamp": "2026-12-20T18:10:00Z",
        "message": {"content": "Oye, la tarifa base mejor dejala en 85 EUR desde marzo, salvo en la sede norte"},
    })
    linea_rota = '{"type":"assistant","timestamp":"2026-12-20T18:10:05Z","message":{"content":"Entend'
    log_claude.write_text(linea_ok + "\n" + linea_rota, encoding="utf-8")

    r1 = captura.capturar_archivo(root, log_claude, origen="claude")
    assert r1["ok"] is True
    assert r1["nuevos"] == 1

    # Reabrir desde otra IA: la continuidad muestra la correccion provisional y la decision oficial sigue siendo 80 EUR
    cont = captura.resumen_continuidad(root)
    assert "85 EUR" in cont
    assert "sede norte" in cont
    assert "provisional" in cont.lower()
    assert "80 EUR" in (root / "memoria" / "decisiones.jsonl").read_text(encoding="utf-8")

    # Se completa la linea cortada + se relee: recupera sin duplicar el mensaje 1
    log_claude.write_text(
        linea_ok + "\n" + json.dumps({
            "type": "assistant",
            "timestamp": "2026-12-20T18:10:06Z",
            "message": {"content": "Entendido, 85 EUR desde marzo salvo sede norte."},
        }) + "\n",
        encoding="utf-8",
    )
    r2 = captura.capturar_archivo(root, log_claude, origen="claude")
    assert r2["nuevos"] == 1
    ev_usuario = [e for e in captura.leer_eventos_borrador(root) if e["rol"] == "usuario"]
    assert len(ev_usuario) == 1

    # Al limpiar con Libertad B: contradice la decision vigente -> NO la pisa, crea contradiccion
    prep = captura.preparar_limpieza(root)
    assert prep["hay_pendientes"] is True
    ap = captura.aplicar_limpieza(
        root,
        {
            "decisiones": [
                {"tema": "tarifa base", "decision": "85 EUR desde marzo salvo sede norte", "motivo": "cambio en chat"},
                {"tema": "horario soporte", "decision": "9 a 18 CET", "motivo": "nuevo acuerdo"},
            ],
            "lecciones": [{"texto": "Comprobar permisos antes de publicar en Windows"}],
        },
        hashes=prep["hashes"],
        origen="claude",
    )
    assert len(ap["contradicciones"]) == 1
    assert len(ap["guardadas"]) == 1
    assert ap["lecciones"] == 1

    # La decision vigente sigue en 80 EUR hasta aprobacion explicita
    vig = captura._decisiones_vigentes(root)
    tarifa_vig = [d for d in vig if d["tema"] == "tarifa base"]
    assert len(tarifa_vig) == 1 and tarifa_vig[0]["decision"] == "80 EUR"

    # Aprobar contradiccion -> hace supersede limpio
    cid = ap["contradicciones"][0]["id"]
    res_c = captura.resolver_contradiccion(root, cid, "aprobar")
    assert res_c["ok"] is True
    vig2 = captura._decisiones_vigentes(root)
    assert any(d["decision"].startswith("85 EUR") for d in vig2)
    assert not any(d["id"] == vig_id for d in vig2)

    # Deshacer en 1 clic la decision guardada automaticamente
    op_id = ap["guardadas"][0]["op_id"]
    und = captura.deshacer_auto(root, op_id)
    assert und["ok"] is True
    assert not any(d["tema"] == "horario soporte" for d in captura._decisiones_vigentes(root))


def test_herramientas_secretos_y_razonamiento_opcional(tmp_path: Path):
    """Herramientas se resumen en 1 linea, secretos se filtran, razonamiento apagado por defecto pero activable."""
    root = _crear_proyecto(tmp_path)
    log = tmp_path / "claude-tools.jsonl"
    volcado_gigante = "X" * 5000
    lineas = [
        {
            "type": "assistant",
            "timestamp": "2026-12-20T18:20:00Z",
            "message": {
                "content": [
                    {"type": "thinking", "thinking": "Dudo entre opcion A y opcion B internamente"},
                    {"type": "tool_use", "name": "run_command", "input": {"CommandLine": "pytest -q"}},
                ]
            },
        },
        {
            "type": "user",
            "timestamp": "2026-12-20T18:20:02Z",
            "message": {
                "content": [
                    {"type": "tool_result", "is_error": True, "content": "PermissionError: acceso denegado " + volcado_gigante}
                ]
            },
        },
        {
            "type": "user",
            "timestamp": "2026-12-20T18:20:05Z",
            "message": {"content": "Mi clave es sk-1234567890abcdefghijklmnop no la guardes"},
        },
    ]
    log.write_text("\n".join(json.dumps(x) for x in lineas) + "\n", encoding="utf-8")

    # 1. Por defecto: SIN razonamiento interno, herramientas compactas, secreto filtrado
    r1 = captura.capturar_archivo(root, log, origen="claude")
    assert r1["secretos_filtrados"] >= 1
    evs = captura.leer_eventos_borrador(root)
    assert not any(e["rol"] == "razonamiento" for e in evs)
    herrs = [e for e in evs if e["rol"] == "herramienta"]
    assert len(herrs) == 2
    assert all(len(e["texto"]) <= 200 for e in herrs)
    assert all("sk-1234567890" not in e["texto"] for e in evs)

    # 2. Activando razonamiento interno en otra sesion: SI se incluye acotado
    log2 = tmp_path / "claude-raz.jsonl"
    log2.write_text(json.dumps(lineas[0]) + "\n", encoding="utf-8")
    captura.guardar_config(root, {"incluir_razonamiento": True})
    captura.capturar_archivo(root, log2, origen="claude")
    evs2 = captura.leer_eventos_borrador(root)
    assert any(e["rol"] == "razonamiento" and "opcion A" in e["texto"] for e in evs2)


def test_borradores_cifrados_en_nube_entre_dos_equipos_y_arranque_con_lecciones(tmp_path: Path):
    """Equipo A sube borrador cifrado; Equipo B lo baja sin conflictos y lo ve al arrancar junto a lecciones.md."""
    root_a = _crear_proyecto(tmp_path, "equipo_a")
    root_b = _crear_proyecto(tmp_path, "equipo_b")
    backend = _BackendMemoria()
    clave = "clave-prueba-e2ee-borradores-2026"

    # Equipo A captura un mensaje y sube su borrador cifrado
    log_a = tmp_path / "sesion_a.jsonl"
    log_a.write_text(
        json.dumps({"role": "user", "content": "Cambiar fecha de entrega al 2026-12-28", "timestamp": "2026-12-20T18:30:00Z"}) + "\n",
        encoding="utf-8",
    )
    captura.capturar_archivo(root_a, log_a, origen="codex", equipo="pc-casa")
    up = captura.sincronizar_borradores_nube(root_a, direccion="subir", equipo="pc-casa", backend_override=backend, rid_override="proy1", clave_override=clave)
    assert up["estado"] == "ok" and up["subidos"] == 1
    # Comprobar que en el backend remoto esta cifrado (no aparece texto en claro)
    raw_remoto = next(iter(backend.objetos.values()))
    assert b"2026-12-28" not in raw_remoto

    # Equipo B baja borradores y añade una leccion real
    down = captura.sincronizar_borradores_nube(root_b, direccion="bajar", backend_override=backend, rid_override="proy1", clave_override=clave)
    assert down["estado"] == "ok" and down["bajados"] == 1
    lecc_b = root_b / "memoria" / "lecciones.md"
    lecc_b.write_text("# Lecciones\n\n- 2026-12-20: Nunca usar && en PowerShell 5.1.\n", encoding="utf-8")

    # Al arrancar (mismo camino que session-start) Equipo B recibe AMBOS: lecciones vigentes + continuidad reciente
    m = registro.cargar_motor()
    arr = m._arranque_con_extensiones(root_b)
    avisos_txt = "\n".join(arr["avisos"])
    assert "LECCIONES VIGENTES" in avisos_txt
    assert "PowerShell 5.1" in avisos_txt
    assert "CONTINUIDAD RECIENTE" in avisos_txt
    assert "2026-12-28" in avisos_txt
