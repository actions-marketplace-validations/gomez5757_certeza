"""Comando CLI `certeza capturar` (alias: `capture`, `watch`): captura continua, continuidad y limpieza."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def registrar(sub) -> None:
    p = sub.add_parser(
        "capturar",
        aliases=["capture", "watch"],
        help="Captura continua incremental, libreta de borrador cifrada y limpieza simple.",
    )
    ss = p.add_subparsers(dest="cap_accion", required=True)

    p_act = ss.add_parser("activar", aliases=["enable", "on"], help="Activa la captura continua en un proyecto.")
    p_act.add_argument("--carpeta", default=".")
    p_act.add_argument("--fuente", action="append", default=[], help="Ruta adicional (JSONL, EML, MBOX o carpeta).")
    p_act.add_argument("--con-razonamiento", action="store_true", help="Incluir extracto de razonamiento interno.")
    p_act.add_argument("--solo-local", action="store_true", help="No sincronizar borradores con la nube.")
    p_act.add_argument("--cerebro", choices=["agente", "ollama", "api"], default="agente")
    p_act.add_argument("--json", action="store_true")

    p_est = ss.add_parser("estado", aliases=["status"], help="Muestra estado real de fuentes, pendientes y avisos.")
    p_est.add_argument("--carpeta", default=".")
    p_est.add_argument("--json", action="store_true")

    p_pul = ss.add_parser("pulso", aliases=["tick", "sync"], help="Ejecuta 1 pasada incremental sobre las fuentes.")
    p_pul.add_argument("--carpeta", default=".")
    p_pul.add_argument("--archivo", action="append", default=[], help="Archivo(s) especificos a leer.")
    p_pul.add_argument("--sin-nube", action="store_true")
    p_pul.add_argument("--json", action="store_true")

    p_cont = ss.add_parser("continuidad", aliases=["recent"], help="Muestra el bloque breve de continuidad reciente.")
    p_cont.add_argument("--carpeta", default=".")
    p_cont.add_argument("--max-chars", type=int, default=1800)

    p_lim = ss.add_parser("limpiar", aliases=["clean"], help="Pasa a limpio los borradores pendientes.")
    p_lim.add_argument("--carpeta", default=".")
    p_lim.add_argument("--cerebro", choices=["", "agente", "ollama", "api"], default="")
    p_lim.add_argument("--json", action="store_true")

    p_ap = ss.add_parser("aplicar", aliases=["apply"], help="Aplica un JSON de limpieza generado por el agente.")
    p_ap.add_argument("resultado", help="Ruta al archivo JSON o '-' para stdin.")
    p_ap.add_argument("--carpeta", default=".")
    p_ap.add_argument("--origen", default="agente")
    p_ap.add_argument("--json", action="store_true")

    p_und = ss.add_parser("deshacer", aliases=["undo"], help="Deshace en 1 clic una decision guardada automaticamente.")
    p_und.add_argument("op_id")
    p_und.add_argument("--carpeta", default=".")
    p_und.add_argument("--json", action="store_true")

    p_res = ss.add_parser("resolver", aliases=["resolve"], help="Aprueba o descarta una contradiccion pendiente.")
    p_res.add_argument("cid", help="ID de la contradiccion.")
    p_res.add_argument("decision", choices=["aprobar", "descartar", "approve", "discard"])
    p_res.add_argument("--carpeta", default=".")
    p_res.add_argument("--json", action="store_true")

    p_cfg = ss.add_parser("config", help="Ajusta opciones de captura (razonamiento, cerebro, solo-local).")
    p_cfg.add_argument("--carpeta", default=".")
    p_cfg.add_argument("--con-razonamiento", dest="raz", action="store_true", default=None)
    p_cfg.add_argument("--sin-razonamiento", dest="raz", action="store_false")
    p_cfg.add_argument("--solo-local", dest="solo_local", action="store_true", default=None)
    p_cfg.add_argument("--con-nube", dest="solo_local", action="store_false")
    p_cfg.add_argument("--cerebro", choices=["agente", "ollama", "api"], default=None)
    p_cfg.add_argument("--ollama-modelo", default=None)
    p_cfg.add_argument("--ollama-url", default=None)
    p_cfg.add_argument("--api-url", default=None)
    p_cfg.add_argument("--api-modelo", default=None)
    p_cfg.add_argument("--json", action="store_true")


def _emit(data: dict, as_json: bool, texto: str = "") -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif texto:
        print(texto)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def ejecutar(args) -> None:
    from ingesta import captura

    root = Path(getattr(args, "carpeta", ".")).expanduser().resolve()
    act = args.cap_accion
    as_json = bool(getattr(args, "json", False))

    if act in ("activar", "enable", "on"):
        cfg = captura.cargar_config(root)
        fuentes = list(cfg.get("fuentes") or [])
        for f in args.fuente:
            if f not in fuentes:
                fuentes.append(f)
        nuevo = captura.guardar_config(
            root,
            {
                "activa": True,
                "fuentes": fuentes,
                "incluir_razonamiento": bool(args.con_razonamiento),
                "solo_local": bool(args.solo_local),
                "cerebro": args.cerebro,
            },
        )
        _emit(nuevo, as_json, f"[OK] Captura continua activada en {root} (cerebro={nuevo['cerebro']}, razonamiento={nuevo['incluir_razonamiento']}, solo_local={nuevo['solo_local']}).")
        return

    if act in ("estado", "status"):
        est = captura.estado_captura(root)
        lineas = [
            f"Captura: {'ACTIVA' if est['activa'] else 'INACTIVA'} | estado={est['estado_global']} | cerebro={est['cerebro']} | razonamiento={est['incluir_razonamiento']} | solo_local={est['solo_local']}",
            f"Pendientes de limpiar: {est['eventos_pendientes']} | Contradicciones abiertas: {est['contradicciones_abiertas']}",
        ]
        for f in est["fuentes"]:
            lineas.append(f"  - [{f['estado']}] {f['origen']}: {f['ruta']} (ultimo={f['ultimo_sello']})")
        _emit(est, as_json, "\n".join(lineas))
        return

    if act in ("pulso", "tick", "sync"):
        archivos = [Path(a) for a in args.archivo] if args.archivo else None
        res = captura.pulso_captura(root, fuentes=archivos, sincronizar_nube=not args.sin_nube)
        _emit(res, as_json, f"[OK] Pulso: {res['procesadas']} fuente(s), {res['nuevos']} evento(s) nuevo(s), {res['secretos_filtrados']} secreto(s) filtrado(s), nube={res['nube'].get('estado')}.")
        return

    if act in ("continuidad", "recent"):
        txt = captura.resumen_continuidad(root, max_chars=args.max_chars)
        print(txt or "(Sin continuidad reciente en los ultimos 7 dias)")
        return

    if act in ("limpiar", "clean"):
        res = captura.limpiar_pendientes(root, cerebro=args.cerebro)
        if res.get("estado") == "sin_pendientes":
            _emit(res, as_json, "Sin eventos pendientes de limpiar.")
        elif res.get("estado") == "listo_para_agente":
            _emit(res, as_json, f"Pendientes: {res['total']} evento(s).\n\n{res['bloque']}")
        else:
            _emit(res, as_json, f"[OK] Limpieza ({res.get('cerebro')}): {len(res.get('guardadas', []))} guardadas, {len(res.get('contradicciones', []))} contradicciones, {res.get('lecciones', 0)} lecciones.")
        return

    if act in ("aplicar", "apply"):
        raw = sys.stdin.read() if args.resultado == "-" else Path(args.resultado).read_text(encoding="utf-8")
        data = json.loads(raw)
        hashes = data.pop("hashes", None)
        res = captura.aplicar_limpieza(root, data, hashes=hashes, origen=args.origen)
        _emit(res, as_json, f"[OK] Aplicado: {len(res['guardadas'])} guardadas, {len(res['contradicciones'])} contradicciones, {res['lecciones']} lecciones.")
        return

    if act in ("deshacer", "undo"):
        res = captura.deshacer_auto(root, args.op_id)
        if not res.get("ok"):
            print(f"[ERROR] {res.get('motivo')}", file=sys.stderr)
            sys.exit(1)
        _emit(res, as_json, f"[OK] Deshecha decision automatica {res['deshecha']} ({res['tema']}).")
        return

    if act in ("resolver", "resolve"):
        acc = "aprobar" if args.decision in ("aprobar", "approve") else "descartar"
        res = captura.resolver_contradiccion(root, args.cid, acc)
        if not res.get("ok"):
            print(f"[ERROR] {res.get('motivo')}", file=sys.stderr)
            sys.exit(1)
        _emit(res, as_json, f"[OK] Contradiccion {args.cid} -> {acc} (nueva_id={res.get('nueva_decision_id')}).")
        return

    if act == "config":
        upd = {}
        if args.raz is not None:
            upd["incluir_razonamiento"] = args.raz
        if args.solo_local is not None:
            upd["solo_local"] = args.solo_local
        if args.cerebro is not None:
            upd["cerebro"] = args.cerebro
        if args.ollama_modelo is not None:
            upd["ollama_modelo"] = args.ollama_modelo
        if args.ollama_url is not None:
            upd["ollama_url"] = args.ollama_url
        if args.api_url is not None:
            upd["api_url"] = args.api_url
        if args.api_modelo is not None:
            upd["api_modelo"] = args.api_modelo
        nuevo = captura.guardar_config(root, upd) if upd else captura.cargar_config(root)
        _emit(nuevo, as_json)
