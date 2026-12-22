"""Consulta de solo lectura sobre cualquier carpeta existente sin crear memoria/ ni tocar nada dentro.

- 0 bytes escritos en la carpeta objetivo (funciona incluso en volumenes montados en solo lectura).
- Indice SQLite incremental fuera de la carpeta (~/.cache/certeza/externos/<hash>/index.sqlite), o en
  memoria con `--efimero` (tambien automatico si la cache caeria dentro de la propia carpeta).
- Ignora ocultos, enlaces/junctions, directorios de dependencias y archivos con secretos.
- Distingue explicitamente `indice_parcial` (archivos omitidos por permisos, tamano o falta de lector PDF)
  de "no consta".
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import sys
import time
from pathlib import Path

from comandos import raiz

EXT_TEXTO = frozenset({".md", ".txt", ".csv", ".tsv", ".json", ".jsonl"})
EXT_BINARIO = frozenset({".docx", ".xlsx", ".pdf"})
EXT_TODAS = EXT_TEXTO | EXT_BINARIO
DIRS_IGNORADOS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache"})
MAX_TEXTO = 5 * 1024 * 1024
MAX_BINARIO = 20 * 1024 * 1024
MAX_PROFUNDIDAD = 12
MAX_ARCHIVOS_DEF = 5000
_RESERVADOS = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                         *(f"LPT{i}" for i in range(1, 10)), "CONIN$", "CONOUT$"})
_NAME_SURROGATE = 0x20000000


class ErrorCarpeta(RuntimeError):
    pass


def _es_enlace(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_reparse_tag", 0) & _NAME_SURROGATE)


def _nombre_seguro(nombre: str) -> bool:
    if not nombre or nombre in (".", "..") or nombre.startswith((".", "~$")):
        return False
    if any(c in nombre for c in '<>:"/\\|?*') or any(ord(c) < 32 for c in nombre):
        return False
    if nombre.endswith((" ", ".")):
        return False
    return nombre.split(".", 1)[0].upper() not in _RESERVADOS


def _esta_dentro(hijo: Path, padre: Path) -> bool:
    h = os.path.normcase(os.path.abspath(str(hijo)))
    p = os.path.normcase(os.path.abspath(str(padre)))
    return h == p or h.startswith(p.rstrip(os.sep) + os.sep)


def validar_carpeta_externa(ruta: str | Path) -> Path:
    texto = str(ruta or "").strip()
    if not texto:
        raise ErrorCarpeta("Indica una carpeta existente.")
    if texto.startswith(("\\\\", "//")):
        raise ErrorCarpeta("No se admiten rutas UNC ni de dispositivo.")
    try:
        p = Path(texto).expanduser()
        st_raw = os.lstat(p)
        if _es_enlace(st_raw):
            raise ErrorCarpeta("La carpeta raiz no puede ser un enlace simbolico.")
        root = p.resolve(strict=True)
    except ErrorCarpeta:
        raise
    except OSError as exc:
        raise ErrorCarpeta(f"La carpeta no existe o no es accesible: {texto}") from exc
    if not root.is_dir():
        raise ErrorCarpeta(f"No es una carpeta: {root}")
    boveda = Path.home() / ".certeza"
    if _esta_dentro(root, boveda):
        raise ErrorCarpeta("La carpeta de credenciales de certeza (~/.certeza) no se puede consultar.")
    return root


def _dir_cache_base() -> Path:
    env = os.environ.get("CERTEZA_CACHE_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser() / "certeza"
    return Path.home() / ".cache" / "certeza"


def dir_cache_carpeta(root: Path, schema_version: int) -> Path:
    clave = f"v{schema_version}:{os.path.normcase(str(root))}".encode("utf-8")
    h = hashlib.sha256(clave).hexdigest()[:16]
    return _dir_cache_base() / "externos" / h


def limpiar_cache_carpeta(root: Path, schema_version: int) -> bool:
    d = dir_cache_carpeta(root, schema_version)
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
        return True
    return False


def _escanear(root: Path, max_archivos: int) -> tuple[dict[str, tuple[Path, int, int, str]], dict[str, int]]:
    """Recorrido iterativo seguro con os.scandir. Devuelve ({rel_logica: (path, mtime_ns, size, ext)}, omitidos)."""
    encontrados: dict[str, tuple[Path, int, int, str]] = {}
    omitidos: dict[str, int] = {}

    def _sumar(motivo: str) -> None:
        omitidos[motivo] = omitidos.get(motivo, 0) + 1

    pila: list[tuple[Path, str, int]] = [(root, "", 0)]
    while pila:
        actual, pref, prof = pila.pop()
        if prof > MAX_PROFUNDIDAD:
            _sumar("profundidad")
            continue
        try:
            with os.scandir(actual) as it:
                entradas = sorted(it, key=lambda e: e.name)
        except OSError:
            _sumar("permisos")
            continue
        for ent in entradas:
            nombre = ent.name
            if not _nombre_seguro(nombre):
                continue
            try:
                st = os.lstat(ent.path)
            except OSError:
                _sumar("permisos")
                continue
            if _es_enlace(st):
                _sumar("enlaces")
                continue
            rel = f"{pref}/{nombre}" if pref else nombre
            if stat.S_ISDIR(st.st_mode):
                if nombre in DIRS_IGNORADOS:
                    continue
                pila.append((Path(ent.path), rel, prof + 1))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            ext = Path(nombre).suffix.lower()
            if ext not in EXT_TODAS:
                continue
            tope = MAX_BINARIO if ext in EXT_BINARIO else MAX_TEXTO
            if st.st_size > tope:
                _sumar("tamano")
                continue
            if len(encontrados) >= max_archivos:
                _sumar("limite_archivos")
                continue
            encontrados[f"doc/{rel}"] = (Path(ent.path), st.st_mtime_ns, st.st_size, ext)
    return encontrados, omitidos


def _abrir_conexion(root: Path, motor, efimero: bool) -> tuple[sqlite3.Connection, bool, Path | None]:
    if not efimero:
        cache_dir = dir_cache_carpeta(root, motor.SCHEMA_VERSION)
        if not _esta_dentro(cache_dir, root):
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                db_path = cache_dir / "index.sqlite"
                conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=10.0)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA temp_store=MEMORY")
                motor.ensure_schema(conn)
                return conn, False, db_path
            except (OSError, sqlite3.Error):
                pass
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA temp_store=MEMORY")
    motor.ensure_schema(conn)
    return conn, True, None


def _leer_bytes_seguro(p: Path, max_bytes: int) -> bytes | None:
    try:
        st = os.lstat(p)
        if _es_enlace(st) or not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        with open(p, "rb") as fh:
            data = fh.read(max_bytes + 1)
        return None if len(data) > max_bytes else data
    except OSError:
        return None


def _sincronizar_indice(conn: sqlite3.Connection, root: Path, motor,
                        max_archivos: int) -> dict:
    t0 = time.perf_counter()
    actuales, omitidos = _escanear(root, max_archivos)

    def _sumar(motivo: str) -> None:
        omitidos[motivo] = omitidos.get(motivo, 0) + 1

    previos = {r[0]: (r[1], r[2], r[3]) for r in conn.execute("SELECT path, mtime_ns, size, sha256 FROM files")}
    cambiados: list[tuple] = []
    borrados = [rel for rel in previos if rel not in actuales]
    leidos = 0

    for rel, (p, mtime_ns, size, ext) in actuales.items():
        prev = previos.get(rel)
        if prev is not None and prev[0] == mtime_ns and prev[1] == size:
            continue  # sin cambios: 0 lecturas de disco
        tope = MAX_BINARIO if ext in EXT_BINARIO else MAX_TEXTO
        data = _leer_bytes_seguro(p, tope)
        if data is None:
            _sumar("permisos")
            if rel in previos:
                borrados.append(rel)
            continue
        leidos += 1
        digest = hashlib.sha256(data).hexdigest()
        if prev is not None and prev[2] == digest:
            conn.execute("UPDATE files SET mtime_ns = ?, size = ? WHERE path = ?", (mtime_ns, size, rel))
            continue
        if ext in EXT_TEXTO:
            texto = motor.decode_text(data)
            if motor.secret_lines(texto.replace("\x00", "")):
                _sumar("secretos")
                if rel in previos:
                    borrados.append(rel)
                continue
            # .json / .jsonl se indexan como texto plano (kind="doc" con sufijo .txt sintetico via secciones)
            if ext in (".json", ".jsonl"):
                cambiados.append((rel, "doc", data, digest, mtime_ns, size))
            elif ext == ".md":
                cambiados.append((rel, "doc", data, digest, mtime_ns, size))
            else:
                cambiados.append((rel, "doc", data, digest, mtime_ns, size))
        else:
            # Validar que el binario extrae algo (p. ej. detectar PDF sin pypdf o escaneado)
            try:
                secciones, aviso = motor._extract_doc_sections(p, data)
            except Exception:
                secciones, aviso = [], "error_extraccion"
            if aviso:
                if "pypdf" in aviso:
                    _sumar("sin_lector_pdf")
                elif "escaneo" in aviso:
                    _sumar("pdf_sin_texto")
                else:
                    _sumar("error_extraccion")
                if rel in previos:
                    borrados.append(rel)
                continue
            if not secciones:
                _sumar("vacios")
                continue
            # Barrera de secretos sobre el texto extraido de binarios
            if any(motor.secret_lines(cuerpo.replace("\x00", "")) for _, cuerpo in secciones):
                _sumar("secretos")
                if rel in previos:
                    borrados.append(rel)
                continue
            cambiados.append((rel, "doc", data, digest, mtime_ns, size))

    if cambiados or borrados:
        # Para .json/.jsonl, asegurar que index_verified extrae texto plano si _extract_doc_sections no los reconoce
        ajustados = []
        for item in cambiados:
            rel, kind, data, digest, mtime_ns, size = item
            if Path(rel).suffix.lower() in (".json", ".jsonl"):
                # index_verified trata != .md con _extract_doc_sections; para json/jsonl pasamos kind="nota"
                # (usa _docs_for_file con decode_text) manteniendo la ruta logica `doc/<rel>`.
                ajustados.append((rel, "nota", data, digest, mtime_ns, size))
            else:
                ajustados.append(item)
        motor.index_verified(conn, root, ajustados, sorted(set(borrados)))

    total_docs = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
    total_files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "archivos_indexados": total_files,
        "secciones_indexadas": total_docs,
        "archivos_leidos": leidos,
        "archivos_actualizados": len(cambiados),
        "archivos_eliminados": len(set(borrados)),
        "omitidos": omitidos,
        "indice_parcial": bool(omitidos),
        "index_ms": ms,
    }


def _ruta_real(rel_logica: str) -> str:
    return rel_logica[4:] if rel_logica.startswith("doc/") else rel_logica


def _archivo_sigue_vigente(root: Path, rel_logica: str) -> bool:
    rel = _ruta_real(rel_logica)
    p = root.joinpath(*rel.split("/"))
    try:
        st = os.lstat(p)
        return not _es_enlace(st) and stat.S_ISREG(st.st_mode)
    except OSError:
        return False


def _reescribir_citas(out: dict) -> dict:
    """Traduce rutas logicas `doc/...` a rutas relativas reales de la carpeta."""
    if isinstance(out.get("top"), dict) and out["top"].get("file"):
        out["top"]["file"] = _ruta_real(out["top"]["file"])
    if isinstance(out.get("desmiente"), dict) and out["desmiente"].get("file"):
        out["desmiente"]["file"] = _ruta_real(out["desmiente"]["file"])
    for c in out.get("candidatos") or []:
        if isinstance(c, dict) and c.get("file"):
            c["file"] = _ruta_real(c["file"])
    if isinstance(out.get("texto"), str):
        out["texto"] = out["texto"].replace("doc/", "")
    if isinstance(out.get("texto_zona_gris"), str):
        out["texto_zona_gris"] = out["texto_zona_gris"].replace("doc/", "")
    return out


def consultar_carpeta(ruta: str | Path, consulta: str = "", *, limit: int = 3, max_chars: int = 0,
                      alts: list[str] | None = None, efimero: bool = False,
                      max_archivos: int = MAX_ARCHIVOS_DEF, motor=None) -> dict:
    """Indexa incrementalmente `ruta` en cache externa (sin escribir nada en `ruta`) y opcionalmente ejecuta `ask`."""
    m = motor or raiz().motor()
    root = validar_carpeta_externa(ruta)
    conn, es_efimero, db_path = _abrir_conexion(root, m, efimero=efimero)
    try:
        info = _sincronizar_indice(conn, root, m, max_archivos=max_archivos)
        res: dict = {
            "carpeta": str(root),
            "efimero": es_efimero,
            "cache": str(db_path) if db_path else ":memory:",
            **info,
        }
        if not consulta:
            return res

        t_q = time.perf_counter()
        ctx = m.Ctx(root, conn=conn, cfg={}, db_key=f"ext:{root}")
        mc = max_chars or m.ASK_MAX_CHARS
        out = m.ask_ctx(ctx, consulta, limit=limit, max_chars=mc, alts=alts or [], cache=True)

        # Revalidacion en cache caliente: comprobar que los archivos citados siguen existiendo.
        citados = []
        for k in ("top", "desmiente"):
            if isinstance(out.get(k), dict) and out[k].get("file"):
                citados.append(out[k]["file"])
        for c in out.get("candidatos") or []:
            if isinstance(c, dict) and c.get("file"):
                citados.append(c["file"])
        desaparecidos = [f for f in set(citados) if not _archivo_sigue_vigente(root, f)]
        if desaparecidos:
            m.index_verified(conn, root, [], desaparecidos)
            out = m.ask_ctx(ctx, consulta, limit=limit, max_chars=mc, alts=alts or [], cache=True)

        res["query_ms"] = round((time.perf_counter() - t_q) * 1000.0, 2)
        res["resultado"] = _reescribir_citas(out)
        return res
    finally:
        conn.close()


def registrar(sub) -> None:
    p = sub.add_parser("carpeta", aliases=["folder", "ask-folder"],
                       help="Consulta cualquier carpeta (Markdown/PDF/Word/CSV) sin crear memoria/ ni tocar nada dentro")
    p.add_argument("carpeta", help="Ruta de la carpeta existente a consultar")
    p.add_argument("consulta", nargs="?", default="", help="Pregunta a responder (vacio con --stats o --limpiar-cache)")
    p.add_argument("--limit", type=int, default=3)
    p.add_argument("--max-chars", type=int, default=0)
    p.add_argument("--alt", action="append", default=[], help="Reformulacion alternativa si la original se abstiene")
    p.add_argument("--efimero", "--ephemeral", dest="efimero", action="store_true",
                   help="Indice en memoria RAM (no guarda cache en disco)")
    p.add_argument("--limpiar-cache", "--clear-cache", dest="limpiar_cache", action="store_true",
                   help="Borra la cache externa de esta carpeta")
    p.add_argument("--stats", action="store_true", help="Muestra estadisticas del indice sin hacer consulta")
    p.add_argument("--max-archivos", type=int, default=MAX_ARCHIVOS_DEF)
    p.add_argument("--json", action="store_true")


def ejecutar(args) -> None:
    m = raiz().motor()
    try:
        root = validar_carpeta_externa(args.carpeta)
        if args.limpiar_cache:
            borrada = limpiar_cache_carpeta(root, m.SCHEMA_VERSION)
            if args.json:
                print(json.dumps({"carpeta": str(root), "cache_borrada": borrada}, ensure_ascii=False, indent=2))
            else:
                print(f"Cache borrada para {root}." if borrada else f"No habia cache para {root}.")
            if not args.consulta and not args.stats:
                return
        if not args.consulta and not args.stats:
            print("[ERROR] Indica una pregunta o usa --stats / --limpiar-cache.", file=sys.stderr)
            sys.exit(2)
        res = consultar_carpeta(
            root, "" if args.stats and not args.consulta else args.consulta,
            limit=args.limit, max_chars=args.max_chars, alts=args.alt,
            efimero=args.efimero, max_archivos=args.max_archivos, motor=m,
        )
    except ErrorCarpeta as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(2)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.stats and not args.consulta:
        print(f"Carpeta: {res['carpeta']}")
        print(f"Indexados: {res['archivos_indexados']} archivo(s), {res['secciones_indexadas']} seccion(es) "
              f"({res['index_ms']} ms, cache: {res['cache']})")
        if res["indice_parcial"]:
            print(f"[INDICE PARCIAL] Omitidos: {res['omitidos']}")
        return

    out = res["resultado"]
    texto = out.get("texto", "")
    if out.get("texto_zona_gris"):
        texto += "\n" + out["texto_zona_gris"]
    print(texto)
    if res["indice_parcial"]:
        print(f"[INDICE PARCIAL] Algunos archivos se omitieron al indexar: {res['omitidos']}")
