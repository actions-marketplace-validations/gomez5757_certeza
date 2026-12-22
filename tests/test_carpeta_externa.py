"""Pruebas exhaustivas de #2: consultar carpetas existentes sin modificar ni un byte dentro."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from comandos.carpeta import ErrorCarpeta, consultar_carpeta, dir_cache_carpeta, limpiar_cache_carpeta


def _snapshot_arbol(carpeta: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for p in sorted(carpeta.rglob("*")):
        st = os.lstat(p)
        snap[str(p.relative_to(carpeta))] = (st.st_size, st.st_mtime_ns)
    return snap


def _crear_docx(ruta: Path, texto: str) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '</Relationships>'
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body><w:p><w:r><w:t>{texto}</w:t></w:r></w:p></w:body></w:document>'
    )
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", xml)


def test_cero_escritura_y_multiples_formatos_unicode(tmp_path: Path, monkeypatch) -> None:
    cache = tmp_path / "cache"
    monkeypatch.setenv("CERTEZA_CACHE_DIR", str(cache))
    carpeta = tmp_path / "boveda_real"
    carpeta.mkdir()
    (carpeta / "clínica tarifas 2026.md").write_text(
        "# Tarifas 2026\n\nLa consulta de fisioterapia cuesta 65 euros desde enero de 2026.\n",
        encoding="utf-8",
    )
    (carpeta / "horarios.txt").write_text(
        "El horario de verano de la clinica es de 08:30 a 14:30 de lunes a viernes.\n",
        encoding="utf-8",
    )
    (carpeta / "inventario.csv").write_text(
        "codigo;producto;precio\nRX-901;Camilla electrica;1450 EUR\n",
        encoding="utf-8",
    )
    (carpeta / "config.json").write_text(
        json.dumps({"proveedor_electrico": "Iberdrola Empresas", "codigo_contrato": "CTR-88412"}),
        encoding="utf-8",
    )
    _crear_docx(carpeta / "protocolo.docx", "El protocolo de esterilizacion exige 134 grados durante 18 minutos.")
    # Archivo llamado estado.md dentro de una carpeta normal: no debe confundirse con memoria/estado.md
    (carpeta / "estado.md").write_text("Nota cualquiera de prueba sobre caldera Vaillant.\n", encoding="utf-8")
    # Ocultos y node_modules ignorados
    (carpeta / ".oculto.md").write_text("Dato oculto ZZZ-999 que no debe indexarse.\n", encoding="utf-8")
    nm = carpeta / "node_modules"
    nm.mkdir()
    (nm / "pkg.md").write_text("Dato de node_modules YYY-888.\n", encoding="utf-8")

    antes = _snapshot_arbol(carpeta)

    r1 = consultar_carpeta(carpeta, "¿cuanto cuesta la consulta de fisioterapia?")
    assert r1["efimero"] is False
    assert r1["archivos_indexados"] == 6
    assert "65" in r1["resultado"]["texto"]
    assert "doc/" not in r1["resultado"]["texto"]

    # DOCX
    r_docx = consultar_carpeta(carpeta, "¿cuantos grados exige el protocolo de esterilizacion?")
    assert "134" in r_docx["resultado"]["texto"]

    # CSV
    r_csv = consultar_carpeta(carpeta, "precio de RX-901")
    assert "1450" in r_csv["resultado"]["texto"]

    # JSON
    r_json = consultar_carpeta(carpeta, "CTR-88412")
    assert "Iberdrola" in r_json["resultado"]["texto"]

    # Ocultos y node_modules no indexados -> abstencion
    r_oc = consultar_carpeta(carpeta, "ZZZ-999")
    assert r_oc["resultado"]["estado"] != "respuesta"
    r_nm = consultar_carpeta(carpeta, "YYY-888")
    assert r_nm["resultado"]["estado"] != "respuesta"

    # Abstencion ante pregunta inexistente
    r_abs = consultar_carpeta(carpeta, "¿cual es el telefono del fontanero de Marte?")
    assert r_abs["resultado"]["estado"] != "respuesta"

    # Garantia absoluta: 0 bytes escritos ni modificados dentro de la carpeta objetivo
    despues = _snapshot_arbol(carpeta)
    assert antes == despues
    assert not (carpeta / "memoria").exists()


def test_eficiencia_incremental_y_borrado(tmp_path: Path, monkeypatch) -> None:
    cache = tmp_path / "cache"
    monkeypatch.setenv("CERTEZA_CACHE_DIR", str(cache))
    carpeta = tmp_path / "docs_grande"
    carpeta.mkdir()
    for i in range(150):
        (carpeta / f"nota_{i:03d}.md").write_text(
            f"# Documento {i}\n\nEl identificador asignado al expediente {i} es EXP-{i:04d}.\n",
            encoding="utf-8",
        )

    # Frio: lee los 150
    r_frio = consultar_carpeta(carpeta, "EXP-0123")
    assert r_frio["archivos_indexados"] == 150
    assert r_frio["archivos_leidos"] == 150
    assert "EXP-0123" in r_frio["resultado"]["texto"]

    # Caliente sin cambios: 0 lecturas de disco
    r_caliente = consultar_carpeta(carpeta, "EXP-0042")
    assert r_caliente["archivos_leidos"] == 0
    assert r_caliente["archivos_actualizados"] == 0
    assert "EXP-0042" in r_caliente["resultado"]["texto"]

    # Modificar 1 archivo: solo lee 1
    p_mod = carpeta / "nota_010.md"
    p_mod.write_text("# Documento 10\n\nEl expediente 10 cambio al codigo NUEVO-7777.\n", encoding="utf-8")
    r_mod = consultar_carpeta(carpeta, "NUEVO-7777")
    assert r_mod["archivos_leidos"] == 1
    assert r_mod["archivos_actualizados"] == 1
    assert "NUEVO-7777" in r_mod["resultado"]["texto"]

    # Borrar archivo: desaparece del indice y se abstiene
    p_mod.unlink()
    r_del = consultar_carpeta(carpeta, "NUEVO-7777")
    assert r_del["archivos_eliminados"] == 1
    assert r_del["resultado"]["estado"] != "respuesta"


def test_secretos_indice_parcial_y_cache_dentro_de_carpeta(tmp_path: Path, monkeypatch) -> None:
    # Caso 1: archivo con secreto -> omitido y marca indice_parcial
    cache = tmp_path / "cache"
    monkeypatch.setenv("CERTEZA_CACHE_DIR", str(cache))
    carpeta = tmp_path / "sec"
    carpeta.mkdir()
    (carpeta / "buena.md").write_text("El puerto local del taller es 8443.\n", encoding="utf-8")
    (carpeta / "claves.txt").write_text("GITHUB_TOKEN=ghp_1234567890abcdefghijklmnopqrstuvwxyz1234\n", encoding="utf-8")

    r = consultar_carpeta(carpeta, "puerto local del taller")
    assert "8443" in r["resultado"]["texto"]
    assert r["indice_parcial"] is True
    assert r["omitidos"].get("secretos", 0) == 1

    # Caso 2: si la cache cae dentro de la carpeta consultada, pasa automaticamente a efimero
    monkeypatch.setenv("CERTEZA_CACHE_DIR", str(carpeta / "subcache"))
    antes = _snapshot_arbol(carpeta)
    r_ef = consultar_carpeta(carpeta, "puerto local del taller")
    assert r_ef["efimero"] is True
    assert r_ef["cache"] == ":memory:"
    assert antes == _snapshot_arbol(carpeta)


def test_cli_folder_y_limpiar_cache(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["CERTEZA_CACHE_DIR"] = str(tmp_path / "cache_cli")
    carpeta = tmp_path / "notas_cli"
    carpeta.mkdir()
    (carpeta / "acuerdo.md").write_text("El plazo de entrega pactado es de 14 dias naturales.\n", encoding="utf-8")

    r = subprocess.run(
        [sys.executable, str(ROOT / "certeza.py"), "folder", str(carpeta), "plazo de entrega", "--json"],
        capture_output=True, text=True, env=env, timeout=20,
    )
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert "14" in data["resultado"]["texto"]

    r_clean = subprocess.run(
        [sys.executable, str(ROOT / "certeza.py"), "folder", str(carpeta), "--clear-cache", "--json"],
        capture_output=True, text=True, env=env, timeout=20,
    )
    assert r_clean.returncode == 0, r_clean.stderr
    assert json.loads(r_clean.stdout)["cache_borrada"] is True

    with pytest.raises(ErrorCarpeta):
        consultar_carpeta(tmp_path / "no_existe", "hola")
