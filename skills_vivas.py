"""Recetas/Skills vivas para certeza (Pieza 3): creacion automatica, parcheo seguro, sugerencia en 1 linea y poda.

- Recetas de proyecto: `<root>/memoria/skills/<nombre>/SKILL.md` (viajan con el proyecto y suben cifradas a la nube).
- Recetas globales: `~/.agents/skills-catalogo/<nombre>/SKILL.md` (solo con promocion explicita del usuario).
- Parcheo seguro: siempre lee entera la receta actual, guarda copia previa en `.historial/` para deshacer en 1 clic,
  y nunca pisa una receta confirmada si el cambio la contradice.
- Sugerencia en 1 linea: busca a la vez en recetas del proyecto + catalogo global y solo avisa si supera el umbral.
- Salud y poda: cuenta usos/fallos; sugiere subir a global tras 3 exitos y avisa si lleva >=60 dias sin uso o >=2 fallos.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import skills_catalogo as sc

DIAS_INACTIVA_DEFECTO = 60
UMBRAL_SUGERENCIA_DEFECTO = 0.34

_RE_SECRETO = re.compile(
    r"(?i)(?:sk-[a-z0-9]{16,}|ghp_[a-z0-9]{20,}|AIza[0-9A-Za-z\-_]{25,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def _slug(texto: str, max_len: int = 48) -> str:
    s = sc._quitar_acentos(texto.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return (s[:max_len].strip("-") or "receta")


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _dir_skills_proyecto(root: Path) -> Path:
    return Path(root).resolve() / "memoria" / "skills"


def _dir_historial(root: Path) -> Path:
    d = _dir_skills_proyecto(root) / ".historial"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ruta_uso(root: Path | None) -> Path:
    if root is not None:
        d = Path(root).resolve() / "memoria" / ".mem"
        d.mkdir(parents=True, exist_ok=True)
        return d / "skills-uso.json"
    d = Path.home() / ".certeza"
    d.mkdir(parents=True, exist_ok=True)
    return d / "skills-uso.json"


def _ruta_pendientes(root: Path) -> Path:
    d = Path(root).resolve() / "memoria" / ".mem"
    d.mkdir(parents=True, exist_ok=True)
    return d / "skills-pendientes.jsonl"


def _cargar_uso(root: Path | None) -> dict[str, dict[str, Any]]:
    p = _ruta_uso(root)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _guardar_uso(root: Path | None, data: dict[str, dict[str, Any]]) -> None:
    p = _ruta_uso(root)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def _contiene_secreto(texto: str) -> bool:
    if _RE_SECRETO.search(texto):
        return True
    try:
        import registro

        m = registro.cargar_motor()
        return bool(m.secret_lines(texto))
    except Exception:
        return False


def _render_skill_md(
    nombre: str,
    descripcion: str,
    frases_ejemplo: list[str],
    pasos: list[str],
    errores_evitar: list[str],
    *,
    estado: str = "automatica",
    origen: str = "auto",
    creada: str = "",
    actualizada: str = "",
) -> str:
    creada = creada or _today()
    actualizada = actualizada or creada
    frases_limpias = [f.strip() for f in frases_ejemplo if f and f.strip()]
    pasos_limpios = [p.strip() for p in pasos if p and p.strip()]
    err_limpios = [e.strip() for e in errores_evitar if e and e.strip()]

    fm = [
        "---",
        f"name: {nombre}",
        f"description: {descripcion.strip()}",
        f"estado: {estado}",
        f"origen: {origen}",
        f"creada: {creada}",
        f"actualizada: {actualizada}",
    ]
    if frases_limpias:
        fm.append("frases_ejemplo: " + " | ".join(frases_limpias))
    fm.append("---")

    cuerpo = [
        f"# {nombre}",
        "",
        "## Cuando usarla",
        descripcion.strip(),
        "",
        "## Pasos",
    ]
    for i, paso in enumerate(pasos_limpios, start=1):
        cuerpo.append(f"{i}. {paso}")
    if err_limpios:
        cuerpo.extend(["", "## Errores a evitar"])
        for err in err_limpios:
            cuerpo.append(f"- {err}")
    if frases_limpias:
        cuerpo.extend(["", "## Frases tipicas"])
        for fr in frases_limpias:
            cuerpo.append(f"- {fr}")
    return "\n".join(fm) + "\n\n" + "\n".join(cuerpo) + "\n"


def _parsear_skill_completa(raw: str) -> dict[str, Any]:
    meta, cuerpo = sc._parsear_frontmatter(raw)
    frases = [x.strip() for x in meta.get("frases_ejemplo", "").split("|") if x.strip()]
    pasos: list[str] = []
    errores: list[str] = []
    seccion = ""
    for ln in cuerpo.splitlines():
        s = ln.strip()
        low = sc._quitar_acentos(s.lower())
        if low.startswith("## pasos"):
            seccion = "pasos"
            continue
        if low.startswith("## errores"):
            seccion = "errores"
            continue
        if low.startswith("## frases"):
            seccion = "frases"
            continue
        if low.startswith("## "):
            seccion = ""
            continue
        if seccion == "pasos":
            m = re.match(r"^\d+\.\s+(.*)$", s)
            if m:
                pasos.append(m.group(1).strip())
            elif s.startswith("- "):
                pasos.append(s[2:].strip())
        elif seccion == "errores" and s.startswith("- "):
            errores.append(s[2:].strip())
        elif seccion == "frases" and s.startswith("- "):
            fr = s[2:].strip()
            if fr and fr not in frases:
                frases.append(fr)
    return {
        "meta": meta,
        "cuerpo": cuerpo,
        "frases_ejemplo": frases,
        "pasos": pasos,
        "errores_evitar": errores,
    }


def crear_o_parchear_skill(
    root: Path,
    nombre: str,
    descripcion: str,
    frases_ejemplo: list[str] | None = None,
    pasos: list[str] | None = None,
    errores_evitar: list[str] | None = None,
    *,
    origen: str = "auto",
    confirmada: bool = False,
    reemplazar_pasos: bool = False,
) -> dict[str, Any]:
    """Crea una receta nueva en memoria/skills/ o parchea la existente guardando copia previa."""
    root = Path(root).resolve()
    nom = _slug(nombre)
    frases = [f.strip() for f in (frases_ejemplo or []) if f and f.strip()]
    nuevos_pasos = [p.strip() for p in (pasos or []) if p and p.strip()]
    nuevos_err = [e.strip() for e in (errores_evitar or []) if e and e.strip()]

    texto_check = "\n".join([nom, descripcion, *frases, *nuevos_pasos, *nuevos_err])
    if _contiene_secreto(texto_check):
        return {"ok": False, "motivo": "secreto_detectado", "nombre": nom}

    dest = _dir_skills_proyecto(root) / nom / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Caso 1: ya existe -> leer entera primero, respaldar y parchear
    if dest.is_file():
        actual_raw = dest.read_text(encoding="utf-8", errors="replace")
        parsed = _parsear_skill_completa(actual_raw)
        meta = parsed["meta"]
        estado_actual = meta.get("estado", "automatica")

        if estado_actual == "confirmada" and reemplazar_pasos and not confirmada:
            pend = {
                "fecha": _today(),
                "nombre": nom,
                "motivo": "contradice_receta_confirmada",
                "pasos_propuestos": nuevos_pasos,
                "errores_propuestos": nuevos_err,
                "origen": origen,
            }
            p_pend = _ruta_pendientes(root)
            prev = p_pend.read_text(encoding="utf-8") if p_pend.is_file() else ""
            p_pend.write_text(prev + json.dumps(pend, ensure_ascii=False) + "\n", encoding="utf-8")
            return {"ok": False, "motivo": "contradice_receta_confirmada", "nombre": nom, "ruta": str(dest)}

        # Copia de seguridad antes de parchear (para deshacer en 1 clic)
        ts_bak = time.strftime("%Y%m%d-%H%M%S", time.localtime()) + f"-{int((time.time() % 1) * 1000):03d}"
        bak = _dir_historial(root) / f"{nom}-{ts_bak}.md"
        bak.write_text(actual_raw, encoding="utf-8")

        pasos_final = list(nuevos_pasos) if reemplazar_pasos else list(parsed["pasos"])
        if not reemplazar_pasos:
            existentes_low = {p.lower() for p in pasos_final}
            for p in nuevos_pasos:
                if p.lower() not in existentes_low:
                    pasos_final.append(p)
                    existentes_low.add(p.lower())

        err_final = list(parsed["errores_evitar"])
        err_low = {e.lower() for e in err_final}
        for e in nuevos_err:
            if e.lower() not in err_low:
                err_final.append(e)
                err_low.add(e.lower())

        fr_final = list(parsed["frases_ejemplo"])
        fr_low = {f.lower() for f in fr_final}
        for f in frases:
            if f.lower() not in fr_low:
                fr_final.append(f)
                fr_low.add(f.lower())

        desc_final = descripcion.strip() or meta.get("description", nom)
        estado_final = "confirmada" if confirmada else estado_actual
        nuevo_md = _render_skill_md(
            nom,
            desc_final,
            fr_final,
            pasos_final,
            err_final,
            estado=estado_final,
            origen=meta.get("origen", origen),
            creada=meta.get("creada", _today()),
            actualizada=_today(),
        )
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(nuevo_md, encoding="utf-8")
        tmp.replace(dest)
        return {
            "ok": True,
            "accion": "parcheada",
            "nombre": nom,
            "ruta": str(dest),
            "copia_seguridad": str(bak),
        }

    # Caso 2: receta nueva
    nuevo_md = _render_skill_md(
        nom,
        descripcion.strip() or nom,
        frases,
        nuevos_pasos,
        nuevos_err,
        estado="confirmada" if confirmada else "automatica",
        origen=origen,
    )
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(nuevo_md, encoding="utf-8")
    tmp.replace(dest)
    return {"ok": True, "accion": "creada", "nombre": nom, "ruta": str(dest), "estado": "confirmada" if confirmada else "automatica"}


def deshacer_skill(root: Path, nombre: str) -> dict[str, Any]:
    """Restaura la ultima copia previa de una receta o elimina una receta automatica nueva."""
    root = Path(root).resolve()
    nom = _slug(nombre)
    dest = _dir_skills_proyecto(root) / nom / "SKILL.md"
    hist = _dir_historial(root)
    copias = sorted(hist.glob(f"{nom}-*.md"))
    if copias:
        ultima = copias[-1]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(ultima.read_text(encoding="utf-8"), encoding="utf-8")
        ultima.unlink(missing_ok=True)
        return {"ok": True, "accion": "restaurada", "nombre": nom, "desde": ultima.name}
    if dest.is_file():
        meta, _ = sc._parsear_frontmatter(dest.read_text(encoding="utf-8", errors="replace"))
        if meta.get("estado") == "automatica":
            shutil.rmtree(dest.parent, ignore_errors=True)
            return {"ok": True, "accion": "eliminada", "nombre": nom}
        return {"ok": False, "motivo": "receta_confirmada_sin_historial", "nombre": nom}
    return {"ok": False, "motivo": "no_existe", "nombre": nom}


def promover_skill(root: Path, nombre: str, catalogo: Path | str | None = None) -> dict[str, Any]:
    """Sube una receta del proyecto al catalogo global para todos los proyectos."""
    root = Path(root).resolve()
    nom = _slug(nombre)
    src = _dir_skills_proyecto(root) / nom / "SKILL.md"
    if not src.is_file():
        return {"ok": False, "motivo": "no_existe_en_proyecto", "nombre": nom}
    raw = src.read_text(encoding="utf-8", errors="replace")
    parsed = _parsear_skill_completa(raw)
    meta = parsed["meta"]
    dest_dir = sc.dir_catalogo(catalogo) / nom
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "SKILL.md"
    md_global = _render_skill_md(
        nom,
        meta.get("description", nom),
        parsed["frases_ejemplo"],
        parsed["pasos"],
        parsed["errores_evitar"],
        estado="confirmada",
        origen=f"promovida:{root.name}",
        creada=meta.get("creada", _today()),
        actualizada=_today(),
    )
    dest.write_text(md_global, encoding="utf-8")
    return {"ok": True, "nombre": nom, "destino": str(dest)}


def registrar_uso_skill(nombre: str, root: Path | None = None, exito: bool = True) -> dict[str, Any]:
    nom = _slug(nombre)
    uso = _cargar_uso(root)
    it = uso.get(nom) or {"usos": 0, "exitos": 0, "fallos": 0, "ultimo_uso": ""}
    it["usos"] = int(it.get("usos", 0)) + 1
    if exito:
        it["exitos"] = int(it.get("exitos", 0)) + 1
    else:
        it["fallos"] = int(it.get("fallos", 0)) + 1
    it["ultimo_uso"] = _today()
    uso[nom] = it
    _guardar_uso(root, uso)

    sugerir_promover = False
    if root is not None:
        p = _dir_skills_proyecto(root) / nom / "SKILL.md"
        if p.is_file():
            meta, _ = sc._parsear_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
            if meta.get("estado") == "automatica" and it["exitos"] >= 3:
                sugerir_promover = True
    return {"nombre": nom, **it, "sugerir_promover": sugerir_promover}


def revisar_salud_skills(root: Path | None = None, dias_inactiva: int = DIAS_INACTIVA_DEFECTO) -> dict[str, Any]:
    """Detecta recetas automaticas inactivas (>=60d) o con >=2 fallos, y candidatas a promover (>=3 exitos)."""
    uso = _cargar_uso(root)
    ahora = datetime.now()
    archivar: list[dict[str, Any]] = []
    promover: list[dict[str, Any]] = []

    if root is not None:
        sdir = _dir_skills_proyecto(root)
        if sdir.is_dir():
            for d in sorted(sdir.iterdir()):
                if not d.is_dir() or d.name.startswith("."):
                    continue
                md = d / "SKILL.md"
                if not md.is_file():
                    continue
                meta, _ = sc._parsear_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
                nom = meta.get("name", d.name)
                st = uso.get(nom) or {"usos": 0, "exitos": 0, "fallos": 0, "ultimo_uso": ""}
                ref_fecha = st.get("ultimo_uso") or meta.get("creada") or _today()
                try:
                    dias = (ahora - datetime.strptime(ref_fecha[:10], "%Y-%m-%d")).days
                except Exception:
                    dias = 0
                if meta.get("estado") == "automatica":
                    if int(st.get("fallos", 0)) >= 2:
                        archivar.append({"nombre": nom, "motivo": f"{st['fallos']} fallos", "dias": dias})
                    elif dias >= dias_inactiva:
                        archivar.append({"nombre": nom, "motivo": f"{dias} dias sin uso", "dias": dias})
                    elif int(st.get("exitos", 0)) >= 3:
                        promover.append({"nombre": nom, "exitos": st["exitos"]})
    return {"archivar_o_revisar": archivar, "promover_a_global": promover}


# =====================================================================
# Sugerencia en 1 linea (proyecto + catalogo global)
# =====================================================================
def _escanear_skills_proyecto(root: Path | None) -> list[dict[str, Any]]:
    if root is None:
        return []
    sdir = _dir_skills_proyecto(root)
    if not sdir.is_dir():
        return []
    items = []
    for d in sorted(sdir.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        md = d / "SKILL.md"
        if not md.is_file():
            continue
        raw = md.read_text(encoding="utf-8", errors="replace")
        parsed = _parsear_skill_completa(raw)
        meta = parsed["meta"]
        items.append({
            "nombre": meta.get("name", d.name),
            "descripcion": meta.get("description", ""),
            "frases_ejemplo": parsed["frases_ejemplo"],
            "cuerpo": parsed["cuerpo"][:1200],
            "ruta": str(md.resolve()),
            "ambito": "proyecto",
        })
    return items


def _tokens_set(texto: str) -> set[str]:
    return set(sc._tokens_consulta(texto))


def _score_lexico(q_tokens: set[str], q_raw: str, item: dict[str, Any]) -> float:
    if not q_tokens:
        return 0.0
    nom_t = _tokens_set(item.get("nombre", ""))
    desc_t = _tokens_set(item.get("descripcion", ""))
    frases_list = item.get("frases_ejemplo") or []
    fr_t = _tokens_set(" ".join(frases_list))
    cuerpo_t = _tokens_set(item.get("cuerpo", ""))

    # Cobertura ponderada de los tokens de la consulta
    aciertos = 0.0
    hits_fuertes = 0
    for t in q_tokens:
        if t in nom_t:
            aciertos += 1.35
            hits_fuertes += 1
        elif t in fr_t:
            aciertos += 1.15
            hits_fuertes += 1
        elif t in desc_t:
            aciertos += 0.90
            hits_fuertes += 1
        elif t in cuerpo_t:
            aciertos += 0.35

    # Evitar falsos positivos por una sola palabra suelta generica
    q_norm = sc._quitar_acentos(q_raw.lower())
    nom_norm = sc._quitar_acentos(item.get("nombre", "").lower()).replace("-", " ")
    exacto = 0.35 if (len(nom_norm) >= 4 and nom_norm in q_norm) else 0.0
    if hits_fuertes < 2 and exacto == 0.0:
        return 0.0

    cobertura = aciertos / max(len(q_tokens), 2)

    # Bonus por frase de ejemplo muy parecida (Jaccard sobre tokens)
    mejor_frase = 0.0
    for fr in frases_list:
        ft = _tokens_set(fr)
        if not ft:
            continue
        inter = len(q_tokens & ft)
        union = len(q_tokens | ft)
        if union:
            mejor_frase = max(mejor_frase, inter / union)

    score = min(1.0, cobertura * 0.65 + mejor_frase * 0.45 + exacto)
    if item.get("ambito") == "proyecto" and score > 0.15:
        score = min(1.0, score + 0.06)
    return score


def sugerir_skill(
    consulta: str,
    root: Path | None = None,
    catalogo: Path | str | None = None,
    *,
    umbral: float = UMBRAL_SUGERENCIA_DEFECTO,
    con_semantico: bool = False,
) -> dict[str, Any]:
    """Busca en recetas del proyecto + catalogo global y devuelve aviso de 1 linea solo si supera el umbral."""
    t0 = time.perf_counter()
    consulta = (consulta or "").strip()
    if not consulta or len(consulta) < 3:
        return {"sugerencia": "", "mejor": None, "score": 0.0, "candidatas": [], "ms": 0}

    # 1. Recetas del proyecto + catalogo global
    candidatas_raw: list[dict[str, Any]] = _escanear_skills_proyecto(root)
    vistas = {c["nombre"].lower() for c in candidatas_raw}
    _, globales = sc.escanear_catalogo(catalogo)
    for g in globales:
        if g["nombre"].lower() in vistas:
            continue
        # Leer frases_ejemplo si existen en el SKILL.md global
        frases: list[str] = []
        try:
            raw_g = Path(g["ruta"]).read_text(encoding="utf-8", errors="replace")
            meta_g, _ = sc._parsear_frontmatter(raw_g)
            frases = [x.strip() for x in meta_g.get("frases_ejemplo", "").split("|") if x.strip()]
        except Exception:
            pass
        candidatas_raw.append({
            "nombre": g["nombre"],
            "descripcion": g["descripcion"],
            "frases_ejemplo": frases,
            "cuerpo": g.get("cuerpo", ""),
            "ruta": g["ruta"],
            "ambito": "global",
        })

    if not candidatas_raw:
        return {"sugerencia": "", "mejor": None, "score": 0.0, "candidatas": [], "ms": 0}

    q_tokens = _tokens_set(consulta)
    puntuadas: list[dict[str, Any]] = []

    # Opcional: similitud semantica si esta activa y disponible
    sem_map: dict[str, float] = {}
    if con_semantico:
        m, ctx = sc._cargar_semantica()
        if m and ctx:
            try:
                q_pref = str(ctx.get("q_prefix") or "")
                p_pref = str(ctx.get("p_prefix") or "")
                q_emb = m.embed_texts(ctx, [f"{q_pref}{consulta}"])[0]
                qv = tuple(float(x) for x in q_emb)
                qnorm = math.sqrt(sum(x * x for x in qv)) or 1.0
                textos = [
                    f"{p_pref}{c['nombre']}: {c['descripcion']}. {' '.join(c['frases_ejemplo'])}"
                    for c in candidatas_raw
                ]
                embs = m.embed_texts(ctx, textos)
                for c, emb in zip(candidatas_raw, embs):
                    dv = tuple(float(x) for x in emb)
                    dnorm = math.sqrt(sum(x * x for x in dv)) or 1.0
                    sem_map[c["nombre"]] = max(0.0, sc._dot(qv, dv) / (qnorm * dnorm))
            except Exception:
                sem_map = {}

    for c in candidatas_raw:
        s_lex = _score_lexico(q_tokens, consulta, c)
        s_sem = sem_map.get(c["nombre"], 0.0)
        score = max(s_lex, s_sem * 0.85) if s_sem else s_lex
        puntuadas.append({
            "nombre": c["nombre"],
            "ambito": c["ambito"],
            "descripcion": c["descripcion"],
            "ruta": c["ruta"],
            "score": round(score, 4),
            "score_lex": round(s_lex, 4),
            "score_sem": round(s_sem, 4),
        })

    puntuadas.sort(key=lambda x: x["score"], reverse=True)
    mejor = puntuadas[0]
    sug = ""
    if mejor["score"] >= umbral:
        desc_corta = (mejor["descripcion"] or "").strip()
        if len(desc_corta) > 100:
            desc_corta = desc_corta[:97].rstrip() + "..."
        sug = f"Receta disponible: `{mejor['nombre']}` ({mejor['ambito']}) — {desc_corta} [{mejor['ruta']}]"

    return {
        "sugerencia": sug,
        "mejor": mejor if sug else None,
        "score": mejor["score"],
        "candidatas": puntuadas[:3],
        "ms": round((time.perf_counter() - t0) * 1000),
    }
