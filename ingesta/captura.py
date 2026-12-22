"""Captura continua incremental, libreta de borrador cifrada y limpiador simple para certeza.

Diseno (acordado y calibrado sobre uso real):
- Paso 1 (coste 0, al instante): lectura incremental por cursor binario desde los registros de
  Claude Code, Codex, Orca/Antigravity, JSONL generico y EML/MBOX. Guarda tus mensajes,
  respuestas y resumen de 1 linea por herramienta/error (razonamiento interno apagado por
  defecto, activable por configuracion). Subagentes aparte (solo conclusion y errores resueltos).
- Libreta de borrador (`memoria/.mem/borradores/<equipo>-<sesion>.jsonl`): un archivo por equipo y
  sesion (0 conflictos), caducidad de 7 dias, filtro de secretos antes de guardar o subir.
- Nube cifrada automatica: en proyectos con nube (salvo `solo_local=True`), cifra y sube el
  paquete de borrador de cada equipo/sesion como `borrador-<equipo>-<sesion>.mem.enc` usando
  AES-256-GCM (nube/cripto.py) sin tocar revisiones oficiales `r-*.mem.enc`, y baja borradores
  recientes de otros equipos.
- Paso 4 (limpiador ultra-simple): solo al compactar o al abrir la siguiente sesion/IA (sin
  relojes ni filtros heuristicos que descarten chats con contenido). Soporta 3 cerebros:
  `agente` (por defecto), `ollama` (local) y `api` (OpenAI-compatible opcional).
- Libertad B: guarda automatico lo nuevo sin contradiccion (con etiqueta de origen y deshacer en
  1 clic); frena cualquier contradiccion con decisiones vigentes y la deja para aprobacion.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import IngestaError, escribir_bytes, slug
from .formatos import leer as leer_formato

TTL_BORRADOR_DIAS = 7
MAX_TEXTO_EVENTO = 1200
MAX_HERRAMIENTA_RESUMEN = 200
MAX_RAZONAMIENTO = 400
MAX_BYTES_PASADA = 2 * 1024 * 1024  # 2 MiB por pasada incremental
BORRADOR_PREFIX = "borrador-"
BORRADOR_SUFFIX = ".mem.enc"

_RE_LINEA_SECRETO = re.compile(
    r"(?i)(?:sk-[a-z0-9]{16,}|ghp_[a-z0-9]{20,}|AIza[0-9A-Za-z\-_]{25,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-[0-9A-Za-z\-]{10,})"
)


def _motor():
    import registro

    return registro.cargar_motor()


def _equipo_id() -> str:
    raw = os.environ.get("CERTEZA_EQUIPO") or socket.gethostname() or platform.node() or "local"
    return slug(raw, 20) or "local"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _dir_mem(root: Path) -> Path:
    d = Path(root).resolve() / "memoria" / ".mem"
    d.mkdir(parents=True, exist_ok=True)
    return d


def dir_borradores(root: Path) -> Path:
    d = _dir_mem(root) / "borradores"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ruta_config(root: Path) -> Path:
    return _dir_mem(root) / "captura-config.json"


def ruta_cursores(root: Path) -> Path:
    return _dir_mem(root) / "captura-cursores.json"


def ruta_contradicciones(root: Path) -> Path:
    return _dir_mem(root) / "contradicciones.jsonl"


def ruta_historial_auto(root: Path) -> Path:
    return _dir_mem(root) / "auto-historial.jsonl"


def cargar_config(root: Path) -> dict[str, Any]:
    base: dict[str, Any] = {
        "activa": False,
        "incluir_razonamiento": False,
        "solo_local": False,
        "ttl_dias": TTL_BORRADOR_DIAS,
        "cerebro": "agente",  # agente | ollama | api
        "ollama_url": "http://127.0.0.1:11434/api/generate",
        "ollama_modelo": "qwen2.5:7b",
        "api_url": "",
        "api_modelo": "",
        "api_key_env": "CERTEZA_EXTRACTOR_API_KEY",
        "fuentes": [],  # rutas explicitas adicionales (JSONL, EML, MBOX, carpetas)
        "activar_skills_vivas": True,
    }
    p = ruta_config(root)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                base.update(data)
        except Exception:
            pass
    return base


def guardar_config(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    actual = cargar_config(root)
    actual.update(cfg)
    if actual.get("cerebro") not in ("agente", "ollama", "api"):
        raise IngestaError(f"cerebro no valido: {actual.get('cerebro')} (usa agente, ollama o api)")
    escribir_bytes(
        ruta_config(root),
        (json.dumps(actual, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    return actual


def _cargar_cursores(root: Path) -> dict[str, dict[str, Any]]:
    p = ruta_cursores(root)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _guardar_cursores(root: Path, cursores: dict[str, dict[str, Any]]) -> None:
    escribir_bytes(
        ruta_cursores(root),
        (json.dumps(cursores, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )


def _sanear_texto(texto: str, max_chars: int = MAX_TEXTO_EVENTO) -> tuple[str, bool]:
    """Filtra secretos antes de persistir o subir. Devuelve (texto_limpio, tuvo_secreto)."""
    if not texto:
        return "", False
    limpio = texto.replace("\x00", "").strip()
    tuvo = False
    if _RE_LINEA_SECRETO.search(limpio):
        tuvo = True
        limpio = _RE_LINEA_SECRETO.sub("[SECRETO_OMITIDO]", limpio)
    try:
        m = _motor()
        hits = m.secret_lines(limpio)
        if hits:
            tuvo = True
            lineas_malas = {h[0] for h in hits}
            seguras = []
            for idx, ln in enumerate(limpio.splitlines(), start=1):
                if idx in lineas_malas:
                    seguras.append("[SECRETO_OMITIDO]")
                else:
                    seguras.append(ln)
            limpio = "\n".join(seguras)
    except Exception:
        pass
    limpio = re.sub(r"\s+", " ", limpio).strip()
    if len(limpio) > max_chars:
        limpio = limpio[: max_chars - 3].rstrip() + "..."
    return limpio, tuvo


def _parse_ts(val: Any) -> str:
    if not val:
        return _now_iso()
    if isinstance(val, (int, float)):
        secs = val / 1000.0 if val > 1e12 else float(val)
        return datetime.fromtimestamp(secs).strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(val, str):
        s = val.strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone().strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            if len(s) >= 10 and s[4:5] == "-":
                return s[:19]
    return _now_iso()


def _detectar_origen_jsonl(ruta: Path) -> str:
    s = str(ruta).lower()
    if ".claude" in s or "claude" in s:
        return "claude"
    if ".codex" in s or "codex" in s:
        return "codex"
    if "orca" in s or "agy-sessions" in s or "antigravity" in s:
        return "antigravity"
    if "cursor" in s:
        return "cursor"
    if "windsurf" in s:
        return "windsurf"
    return "jsonl"


def _es_subagente(ruta: Path) -> bool:
    s = str(ruta).lower()
    return "subagents" in s or "subagent" in s or "worker" in ruta.stem.lower()


def _resumir_herramienta(nombre: str, args: Any = None, salida: Any = None, error: bool = False) -> str:
    objetivo = ""
    if isinstance(args, dict):
        for k in ("path", "Path", "file_path", "CommandLine", "command", "cmd", "query", "url"):
            if args.get(k):
                objetivo = str(args[k])
                break
    elif isinstance(args, str) and args.strip():
        objetivo = args.strip()
    if len(objetivo) > 80:
        objetivo = objetivo[:77] + "..."
    estado = "error" if error else "ok"
    detalle = ""
    if salida:
        sal_s = re.sub(r"\s+", " ", str(salida)).strip()
        if error or any(w in sal_s.lower() for w in ("error", "exception", "failed", "traceback", "denied")):
            estado = "error"
            detalle = f": {sal_s[:100]}"
    base = f"{nombre}({objetivo}) -> {estado}{detalle}" if objetivo else f"{nombre} -> {estado}{detalle}"
    return base[:MAX_HERRAMIENTA_RESUMEN]


def _extraer_eventos_linea_jsonl(
    obj: dict[str, Any],
    origen: str,
    incluir_razonamiento: bool = False,
) -> list[dict[str, Any]]:
    """Extrae eventos ligeros (usuario, ia, herramienta, razonamiento opcional) de una linea JSONL."""
    eventos: list[dict[str, Any]] = []
    ts = _parse_ts(obj.get("timestamp") or obj.get("created_at") or obj.get("ts"))
    t = str(obj.get("type") or "").lower()

    # 1. Formato Claude Code
    if t in ("user", "assistant") and isinstance(obj.get("message"), dict):
        msg = obj["message"]
        content = msg.get("content", "")
        if isinstance(content, str):
            if content.strip():
                eventos.append({"ts": ts, "rol": "usuario" if t == "user" else "ia", "texto": content})
        elif isinstance(content, list):
            for c in content:
                if not isinstance(c, dict):
                    continue
                ct = str(c.get("type") or "").lower()
                if ct == "text" and c.get("text"):
                    eventos.append({"ts": ts, "rol": "usuario" if t == "user" else "ia", "texto": str(c["text"])})
                elif ct == "tool_use":
                    eventos.append({
                        "ts": ts,
                        "rol": "herramienta",
                        "texto": _resumir_herramienta(str(c.get("name") or "tool"), c.get("input")),
                    })
                elif ct == "tool_result":
                    is_err = bool(c.get("is_error"))
                    raw_out = c.get("content", "")
                    if isinstance(raw_out, list):
                        raw_out = " ".join(str(x.get("text", "")) for x in raw_out if isinstance(x, dict))
                    if is_err or "error" in str(raw_out).lower()[:200]:
                        eventos.append({
                            "ts": ts,
                            "rol": "herramienta",
                            "texto": _resumir_herramienta("resultado", salida=raw_out, error=is_err),
                        })
                elif ct in ("thinking", "reasoning") and incluir_razonamiento:
                    th = str(c.get("thinking") or c.get("text") or "").strip()
                    if th:
                        eventos.append({"ts": ts, "rol": "razonamiento", "texto": th[:MAX_RAZONAMIENTO]})
        return eventos

    # 2. Formato Codex
    pl = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
    if t == "event_msg" and pl.get("type") == "user_message":
        txt = str(pl.get("message") or pl.get("text") or "").strip()
        if txt:
            eventos.append({"ts": ts, "rol": "usuario", "texto": txt})
        return eventos
    if t == "response_item":
        pt = str(pl.get("type") or "").lower()
        if pt == "message" and pl.get("role") in ("user", "assistant"):
            rol = "usuario" if pl["role"] == "user" else "ia"
            parts = pl.get("content") or []
            if isinstance(parts, str):
                txt = parts
            else:
                txt = " ".join(
                    str(x.get("text") or x.get("output_text") or "")
                    for x in parts
                    if isinstance(x, dict)
                )
            if txt.strip():
                eventos.append({"ts": ts, "rol": rol, "texto": txt})
        elif pt in ("function_call", "custom_tool_call", "local_shell_call"):
            eventos.append({
                "ts": ts,
                "rol": "herramienta",
                "texto": _resumir_herramienta(str(pl.get("name") or pt), pl.get("arguments") or pl.get("input")),
            })
        elif pt in ("function_call_output", "custom_tool_call_output"):
            out = str(pl.get("output") or "")
            if any(w in out.lower()[:250] for w in ("error", "traceback", "failed", "exit code: 1")):
                eventos.append({
                    "ts": ts,
                    "rol": "herramienta",
                    "texto": _resumir_herramienta("salida", salida=out, error=True),
                })
        elif pt == "reasoning" and incluir_razonamiento:
            summ = pl.get("summary") or []
            txt = " ".join(str(x.get("text", "")) for x in summ if isinstance(x, dict)) if isinstance(summ, list) else str(summ)
            if txt.strip():
                eventos.append({"ts": ts, "rol": "razonamiento", "texto": txt[:MAX_RAZONAMIENTO]})
        return eventos

    # 3. Formato Orca / Antigravity transcript.jsonl
    src = str(obj.get("source") or "").lower()
    if t in ("user_input", "user_message") or src == "user":
        txt = str(obj.get("content") or "").strip()
        if txt:
            eventos.append({"ts": ts, "rol": "usuario", "texto": txt})
        return eventos
    if t in ("assistant_response", "model_response", "response") or src == "assistant":
        txt = str(obj.get("content") or "").strip()
        if txt:
            eventos.append({"ts": ts, "rol": "ia", "texto": txt})
        return eventos
    if "tool" in t or "command" in t:
        err = obj.get("exit_code") not in (None, 0) or str(obj.get("status") or "").lower() == "error"
        eventos.append({
            "ts": ts,
            "rol": "herramienta",
            "texto": _resumir_herramienta(t or "tool", salida=obj.get("content"), error=err),
        })
        return eventos
    if "thought" in t or "reasoning" in t:
        if incluir_razonamiento and obj.get("content"):
            eventos.append({"ts": ts, "rol": "razonamiento", "texto": str(obj["content"])[:MAX_RAZONAMIENTO]})
        return eventos

    # 4. Formato JSONL generico {role, content}
    role = str(obj.get("role") or "").lower()
    if role in ("user", "assistant", "tool", "reasoning", "thinking"):
        txt = str(obj.get("content") or obj.get("text") or "").strip()
        if not txt:
            return eventos
        if role in ("reasoning", "thinking"):
            if incluir_razonamiento:
                eventos.append({"ts": ts, "rol": "razonamiento", "texto": txt[:MAX_RAZONAMIENTO]})
        elif role == "tool":
            eventos.append({"ts": ts, "rol": "herramienta", "texto": txt[:MAX_HERRAMIENTA_RESUMEN]})
        else:
            eventos.append({"ts": ts, "rol": "usuario" if role == "user" else "ia", "texto": txt})
    return eventos


def _clave_evento(origen: str, sesion: str, rol: str, ts: str, texto: str, seq: int) -> str:
    raw = f"{origen}|{sesion}|{rol}|{ts[:16]}|{seq}|{texto[:120]}".encode("utf-8", errors="ignore")
    return hashlib.sha256(raw).hexdigest()[:16]


def _leer_borrador_hashes(ruta_borr: Path) -> set[str]:
    hashes: set[str] = set()
    if not ruta_borr.is_file():
        return hashes
    try:
        for line in ruta_borr.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                h = json.loads(line).get("hash")
                if h:
                    hashes.add(str(h))
            except Exception:
                continue
    except Exception:
        pass
    return hashes


def purgar_borradores_caducados(root: Path, ttl_dias: int | None = None) -> int:
    cfg = cargar_config(root)
    dias = int(ttl_dias if ttl_dias is not None else cfg.get("ttl_dias", TTL_BORRADOR_DIAS))
    limite = time.time() - max(1, dias) * 86400
    borrados = 0
    for p in dir_borradores(root).glob("*.jsonl"):
        try:
            if p.stat().st_mtime < limite:
                p.unlink(missing_ok=True)
                borrados += 1
        except Exception:
            continue
    return borrados


def capturar_archivo(
    root: Path,
    ruta: Path,
    *,
    origen: str = "",
    incluir_razonamiento: bool | None = None,
    equipo: str = "",
) -> dict[str, Any]:
    """Lee de forma incremental los bytes nuevos de un archivo (JSONL, EML, MBOX) y los anota en la libreta."""
    root = Path(root).resolve()
    ruta = Path(ruta).expanduser().resolve()
    if not ruta.is_file():
        return {"ok": False, "motivo": "no_existe", "nuevos": 0, "secretos_filtrados": 0}

    cfg = cargar_config(root)
    inc_raz = bool(cfg.get("incluir_razonamiento", False) if incluir_razonamiento is None else incluir_razonamiento)
    eq = slug(equipo, 20) if equipo else _equipo_id()
    st = ruta.stat()
    key = str(ruta)
    ext = ruta.suffix.lower()
    subagente = _es_subagente(ruta)
    orig = origen or (_detectar_origen_jsonl(ruta) if ext == ".jsonl" else ext.lstrip(".") or "archivo")
    sesion_id = slug(ruta.stem, 32) or "sesion"

    with _motor().lock_for(root, "captura", timeout=30.0):
        purgar_borradores_caducados(root, cfg.get("ttl_dias"))
        cursores = _cargar_cursores(root)
        cur = cursores.get(key) or {}
        offset = int(cur.get("offset", 0))
        prev_size = int(cur.get("size", 0))
        rotado = False
        if offset > st.st_size or (prev_size and st.st_size < prev_size):
            offset = 0
            rotado = True

        eventos_raw: list[dict[str, Any]] = []
        nuevo_offset = offset

        if ext == ".jsonl":
            with ruta.open("rb") as f:
                f.seek(offset)
                bloque = f.read(MAX_BYTES_PASADA)
            if bloque:
                ultimo_nl = bloque.rfind(b"\n")
                if ultimo_nl == -1:
                    # Linea incompleta al final: intentar parsear solo si es JSON valido completo
                    try:
                        obj = json.loads(bloque.decode("utf-8"))
                        if isinstance(obj, dict):
                            eventos_raw.extend(_extraer_eventos_linea_jsonl(obj, orig, inc_raz))
                            nuevo_offset = offset + len(bloque)
                    except Exception:
                        nuevo_offset = offset  # esperar a que termine de escribirse
                else:
                    completo = bloque[: ultimo_nl + 1]
                    nuevo_offset = offset + len(completo)
                    for raw_line in completo.splitlines():
                        if not raw_line.strip():
                            continue
                        try:
                            obj = json.loads(raw_line.decode("utf-8", errors="replace"))
                        except Exception:
                            continue
                        if isinstance(obj, dict):
                            eventos_raw.extend(_extraer_eventos_linea_jsonl(obj, orig, inc_raz))
        else:
            # EML, MBOX u otros formatos soportados por ingesta/formatos.py
            if int(cur.get("mtime_ns", 0)) != st.st_mtime_ns or int(cur.get("size", 0)) != st.st_size:
                try:
                    lec = leer_formato(ruta)
                    for m in lec.mensajes:
                        eventos_raw.append({
                            "ts": _parse_ts(m.fecha),
                            "rol": "usuario",
                            "texto": f"{m.autor}: {m.texto}" if m.autor else m.texto,
                        })
                    nuevo_offset = st.st_size
                except Exception as exc:
                    return {"ok": False, "motivo": str(exc), "nuevos": 0, "secretos_filtrados": 0}

        # En subagentes: conservar solo errores tecnicos y la conclusion final de la IA
        if subagente and eventos_raw:
            errores = [e for e in eventos_raw if e["rol"] == "herramienta" and "error" in e["texto"].lower()]
            finales = [e for e in eventos_raw if e["rol"] == "ia"]
            resumidos = errores[-3:]
            if finales:
                ult = dict(finales[-1])
                ult["rol"] = "subagente"
                resumidos.append(ult)
            eventos_raw = resumidos

        ruta_borr = dir_borradores(root) / f"{eq}-{orig}-{sesion_id}.jsonl"
        existentes = _leer_borrador_hashes(ruta_borr)
        lineas_nuevas: list[str] = []
        secretos_filtrados = 0
        seq_base = int(cur.get("seq", 0))

        for i, ev in enumerate(eventos_raw):
            max_len = MAX_RAZONAMIENTO if ev["rol"] == "razonamiento" else (
                MAX_HERRAMIENTA_RESUMEN if ev["rol"] == "herramienta" else MAX_TEXTO_EVENTO
            )
            txt, tuvo_sec = _sanear_texto(ev.get("texto", ""), max_chars=max_len)
            if tuvo_sec:
                secretos_filtrados += 1
            if not txt:
                continue
            h = _clave_evento(orig, sesion_id, ev["rol"], ev["ts"], txt, seq_base + i)
            if h in existentes:
                continue
            existentes.add(h)
            reg = {
                "ts": ev["ts"],
                "equipo": eq,
                "origen": orig,
                "sesion": sesion_id,
                "subagente": subagente,
                "rol": ev["rol"],
                "texto": txt,
                "hash": h,
                "limpiado": False,
            }
            lineas_nuevas.append(json.dumps(reg, ensure_ascii=False))

        if lineas_nuevas:
            prev = ruta_borr.read_bytes() if ruta_borr.is_file() else b""
            nuevo_blob = prev + ("\n".join(lineas_nuevas) + "\n").encode("utf-8")
            escribir_bytes(ruta_borr, nuevo_blob)

        cursores[key] = {
            "origen": orig,
            "sesion": sesion_id,
            "subagente": subagente,
            "offset": nuevo_offset,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "seq": seq_base + len(eventos_raw),
            "ultimo_sello": _now_iso(),
            "rotado": rotado,
        }
        _guardar_cursores(root, cursores)

    return {
        "ok": True,
        "origen": orig,
        "sesion": sesion_id,
        "subagente": subagente,
        "nuevos": len(lineas_nuevas),
        "secretos_filtrados": secretos_filtrados,
        "offset": nuevo_offset,
        "borrador": str(ruta_borr),
    }


def descubrir_fuentes_proyecto(root: Path) -> list[tuple[str, Path]]:
    """Localiza fuentes configuradas explicitamente + registros locales relevantes del proyecto."""
    root = Path(root).resolve()
    cfg = cargar_config(root)
    encontradas: list[tuple[str, Path]] = []
    vistas: set[Path] = set()

    # 1. Fuentes explicitas en captura-config.json
    for item in cfg.get("fuentes") or []:
        p = Path(item).expanduser()
        if not p.is_absolute():
            p = (root / p).resolve()
        else:
            p = p.resolve()
        if p.is_file() and p not in vistas:
            vistas.add(p)
            encontradas.append((_detectar_origen_jsonl(p), p))
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".jsonl", ".eml", ".mbox") and f not in vistas:
                    vistas.add(f)
                    encontradas.append((_detectar_origen_jsonl(f), f))

    # 2. Sesiones locales de Claude Code vinculadas al proyecto (ultimos 7 dias)
    cutoff = time.time() - int(cfg.get("ttl_dias", TTL_BORRADOR_DIAS)) * 86400
    claude_dir = Path.home() / ".claude" / "projects"
    if claude_dir.is_dir():
        slug_proy = re.sub(r"[^a-z0-9]+", "-", str(root).lower()).strip("-")
        for sub in claude_dir.iterdir():
            if not sub.is_dir():
                continue
            sub_norm = re.sub(r"[^a-z0-9]+", "-", sub.name.lower()).strip("-")
            if slug_proy and (slug_proy in sub_norm or sub_norm.endswith(root.name.lower())):
                for jf in sub.rglob("*.jsonl"):
                    try:
                        if jf.is_file() and jf.stat().st_mtime >= cutoff and jf.resolve() not in vistas:
                            vistas.add(jf.resolve())
                            encontradas.append(("claude", jf.resolve()))
                    except Exception:
                        continue
    return encontradas


def pulso_captura(
    root: Path,
    fuentes: list[Path] | None = None,
    *,
    sincronizar_nube: bool = True,
) -> dict[str, Any]:
    """Ejecuta una pasada incremental sobre las fuentes del proyecto y sincroniza borradores si hay nube."""
    root = Path(root).resolve()
    cfg = cargar_config(root)
    lista = [( _detectar_origen_jsonl(Path(f)), Path(f)) for f in fuentes] if fuentes else descubrir_fuentes_proyecto(root)
    total_nuevos = 0
    total_secretos = 0
    procesadas = 0
    errores: list[str] = []

    for orig, p in lista:
        res = capturar_archivo(root, p, origen=orig)
        if res.get("ok"):
            procesadas += 1
            total_nuevos += int(res.get("nuevos", 0))
            total_secretos += int(res.get("secretos_filtrados", 0))
        else:
            errores.append(f"{p.name}: {res.get('motivo')}")

    nube_info: dict[str, Any] = {"estado": "omitido"}
    if sincronizar_nube and not cfg.get("solo_local", False) and total_nuevos > 0:
        nube_info = sincronizar_borradores_nube(root, direccion="subir")

    return {
        "procesadas": procesadas,
        "nuevos": total_nuevos,
        "secretos_filtrados": total_secretos,
        "errores": errores,
        "nube": nube_info,
    }


# =====================================================================
# Sincronizacion cifrada automatica de borradores (0 conflictos)
# =====================================================================
def _cargar_contexto_nube(root: Path):
    """Devuelve (backend, rid, clave_datos) si el proyecto tiene nube configurada, o None."""
    try:
        import registro
        from nube import backends as bk
        from nube import config as cf
        from nube import sincro

        bov = cf.leer_boveda()
        if not bov:
            return None
        rid = registro.id_remoto_de(root)
        if not rid:
            return None
        clave = sincro._obtener_clave_datos(bov, rid)
        if not clave:
            return None
        backend = bk.crear_backend(bov)
        return backend, rid, clave
    except Exception:
        return None


def sincronizar_borradores_nube(
    root: Path,
    direccion: str = "ambos",
    *,
    equipo: str = "",
    backend_override: Any = None,
    rid_override: str = "",
    clave_override: str | None = None,
) -> dict[str, Any]:
    """Sube y/o baja borradores cifrados E2EE en objetos separados por equipo/sesion (0 conflictos)."""
    root = Path(root).resolve()
    cfg = cargar_config(root)
    if cfg.get("solo_local", False) and backend_override is None:
        return {"estado": "solo_local", "subidos": 0, "bajados": 0}

    if backend_override is not None and clave_override is not None:
        backend, rid, clave = backend_override, (rid_override or "test"), str(clave_override)
    else:
        ctx = _cargar_contexto_nube(root)
        if not ctx:
            return {"estado": "sin_nube", "subidos": 0, "bajados": 0}
        backend, rid, clave = ctx

    from nube import cripto

    subidos = 0
    bajados = 0
    eq = slug(equipo, 20) if equipo else _equipo_id()
    ttl_s = int(cfg.get("ttl_dias", TTL_BORRADOR_DIAS)) * 86400
    ahora = time.time()

    try:
        if direccion in ("subir", "ambos"):
            for p in dir_borradores(root).glob(f"{eq}-*.jsonl"):
                if ahora - p.stat().st_mtime > ttl_s:
                    continue
                raw = p.read_bytes()
                if not raw.strip():
                    continue
                # Doble garantia: nunca subir secretos
                if _RE_LINEA_SECRETO.search(raw.decode("utf-8", errors="ignore")):
                    continue
                nombre_remoto = f"{BORRADOR_PREFIX}{p.stem}{BORRADOR_SUFFIX}"
                cifrado = cripto.encrypt_v2(
                    raw,
                    clave,
                    header={"tipo": "borrador", "rid": rid, "stem": p.stem},
                )
                backend.subir(rid, nombre_remoto, cifrado)
                subidos += 1

        if direccion in ("bajar", "ambos"):
            objetos = backend.listar(rid) or []
            for item in objetos:
                nombre = item["nombre"] if isinstance(item, dict) else str(item)
                if not (nombre.startswith(BORRADOR_PREFIX) and nombre.endswith(BORRADOR_SUFFIX)):
                    continue
                stem = nombre[len(BORRADOR_PREFIX) : -len(BORRADOR_SUFFIX)]
                # No sobreescribir el borrador propio si ya existe en local y es mas reciente
                dest = dir_borradores(root) / f"{stem}.jsonl"
                if stem.startswith(f"{eq}-") and dest.is_file():
                    continue
                cifrado = backend.bajar(rid, nombre)
                if not cifrado:
                    continue
                _, plano = cripto.decrypt_v2(
                    cifrado,
                    clave,
                    expect={"tipo": "borrador", "rid": rid, "stem": stem},
                )
                if plano:
                    escribir_bytes(dest, plano)
                    bajados += 1
        return {"estado": "ok", "subidos": subidos, "bajados": bajados}
    except Exception as exc:
        return {"estado": "sin_red", "detalle": str(exc), "subidos": subidos, "bajados": bajados}


# =====================================================================
# Lectura de libreta y continuidad inmediata
# =====================================================================
def leer_eventos_borrador(root: Path, solo_pendientes: bool = False) -> list[dict[str, Any]]:
    root = Path(root).resolve()
    purgar_borradores_caducados(root)
    eventos: list[dict[str, Any]] = []
    for p in sorted(dir_borradores(root).glob("*.jsonl")):
        try:
            for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not ln.strip():
                    continue
                try:
                    ev = json.loads(ln)
                except Exception:
                    continue
                if solo_pendientes and ev.get("limpiado"):
                    continue
                ev["_archivo"] = p.name
                eventos.append(ev)
        except Exception:
            continue
    eventos.sort(key=lambda e: str(e.get("ts") or ""))
    return eventos


def resumen_continuidad(root: Path, max_chars: int = 1800) -> str:
    """Devuelve bloque breve de continuidad reciente (provisional, separado de memoria oficial)."""
    eventos = leer_eventos_borrador(root, solo_pendientes=False)
    if not eventos:
        return ""
    usuario = [e for e in eventos if e.get("rol") == "usuario"][-5:]
    tecnicos = [e for e in eventos if e.get("rol") in ("herramienta", "subagente")][-5:]
    lineas = ["[CONTINUIDAD RECIENTE (provisional, sin confirmar como oficial)]"]
    for e in usuario:
        hora = str(e.get("ts", ""))[11:16] or str(e.get("ts", ""))[:10]
        lineas.append(f"- {hora} [{e.get('origen', '?')}] Usuario: {e.get('texto', '')[:220]}")
    if tecnicos:
        lineas.append("[PISTAS TECNICAS RECIENTES (herramientas/errores)]")
        for e in tecnicos:
            hora = str(e.get("ts", ""))[11:16] or str(e.get("ts", ""))[:10]
            lineas.append(f"- {hora} [{e.get('origen', '?')}] {e.get('texto', '')[:180]}")
    out = "\n".join(lineas)
    if len(out) > max_chars:
        out = out[: max_chars - 3].rstrip() + "..."
    return out


def estado_captura(root: Path) -> dict[str, Any]:
    root = Path(root).resolve()
    cfg = cargar_config(root)
    cursores = _cargar_cursores(root)
    pendientes = leer_eventos_borrador(root, solo_pendientes=True)
    contrad = listar_contradicciones(root, solo_abiertas=True)
    fuentes_info = []
    for ruta_str, cur in cursores.items():
        p = Path(ruta_str)
        if not p.exists():
            est = "sin_acceso"
        elif cur.get("origen") in ("claude", "codex", "antigravity", "cursor", "windsurf"):
            est = "en_directo" if cfg.get("activa") else "al_reabrir"
        else:
            est = "al_reabrir"
        fuentes_info.append({
            "ruta": ruta_str,
            "origen": cur.get("origen", "?"),
            "estado": est,
            "ultimo_sello": cur.get("ultimo_sello", ""),
            "subagente": bool(cur.get("subagente")),
        })
    return {
        "activa": bool(cfg.get("activa")),
        "cerebro": cfg.get("cerebro", "agente"),
        "incluir_razonamiento": bool(cfg.get("incluir_razonamiento", False)),
        "solo_local": bool(cfg.get("solo_local", False)),
        "fuentes": fuentes_info,
        "eventos_pendientes": len(pendientes),
        "contradicciones_abiertas": len(contrad),
        "estado_global": (
            "pendiente_limpieza" if pendientes else ("en_directo" if cfg.get("activa") else "al_reabrir")
        ),
    }


# =====================================================================
# Paso 4: Limpiador ultra-simple (al compactar o abrir siguiente sesion/IA)
# =====================================================================
def _detectar_candidato_receta(eventos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Detecta si la sesion tuvo >=5 herramientas superando >=1 error real (senal para Pieza 3)."""
    herrs = [e for e in eventos if e.get("rol") == "herramienta"]
    errores = [e for e in herrs if "error" in str(e.get("texto", "")).lower()]
    exitos = [e for e in herrs if "-> ok" in str(e.get("texto", "")).lower()]
    if len(herrs) >= 5 and len(errores) >= 1 and len(exitos) >= 1:
        return {
            "motivo": "tropezon_superado",
            "herramientas": len(herrs),
            "errores_superados": len(errores),
            "muestra": [e.get("texto", "") for e in herrs[-8:]],
        }
    return None


def preparar_limpieza(root: Path) -> dict[str, Any]:
    """Reune todos los eventos pendientes de sesiones para pasarlos a limpio en una sola pasada."""
    root = Path(root).resolve()
    pendientes = leer_eventos_borrador(root, solo_pendientes=True)
    if not pendientes:
        return {"hay_pendientes": False, "eventos": [], "bloque": "", "candidato_receta": None}

    lineas = []
    for e in pendientes:
        lineas.append(f"[{e.get('ts', '')[:16]}] ({e.get('origen', '?')}/{e.get('rol', '?')}) {e.get('texto', '')}")
    bloque = "\n".join(lineas)
    cand = _detectar_candidato_receta(pendientes)
    return {
        "hay_pendientes": True,
        "total": len(pendientes),
        "eventos": pendientes,
        "hashes": [e.get("hash") for e in pendientes if e.get("hash")],
        "bloque": bloque,
        "candidato_receta": cand,
    }


def _marcar_limpiados(root: Path, hashes: set[str]) -> int:
    if not hashes:
        return 0
    marcados = 0
    with _motor().lock_for(root, "captura", timeout=30.0):
        for p in dir_borradores(root).glob("*.jsonl"):
            lineas = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            cambio = False
            nuevas = []
            for ln in lineas:
                if not ln.strip():
                    continue
                try:
                    ev = json.loads(ln)
                except Exception:
                    continue
                if ev.get("hash") in hashes and not ev.get("limpiado"):
                    ev["limpiado"] = True
                    cambio = True
                    marcados += 1
                nuevas.append(json.dumps(ev, ensure_ascii=False))
            if cambio:
                escribir_bytes(p, ("\n".join(nuevas) + "\n").encode("utf-8"))
    return marcados


def _prompt_extractor(bloque: str, decisiones_vigentes: list[dict[str, Any]]) -> str:
    vig = "\n".join(
        f"- [{d.get('id')}] {d.get('tema')}: {d.get('decision')}"
        for d in decisiones_vigentes[:20]
    ) or "(ninguna)"
    return (
        "Extrae hechos duraderos de este trozo de conversacion. Devuelve SOLO un JSON valido con esta forma:\n"
        '{"decisiones":[{"tema":"...","decision":"...","motivo":"...","contradice_id":""}],'
        '"lecciones":[{"texto":"..."}],'
        '"receta":null}\n'
        "Reglas: si no hay decisiones reales devuelve listas vacias. Si contradice una decision vigente pon su id en contradice_id.\n\n"
        f"Decisiones vigentes:\n{vig}\n\nConversacion:\n{bloque[:12000]}\n"
    )


def _llamar_ollama(url: str, modelo: str, prompt: str, timeout: float = 45.0) -> dict[str, Any]:
    body = json.dumps({"model": modelo, "prompt": prompt, "stream": False, "format": "json"}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = data.get("response", "{}")
    return json.loads(raw) if isinstance(raw, str) else raw


def _llamar_api_externa(url: str, modelo: str, api_key: str, prompt: str, timeout: float = 45.0) -> dict[str, Any]:
    body = json.dumps({
        "model": modelo,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"]
    return json.loads(content)


def _decisiones_vigentes(root: Path) -> list[dict[str, Any]]:
    m = _motor()
    recs = m.load_decisions(Path(root).resolve())
    out = []
    for d in recs:
        if str(d.get("status", "active")).lower() in ("active", "vigente"):
            out.append({
                "id": d.get("id", ""),
                "tema": d.get("title") or d.get("tema") or "",
                "decision": d.get("decision") or "",
                "estado": "vigente",
            })
    return out


def _buscar_contradiccion(prop: dict[str, Any], vigentes: list[dict[str, Any]]) -> dict[str, Any] | None:
    cid = str(prop.get("contradice_id") or "").strip()
    if cid:
        for d in vigentes:
            if str(d.get("id")) == cid:
                return d
    tema_p = re.sub(r"\s+", " ", str(prop.get("tema") or "").lower()).strip()
    dec_p = re.sub(r"\s+", " ", str(prop.get("decision") or "").lower()).strip()
    if not tema_p:
        return None
    for d in vigentes:
        tema_v = re.sub(r"\s+", " ", str(d.get("tema") or "").lower()).strip()
        dec_v = re.sub(r"\s+", " ", str(d.get("decision") or "").lower()).strip()
        if tema_v and (tema_p == tema_v or (len(tema_p) >= 6 and (tema_p in tema_v or tema_v in tema_p))):
            if dec_p != dec_v:
                return d
    return None


def listar_contradicciones(root: Path, solo_abiertas: bool = True) -> list[dict[str, Any]]:
    p = ruta_contradicciones(root)
    if not p.is_file():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not ln.strip():
            continue
        try:
            it = json.loads(ln)
        except Exception:
            continue
        if solo_abiertas and it.get("estado", "abierta") != "abierta":
            continue
        out.append(it)
    return out


def aplicar_limpieza(
    root: Path,
    resultado: dict[str, Any],
    *,
    hashes: list[str] | None = None,
    origen: str = "captura",
) -> dict[str, Any]:
    """Aplica propuestas con Libertad B: guarda automatico lo nuevo; frena contradicciones."""
    root = Path(root).resolve()
    m = _motor()
    vigentes = _decisiones_vigentes(root)
    guardadas: list[dict[str, Any]] = []
    contradicciones: list[dict[str, Any]] = []
    lecciones_ok = 0
    receta_info: dict[str, Any] | None = None

    for prop in resultado.get("decisiones") or []:
        tema = str(prop.get("tema") or "").strip()
        decision = str(prop.get("decision") or "").strip()
        motivo = str(prop.get("motivo") or f"Capturado automaticamente ({origen})").strip()
        if not tema or not decision:
            continue
        # Filtro de secretos antes de tocar memoria oficial
        if m.secret_lines(f"{tema}\n{decision}\n{motivo}"):
            continue

        choca = _buscar_contradiccion(prop, vigentes)
        if choca:
            item_c = {
                "id": f"c-{int(time.time())}-{hashlib.sha256((tema + decision).encode()).hexdigest()[:6]}",
                "fecha": _now_iso(),
                "estado": "abierta",
                "vigente_id": choca.get("id"),
                "vigente_tema": choca.get("tema"),
                "vigente_decision": choca.get("decision"),
                "propuesta_tema": tema,
                "propuesta_decision": decision,
                "propuesta_motivo": motivo,
                "origen": origen,
            }
            prev = ruta_contradicciones(root).read_bytes() if ruta_contradicciones(root).is_file() else b""
            escribir_bytes(
                ruta_contradicciones(root),
                prev + (json.dumps(item_c, ensure_ascii=False) + "\n").encode("utf-8"),
            )
            contradicciones.append(item_c)
            continue

        # Sin contradiccion -> guardar automatico con marca de origen + historial para deshacer en 1 clic
        motivo_auto = f"{motivo} [auto:{origen} {_today()}]"
        rec_dec = m.add_decision(root, title=tema, decision=decision, why=motivo_auto, git=False)
        dec_id = str(rec_dec["id"])
        op_id = f"auto-{dec_id}"
        reg_hist = {
            "op_id": op_id,
            "fecha": _now_iso(),
            "tipo": "decision",
            "decision_id": dec_id,
            "tema": tema,
            "decision": decision,
            "origen": origen,
            "deshecha": False,
        }
        prev_h = ruta_historial_auto(root).read_bytes() if ruta_historial_auto(root).is_file() else b""
        escribir_bytes(
            ruta_historial_auto(root),
            prev_h + (json.dumps(reg_hist, ensure_ascii=False) + "\n").encode("utf-8"),
        )
        guardadas.append({"op_id": op_id, "id": dec_id, "tema": tema})
        vigentes.append({"id": dec_id, "tema": tema, "decision": decision, "estado": "vigente"})

    # Lecciones tecnicas (si caben en 3 KB de memoria/lecciones.md)
    lecc_path = root / "memoria" / "lecciones.md"
    for lec in resultado.get("lecciones") or []:
        txt = str(lec.get("texto") if isinstance(lec, dict) else lec).strip()
        if not txt or m.secret_lines(txt):
            continue
        linea = f"- {_today()}: {txt} [auto:{origen}]\n"
        prev_txt = lecc_path.read_text(encoding="utf-8", errors="ignore") if lecc_path.is_file() else "# Lecciones\n\n"
        if txt.lower() in prev_txt.lower():
            continue
        nuevo = prev_txt.rstrip("\n") + "\n" + linea
        if len(nuevo.encode("utf-8")) <= 3072:
            escribir_bytes(lecc_path, nuevo.encode("utf-8"))
            lecciones_ok += 1

    # Receta (Pieza 3, si viene propuesta y skills vivas esta activo)
    cfg = cargar_config(root)
    if cfg.get("activar_skills_vivas", True) and isinstance(resultado.get("receta"), dict):
        try:
            import skills_vivas

            rec = resultado["receta"]
            receta_info = skills_vivas.crear_o_parchear_skill(
                root=root,
                nombre=str(rec.get("nombre") or ""),
                descripcion=str(rec.get("descripcion") or ""),
                frases_ejemplo=list(rec.get("frases_ejemplo") or []),
                pasos=list(rec.get("pasos") or []),
                errores_evitar=list(rec.get("errores_evitar") or []),
                origen=f"auto:{origen}",
            )
        except Exception as exc:
            receta_info = {"ok": False, "motivo": str(exc)}

    marcados = _marcar_limpiados(root, set(hashes or []))
    return {
        "guardadas": guardadas,
        "contradicciones": contradicciones,
        "lecciones": lecciones_ok,
        "receta": receta_info,
        "eventos_marcados": marcados,
    }


def deshacer_auto(root: Path, op_id: str) -> dict[str, Any]:
    """Deshace en 1 clic una decision guardada automaticamente."""
    root = Path(root).resolve()
    p = ruta_historial_auto(root)
    if not p.is_file():
        return {"ok": False, "motivo": "no_hay_historial"}
    lineas = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    objetivo = None
    nuevas = []
    for ln in lineas:
        if not ln.strip():
            continue
        it = json.loads(ln)
        if it.get("op_id") == op_id or it.get("decision_id") == op_id:
            objetivo = it
            it["deshecha"] = True
        nuevas.append(json.dumps(it, ensure_ascii=False))
    if not objetivo:
        return {"ok": False, "motivo": f"no_encontrado: {op_id}"}

    dec_id = objetivo.get("decision_id")
    if dec_id:
        try:
            _motor().anular_decisiones(root, [str(dec_id)], motivo="deshecha por usuario", reindex=True)
        except Exception:
            dec_path = root / "memoria" / "decisiones.jsonl"
            if dec_path.is_file():
                dlines = dec_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                filtradas = [ln for ln in dlines if ln.strip() and json.loads(ln).get("id") != dec_id]
                escribir_bytes(dec_path, ("\n".join(filtradas) + ("\n" if filtradas else "")).encode("utf-8"))
    escribir_bytes(p, ("\n".join(nuevas) + "\n").encode("utf-8"))
    return {"ok": True, "deshecha": dec_id, "tema": objetivo.get("tema", "")}


def resolver_contradiccion(root: Path, cid: str, accion: str) -> dict[str, Any]:
    """Aprueba (sustituye la vigente con supersede) o descarta una contradiccion pendiente."""
    if accion not in ("aprobar", "descartar"):
        raise IngestaError("accion debe ser 'aprobar' o 'descartar'")
    root = Path(root).resolve()
    p = ruta_contradicciones(root)
    if not p.is_file():
        return {"ok": False, "motivo": "sin_contradicciones"}
    lineas = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    objetivo = None
    nuevas = []
    for ln in lineas:
        if not ln.strip():
            continue
        it = json.loads(ln)
        if it.get("id") == cid and it.get("estado", "abierta") == "abierta":
            objetivo = it
            it["estado"] = "aprobada" if accion == "aprobar" else "descartada"
            it["resuelta_en"] = _now_iso()
        nuevas.append(json.dumps(it, ensure_ascii=False))
    if not objetivo:
        return {"ok": False, "motivo": f"no_encontrada: {cid}"}

    nueva_id = None
    if accion == "aprobar":
        m = _motor()
        rec_new = m.add_decision(
            root,
            title=str(objetivo.get("propuesta_tema") or objetivo.get("vigente_tema") or ""),
            decision=str(objetivo["propuesta_decision"]),
            why=str(objetivo["propuesta_motivo"]),
            supersedes=str(objetivo["vigente_id"]),
            git=False,
        )
        nueva_id = str(rec_new["id"])
    escribir_bytes(p, ("\n".join(nuevas) + "\n").encode("utf-8"))
    return {"ok": True, "id": cid, "accion": accion, "nueva_decision_id": nueva_id}


def limpiar_pendientes(root: Path, cerebro: str = "") -> dict[str, Any]:
    """Ejecuta el limpiador ultra-simple con el cerebro configurado (agente, ollama o api)."""
    root = Path(root).resolve()
    cfg = cargar_config(root)
    prep = preparar_limpieza(root)
    if not prep["hay_pendientes"]:
        return {"estado": "sin_pendientes", "total": 0}

    modo = cerebro or cfg.get("cerebro", "agente")
    if modo == "agente":
        # Por defecto: devuelve el bloque listo para la propia IA abierta (0 EUR extra)
        return {
            "estado": "listo_para_agente",
            "total": prep["total"],
            "hashes": prep["hashes"],
            "bloque": prep["bloque"],
            "candidato_receta": prep["candidato_receta"],
        }

    vigentes = _decisiones_vigentes(root)
    prompt = _prompt_extractor(prep["bloque"], vigentes)
    if modo == "ollama":
        res_llm = _llamar_ollama(cfg["ollama_url"], cfg["ollama_modelo"], prompt)
        aplicado = aplicar_limpieza(root, res_llm, hashes=prep["hashes"], origen="ollama")
        return {"estado": "aplicado", "cerebro": "ollama", **aplicado}

    if modo == "api":
        api_key = os.environ.get(str(cfg.get("api_key_env") or "CERTEZA_EXTRACTOR_API_KEY"), "").strip()
        if not cfg.get("api_url") or not cfg.get("api_modelo") or not api_key:
            raise IngestaError("Falta configurar api_url, api_modelo o la variable de entorno con la API key")
        res_llm = _llamar_api_externa(cfg["api_url"], cfg["api_modelo"], api_key, prompt)
        aplicado = aplicar_limpieza(root, res_llm, hashes=prep["hashes"], origen="api")
        return {"estado": "aplicado", "cerebro": "api", **aplicado}

    raise IngestaError(f"Cerebro desconocido: {modo}")
