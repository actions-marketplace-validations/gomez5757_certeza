# =====================================================================
# REGISTRO DE CONSULTAS (privado: sin texto literal salvo opt-in)
# =====================================================================
LOG_MAX_BYTES = 1024 * 1024


def _query_hash(query: str) -> str:
    import hashlib

    return hashlib.sha256(" ".join(fold(query).split()).encode("utf-8")).hexdigest()[:12]


def _clean_ids(ids: list[str] | tuple[str, ...] | None) -> str:
    if not ids:
        return ""
    limpios = []
    for raw in ids:
        if not raw:
            continue
        s = re.sub(r"[\t\r\n,]+", "", str(raw)).strip()[:64]
        if s:
            limpios.append(s)
        if len(limpios) >= 10:
            break
    return ",".join(limpios)


def log_query(root: Path, cmd: str, query: str, hits: int, elapsed_ms: float, capa: str = "",
              ids: list[str] | tuple[str, ...] | None = None) -> None:
    if os.environ.get("MEM_NO_LOG") == "1":
        return
    try:
        log_path = mem_dir(root) / "query.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        cfg = load_config(root)
        _migrate_query_log(log_path, cfg)
        text = ""
        if cfg.get("log_consultas_texto") is True:
            text = re.sub(r"[\t\r\n]+", " ", query).strip()[:200]
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        ids_col = _clean_ids(ids)
        tail = f"\t{ids_col}" if ids_col else ""
        line = f"v2\t{ts}\t{cmd}\t{hits}\t{elapsed_ms:.1f}\t{capa}\t{len(query)}\t{_query_hash(query)}\t{text}{tail}\n"
        with open(log_path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line)
    except OSError:
        pass


def _migrate_query_log(log_path: Path, cfg: dict) -> None:
    """Rota el log si crece y quita el texto literal de lineas antiguas (formato v1)."""
    if not log_path.exists():
        return
    size = log_path.stat().st_size
    with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
    if first.startswith("v2\t") and size <= LOG_MAX_BYTES:
        return
    keep_text = cfg.get("log_consultas_texto") is True
    out = []
    for line in read_text(log_path).splitlines():
        parts = line.split("\t")
        if parts and parts[0] == "v2":
            out.append(line)
        elif len(parts) >= 5:
            q = parts[4]
            out.append("\t".join(["v2", parts[0], parts[1], parts[2], parts[3], "", str(len(q)), _query_hash(q),
                                  q if keep_text else ""]))
    write_atomic(log_path, "\n".join(out[-5000:]) + ("\n" if out else ""))


def _parse_ts_sec(ts: str) -> float | None:
    try:
        return time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def stats_report(root: Path) -> str:
    log_path = mem_dir(root) / "query.log"
    if not log_path.exists():
        return "Sin consultas registradas todavia en memoria/.mem/query.log."
    _migrate_query_log(log_path, load_config(root))
    by_cmd: dict[str, dict] = {}
    zero: dict[str, list] = {}
    capas: dict[str, int] = {}
    total = 0
    total_ms = 0.0
    # Seguimiento de flujo real: busqueda -> expand (<=120 s) o re-busqueda sin abrir
    busquedas = 0
    busquedas_abiertas = 0
    rebusquedas_sin_abrir = 0
    expands_con_lista = 0
    expands_en_lista = 0
    last_search_ts: float | None = None
    last_search_ids: list[str] = []
    last_search_opened = False
    for l in read_text(log_path).splitlines():
        parts = l.split("\t")
        if len(parts) < 9 or parts[0] != "v2":
            continue
        cmd = parts[2]
        try:
            hits, ms = int(parts[3]), float(parts[4])
        except ValueError:
            continue
        ids = [x for x in parts[9].split(",") if x] if len(parts) >= 10 and parts[9] else []
        ts_sec = _parse_ts_sec(parts[1])
        total += 1
        total_ms += ms
        st = by_cmd.setdefault(cmd, {"total": 0, "zeros": 0, "ms": 0.0})
        st["total"] += 1
        st["ms"] += ms
        if parts[5]:
            capas[parts[5]] = capas.get(parts[5], 0) + 1
        if hits == 0:
            st["zeros"] += 1
            if cmd in ("search", "ask"):
                z = zero.setdefault(parts[7], [0, parts[8]])
                z[0] += 1
        if cmd in ("search", "ask"):
            if (last_search_ts is not None and not last_search_opened
                    and ts_sec is not None and 0 <= ts_sec - last_search_ts <= 120):
                rebusquedas_sin_abrir += 1
            busquedas += 1
            last_search_ts = ts_sec
            last_search_ids = ids
            last_search_opened = False
        elif cmd == "expand":
            if last_search_ts is not None and ts_sec is not None and 0 <= ts_sec - last_search_ts <= 120:
                if not last_search_opened:
                    busquedas_abiertas += 1
                    last_search_opened = True
                if last_search_ids and ids:
                    expands_con_lista += 1
                    if ids[0] in last_search_ids:
                        expands_en_lista += 1
    if total == 0:
        return "Sin consultas validas registradas."
    out = [f"Consultas registradas: {total} | Latencia media global: {total_ms / total:.1f} ms"]
    for cmd in ("ask", "search", "expand", "for-file"):
        if cmd in by_cmd:
            st = by_cmd[cmd]
            pct_z = 100.0 * st["zeros"] / max(1, st["total"])
            out.append(
                f"  - {cmd:8s}: {st['total']} consultas | con resultados: {100.0 - pct_z:.1f}% "
                f"| sin resultados: {st['zeros']} ({pct_z:.1f}%) | latencia: {st['ms'] / max(1, st['total']):.1f} ms"
            )
    if busquedas and (busquedas_abiertas or rebusquedas_sin_abrir or expands_con_lista):
        pct_ab = 100.0 * busquedas_abiertas / busquedas
        pct_reb = 100.0 * rebusquedas_sin_abrir / busquedas
        linea = (f"  Uso real (<=120 s): abiertas tras buscar {busquedas_abiertas}/{busquedas} ({pct_ab:.1f}%) "
                 f"| re-busquedas sin abrir {rebusquedas_sin_abrir}/{busquedas} ({pct_reb:.1f}%)")
        if expands_con_lista:
            pct_hit = 100.0 * expands_en_lista / expands_con_lista
            linea += f" | expand en lista {expands_en_lista}/{expands_con_lista} ({pct_hit:.1f}%)"
        out.append(linea)
    if capas:
        out.append("  Capa que respondio: " + ", ".join(f"{k}={v}" for k, v in sorted(capas.items())))
    if zero:
        out.append("Consultas sin resultados (huella; el texto solo se guarda con log_consultas_texto=true):")
        for h, (n, txt) in sorted(zero.items(), key=lambda x: -x[1][0])[:10]:
            out.append(f"  - ({n}x) {txt or '#' + h}")
    return "\n".join(out)


