"""Perfiles aislados por (espacio_organizacion, user_id) y supresion operativa en certeza-server.

- Cada pareja (espacio_org, user_id) se mapea a un subespacio opaco aislado: dos organizaciones con el mismo
  user_id nunca comparten datos, cachés ni resultados.
- Una consulta (`ask`) sobre un perfil inexistente nunca crea archivos ni bases vacias.
- Preferencias explicitas tipadas con control de version (`expected_version`) y `supersede` automatico al
  actualizar una clave; categorias clinicas/sensibles bloqueadas por defecto en este piloto.
- Supresion operativa (`borrar`): purga base SQLite, WAL/SHM y temporales del subespacio y devuelve un
  recibo honesto de alcance y restos (nunca promete certificacion juridica RGPD/AEPD automatica).
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .motor_ref import motor

USER_ID_RE = re.compile(r"^[a-zA-Z0-9._:@-]{1,128}$")
CLAVE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
CLAVES_SENSIBLES = frozenset({
    "diagnostico", "historial_clinico", "medicacion", "alergia_medica", "salud", "enfermedad",
    "diagnosis", "medical_history", "health", "biometria", "biometric", "dni", "pasaporte", "iban",
})
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class ErrorPerfil(RuntimeError):
    def __init__(self, code: str, detalle: str = ""):
        super().__init__(detalle or code)
        self.code = code
        self.detalle = detalle


def _lock_para(clave: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lk = _LOCKS.get(clave)
        if lk is None:
            lk = threading.Lock()
            _LOCKS[clave] = lk
        return lk


def validar_user_id(user_id: str) -> str:
    u = str(user_id or "").strip()
    if not USER_ID_RE.fullmatch(u) or ".." in u:
        raise ErrorPerfil("INVALID_ARGUMENT", "user_id invalido")
    return u


def espacio_opaco(espacio_org: str, user_id: str) -> str:
    return hashlib.sha256(f"{espacio_org}:{user_id}".encode("utf-8")).hexdigest()[:24]


def _dir_perfil(datos_dir: Path, espacio_org: str, user_id: str) -> tuple[Path, str]:
    uid = validar_user_id(user_id)
    opaco = espacio_opaco(espacio_org, uid)
    return datos_dir / "perfiles" / espacio_org / opaco, opaco


def _asegurar_esquema(conn: sqlite3.Connection, m) -> None:
    m.ensure_schema(conn)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS perfil_prefs (
            clave TEXT NOT NULL, version INTEGER NOT NULL, valor TEXT NOT NULL,
            procedencia TEXT NOT NULL, estado TEXT NOT NULL, actualizado TEXT NOT NULL,
            PRIMARY KEY (clave, version)
        )"""
    )


def _abrir(db_path: Path, m, *, crear: bool) -> sqlite3.Connection | None:
    if not crear and not db_path.exists():
        return None
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    _asegurar_esquema(conn, m)
    return conn


def remember(datos_dir: Path, espacio_org: str, user_id: str, *, clave: str = "", valor: str = "",
             nota: str = "", procedencia: str = "api", expected_version: int | None = None) -> dict:
    m = motor
    d, opaco = _dir_perfil(datos_dir, espacio_org, user_id)
    clave_l = str(clave or "").strip().lower()
    valor_l = str(valor or "").strip()
    nota_l = str(nota or "").strip()
    if not clave_l and not nota_l:
        raise ErrorPerfil("INVALID_ARGUMENT", "indica clave+valor o nota")
    if clave_l:
        if not CLAVE_RE.fullmatch(clave_l):
            raise ErrorPerfil("INVALID_ARGUMENT", "clave de preferencia invalida")
        if clave_l in CLAVES_SENSIBLES:
            raise ErrorPerfil("FORBIDDEN", "las categorias clinicas/sensibles estan excluidas de este piloto")
        if not valor_l or len(valor_l) > 800:
            raise ErrorPerfil("INVALID_ARGUMENT", "valor vacio o demasiado largo")
        if m.secret_lines(valor_l.replace("\x00", "")):
            raise ErrorPerfil("SECRET_BLOCKED", "el valor parece contener un secreto")
    if nota_l:
        if len(nota_l) > 16000:
            raise ErrorPerfil("TOO_LARGE", "nota demasiado larga")
        if m.secret_lines(nota_l.replace("\x00", "")):
            raise ErrorPerfil("SECRET_BLOCKED", "la nota parece contener un secreto")

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _lock_para(f"{espacio_org}:{opaco}"):
        conn = _abrir(d / "perfil.sqlite", m, crear=True)
        assert conn is not None
        try:
            res: dict = {"ok": True, "espacio_opaco": opaco, "actualizado": ahora}
            if clave_l:
                row = conn.execute(
                    "SELECT version, valor FROM perfil_prefs WHERE clave = ? AND estado = 'vigente' "
                    "ORDER BY version DESC LIMIT 1",
                    (clave_l,),
                ).fetchone()
                actual_v = int(row[0]) if row else 0
                if expected_version is not None and int(expected_version) != actual_v:
                    raise ErrorPerfil("REVISION_CONFLICT", f"version esperada {expected_version}, actual {actual_v}")
                nueva_v = actual_v + 1
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if row is not None:
                        conn.execute(
                            "UPDATE perfil_prefs SET estado = 'superseded' WHERE clave = ? AND estado = 'vigente'",
                            (clave_l,),
                        )
                    conn.execute(
                        "INSERT INTO perfil_prefs VALUES (?,?,?,?,?,?)",
                        (clave_l, nueva_v, valor_l, procedencia[:120], "vigente", ahora),
                    )
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                res.update({"clave": clave_l, "valor": valor_l, "version": nueva_v, "sustituyo": actual_v or None})
                # Indexar la preferencia vigente en FTS para que ask tambien la encuentre
                md_pref = f"---\ntitle: Preferencia {clave_l}\nconfirmada: {ahora[:10]}\nfuente: {procedencia}\n---\n{clave_l}: {valor_l}\n"
                raw = md_pref.encode("utf-8")
                rel = f"memoria/notas/pref-{clave_l}.md"
                m.index_verified(conn, d, [(rel, "nota", raw, hashlib.sha256(raw).hexdigest(), time.time_ns(), len(raw))], [])

            if nota_l:
                h_nota = hashlib.sha256(nota_l.encode("utf-8")).hexdigest()[:12]
                rel = f"memoria/notas/nota-{h_nota}.md"
                md_nota = f"---\ntitle: Nota {h_nota}\nconfirmada: {ahora[:10]}\nfuente: {procedencia}\n---\n{nota_l}\n"
                raw = md_nota.encode("utf-8")
                m.index_verified(conn, d, [(rel, "nota", raw, hashlib.sha256(raw).hexdigest(), time.time_ns(), len(raw))], [])
                res["nota_id"] = h_nota
            return res
        finally:
            conn.close()


def ask_perfil(datos_dir: Path, espacio_org: str, user_id: str, *, q: str = "", clave: str = "",
               alts: list[str] | None = None) -> dict:
    m = motor
    d, opaco = _dir_perfil(datos_dir, espacio_org, user_id)
    clave_l = str(clave or "").strip().lower()
    q_l = str(q or "").strip()
    if not clave_l and not q_l:
        raise ErrorPerfil("INVALID_ARGUMENT", "indica q o clave")
    with _lock_para(f"{espacio_org}:{opaco}"):
        conn = _abrir(d / "perfil.sqlite", m, crear=False)
        if conn is None:
            return {"espacio_opaco": opaco, "estado": "sin_resultados", "texto": "Sin resultados.", "preferencia": None}
        try:
            if clave_l:
                row = conn.execute(
                    "SELECT version, valor, procedencia, actualizado FROM perfil_prefs "
                    "WHERE clave = ? AND estado = 'vigente' ORDER BY version DESC LIMIT 1",
                    (clave_l,),
                ).fetchone()
                if row is None:
                    return {"espacio_opaco": opaco, "estado": "sin_resultados", "texto": "No consta.", "preferencia": None}
                pref = {"clave": clave_l, "valor": row[1], "version": row[0], "procedencia": row[2], "actualizado": row[3]}
                return {"espacio_opaco": opaco, "estado": "respuesta", "texto": f"{clave_l}: {row[1]}", "preferencia": pref}

            ctx = m.Ctx(d, conn=conn, cfg={}, db_key=f"perfil:{espacio_org}:{opaco}")
            out = m.ask_ctx(ctx, q_l, alts=alts or [], cache=True)
            return {
                "espacio_opaco": opaco,
                "estado": out.get("estado", "sin_resultados"),
                "texto": out.get("texto", "Sin resultados."),
                "candidatos": out.get("candidatos") or [],
            }
        finally:
            conn.close()


def borrar_perfil(datos_dir: Path, espacio_org: str, user_id: str, *, actor: str = "") -> dict:
    """Supresion operativa completa del subespacio del perfil con recibo honesto de alcance y restos."""
    d, opaco = _dir_perfil(datos_dir, espacio_org, user_id)
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _lock_para(f"{espacio_org}:{opaco}"):
        existia = d.exists()
        eliminados = 0
        if existia:
            for p in list(d.rglob("*")):
                if p.is_file():
                    eliminados += 1
            shutil.rmtree(d)
    return {
        "ok": True,
        "alcance": "servidor_local_perfil",
        "espacio_opaco": opaco,
        "existia": existia,
        "purgado": not d.exists(),
        "archivos_eliminados": eliminados,
        "fecha": ahora,
        "actor": actor[:120],
        "respaldos_externos": "no_cubiertos_automaticamente",
        "aviso": "Recibo operativo de supresion en este servidor; no constituye certificacion juridica RGPD/AEPD "
                 "ni cubre copias externas fuera de este servidor.",
    }
