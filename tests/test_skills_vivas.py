"""Pruebas de Pieza 3 (recetas/skills vivas): creacion, parcheo seguro, deshacer, promocion, salud y precision."""
from __future__ import annotations

from pathlib import Path

import certeza
import skills_vivas as sv


def _crear_proyecto(tmp_path: Path) -> Path:
    root = tmp_path / "proy"
    (root / "memoria" / "notas").mkdir(parents=True, exist_ok=True)
    return root


def test_ciclo_vida_receta_parcheo_seguro_deshacer_y_promocion(tmp_path: Path):
    root = _crear_proyecto(tmp_path)
    cat_global = tmp_path / "catalogo_global"
    cat_global.mkdir()

    # 1. Crear receta automatica en proyecto
    r1 = sv.crear_o_parchear_skill(
        root,
        nombre="Publicar en Windows",
        descripcion="Pasos probados para compilar y publicar una version en Windows sin errores de permisos.",
        frases_ejemplo=["publica la nueva version", "sube la release en windows"],
        pasos=["Ejecutar pytest", "Ejecutar ensamblar_mem.py --check"],
        errores_evitar=["No usar && en PowerShell 5.1"],
    )
    assert r1["ok"] is True and r1["accion"] == "creada"
    md = Path(r1["ruta"])
    assert md.is_file()
    assert "estado: automatica" in md.read_text(encoding="utf-8")

    # 2. Parchear receta existente -> guarda copia de seguridad y anade solo el paso nuevo
    r2 = sv.crear_o_parchear_skill(
        root,
        nombre="Publicar en Windows",
        descripcion="",
        pasos=["Ejecutar certeza.py propagar"],
        errores_evitar=["No tocar package.json sin revisar"],
    )
    assert r2["ok"] is True and r2["accion"] == "parcheada"
    assert Path(r2["copia_seguridad"]).is_file()
    txt = md.read_text(encoding="utf-8")
    assert "Ejecutar pytest" in txt
    assert "Ejecutar certeza.py propagar" in txt

    # 3. Deshacer en 1 clic -> restaura version previa al parche
    u1 = sv.deshacer_skill(root, "publicar-en-windows")
    assert u1["ok"] is True and u1["accion"] == "restaurada"
    assert "Ejecutar certeza.py propagar" not in md.read_text(encoding="utf-8")

    # 4. Receta confirmada NO se pisa si intentan reemplazar pasos sin confirmacion
    sv.crear_o_parchear_skill(
        root,
        nombre="Publicar en Windows",
        descripcion="Pasos confirmados",
        pasos=["Paso oficial 1"],
        confirmada=True,
        reemplazar_pasos=True,
    )
    r_block = sv.crear_o_parchear_skill(
        root,
        nombre="Publicar en Windows",
        descripcion="Intento automatico",
        pasos=["Paso distinto"],
        confirmada=False,
        reemplazar_pasos=True,
    )
    assert r_block["ok"] is False and r_block["motivo"] == "contradice_receta_confirmada"

    # 5. Contador de usos -> 3 exitos en receta automatica sugiere promover; 2 fallos marca revisar
    sv.crear_o_parchear_skill(
        root,
        nombre="Auditar facturas",
        descripcion="Revisar facturas PDF y detectar duplicados",
        pasos=["Leer CSV", "Cruzar importes"],
    )
    for _ in range(2):
        res_u = sv.registrar_uso_skill("auditar-facturas", root, exito=True)
        assert res_u["sugerir_promover"] is False
    res_u3 = sv.registrar_uso_skill("auditar-facturas", root, exito=True)
    assert res_u3["sugerir_promover"] is True

    salud = sv.revisar_salud_skills(root)
    assert any(x["nombre"] == "auditar-facturas" for x in salud["promover_a_global"])

    # Promover al catalogo global
    pr = sv.promover_skill(root, "auditar-facturas", catalogo=cat_global)
    assert pr["ok"] is True and Path(pr["destino"]).is_file()


def test_precision_sugerencia_40_frases(tmp_path: Path):
    """Mide precision real de sugerir_skill sobre 40 frases (20 positivas + 20 negativas)."""
    root = _crear_proyecto(tmp_path)
    cat_vacio = tmp_path / "cat_vacio"
    cat_vacio.mkdir()

    recetas = [
        (
            "publicar-en-windows",
            "Pasos probados para compilar, pasar tests y publicar una nueva version en Windows.",
            ["publica la nueva version", "sube la release en windows", "haz release y propaga"],
        ),
        (
            "revisar-facturas-pdf",
            "Extrae importes de facturas PDF, comprueba IVA y detecta cobros duplicados.",
            ["revisa estas facturas pdf", "comprueba si hay facturas duplicadas", "cuadra el iva de las facturas"],
        ),
        (
            "auditoria-seguridad-api",
            "Audita endpoints HTTP, permisos de autenticacion, rate limit y fugas de secretos.",
            ["audita la seguridad de la api", "busca vulnerabilidades en los endpoints", "revisa permisos y secretos"],
        ),
        (
            "migrar-base-sqlite",
            "Aplica migraciones de esquema SQLite con copia de seguridad y prueba de rollback.",
            ["migra la base de datos sqlite", "añade una tabla nueva en sqlite", "haz backup antes de migrar la bd"],
        ),
    ]
    for nom, desc, frs in recetas:
        sv.crear_o_parchear_skill(root, nom, desc, frases_ejemplo=frs, pasos=["Paso 1"])

    positivas = [
        ("publica la nueva version ahora", "publicar-en-windows"),
        ("necesito subir la release en windows", "publicar-en-windows"),
        ("haz release y propaga a los proyectos", "publicar-en-windows"),
        ("como publicamos una version en windows sin errores", "publicar-en-windows"),
        ("vamos a publicar esta version hoy", "publicar-en-windows"),
        ("revisa estas facturas pdf del mes", "revisar-facturas-pdf"),
        ("comprueba si hay facturas duplicadas en la carpeta", "revisar-facturas-pdf"),
        ("cuadra el iva de las facturas de marzo", "revisar-facturas-pdf"),
        ("detecta cobros duplicados en los pdf de facturas", "revisar-facturas-pdf"),
        ("extrae los importes de estas facturas pdf", "revisar-facturas-pdf"),
        ("audita la seguridad de la api antes de lanzar", "auditoria-seguridad-api"),
        ("busca vulnerabilidades en los endpoints del servidor", "auditoria-seguridad-api"),
        ("revisa permisos y fugas de secretos en la api", "auditoria-seguridad-api"),
        ("haz una auditoria de autenticacion y rate limit", "auditoria-seguridad-api"),
        ("comprueba la seguridad de los endpoints http", "auditoria-seguridad-api"),
        ("migra la base de datos sqlite con seguridad", "migrar-base-sqlite"),
        ("quiero añadir una tabla nueva en sqlite sin perder datos", "migrar-base-sqlite"),
        ("haz backup antes de migrar la bd sqlite", "migrar-base-sqlite"),
        ("necesito probar rollback de migraciones de esquema sqlite", "migrar-base-sqlite"),
        ("prepara la migracion de tablas sqlite", "migrar-base-sqlite"),
    ]
    negativas = [
        "hola buenas tardes",
        "corrige esta falta de ortografia en el correo",
        "traduce este parrafo al ingles",
        "que hora es en madrid",
        "hazme un resumen de tres lineas de este texto",
        "cambia el color del boton a azul oscuro",
        "explicame que significa esta frase en frances",
        "calcula el 15 por ciento de 420 euros",
        "escribe un mensaje amable para cancelar la reunion",
        "ordena esta lista de nombres alfabeticamente",
        "pon un margen mas ancho en la cabecera",
        "dame tres ideas de titulo para la presentacion",
        "resume la llamada con el proveedor de ayer",
        "que diferencia hay entre alquiler y leasing",
        "redacta un whatsapp corto confirmando la cita",
        "cambia la fuente del grafico a negrita",
        "explicame sin tecnicismos como funciona un router",
        "crea una tabla comparativa con dos columnas",
        "busca sinonimos de eficiente en espanol",
        "anota que el viernes no hay oficina",
    ]

    aciertos_pos = 0
    falsos_pos = 0
    for q, esperada in positivas:
        res = sv.sugerir_skill(q, root=root, catalogo=cat_vacio, con_semantico=False)
        if res["mejor"] and res["mejor"]["nombre"] == esperada:
            aciertos_pos += 1
    for q in negativas:
        res = sv.sugerir_skill(q, root=root, catalogo=cat_vacio, con_semantico=False)
        if res["sugerencia"]:
            falsos_pos += 1

    # Exigir >= 90% acierto en positivas y <= 5% falsos positivos en negativas
    assert aciertos_pos >= 18, f"Aciertos positivos bajos: {aciertos_pos}/20"
    assert falsos_pos <= 1, f"Demasiados falsos positivos: {falsos_pos}/20"
