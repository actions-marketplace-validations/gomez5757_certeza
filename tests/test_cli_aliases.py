"""Pruebas de los alias en inglés de la CLI (`certeza.py` y `mem.py`), sin romper el español."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MEM_PY = ROOT / "plantilla" / "mem.py"
CERTEZA_PY = ROOT / "certeza.py"

ALIAS_CERTEZA = [
    ("montar", "init"),
    ("montar", "setup"),
    ("registrar", "register"),
    ("listar", "list"),
    ("propagar", "propagate"),
    ("propagar-skills", "propagate-skills"),
    ("propagar-reglas", "propagate-rules"),
    ("estado", "status"),
    ("evaluar", "eval"),
    ("evaluar", "evaluate"),
    ("pulso", "pulse"),
    ("ask-todos", "ask-all"),
    ("instalar-semantico", "install-semantic"),
    ("nube", "cloud"),
    ("ingerir", "ingest"),
    ("consolidar", "consolidate"),
    ("candado", "lock"),
    ("clave", "key"),
    ("cliente", "client"),
    ("conectar", "connect"),
    ("examen", "exam"),
    ("expediente", "case"),
    ("exportar", "export"),
    ("firma", "sign"),
    ("importar", "import"),
    ("informe", "report"),
    ("politica", "policy"),
    ("relevo", "handover"),
    ("salud", "health"),
    ("ver", "view"),
]


def _env_aislado(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["CERTEZA_HOME"] = str(ROOT)
    env["CERTEZA_CONFIG_DIR"] = str(home / ".certeza")
    return env


@pytest.mark.parametrize("es_cmd,en_cmd", ALIAS_CERTEZA)
def test_certeza_alias_help_aceptado(es_cmd: str, en_cmd: str, tmp_path: Path) -> None:
    env = _env_aislado(tmp_path)
    r_es = subprocess.run([sys.executable, str(CERTEZA_PY), es_cmd, "--help"],
                          capture_output=True, text=True, env=env, timeout=15)
    r_en = subprocess.run([sys.executable, str(CERTEZA_PY), en_cmd, "--help"],
                          capture_output=True, text=True, env=env, timeout=15)
    assert r_es.returncode == 0, r_es.stderr
    assert r_en.returncode == 0, r_en.stderr


def test_certeza_setup_y_comandos_en_proyecto_real(tmp_path: Path) -> None:
    env = _env_aislado(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    r = subprocess.run([sys.executable, str(CERTEZA_PY), "setup", str(proj)],
                       capture_output=True, text=True, env=env, timeout=20)
    assert r.returncode == 0, r.stderr
    assert (proj / "memoria" / "estado.md").exists()

    for cmd in (["list"], ["status", str(proj), "--json"], ["health", "--carpeta", str(proj), "--json"],
                ["handover", "--carpeta", str(proj), "--json"], ["cloud", "estado", "--carpeta", str(proj)]):
        res = subprocess.run([sys.executable, str(CERTEZA_PY), *cmd],
                             capture_output=True, text=True, env=env, timeout=20)
        assert res.returncode == 0, f"{cmd} fallo: {res.stderr}"

    for subcmd in ("split", "restore"):
        res = subprocess.run([sys.executable, str(CERTEZA_PY), "key", subcmd, "--help"],
                             capture_output=True, text=True, env=env, timeout=15)
        assert res.returncode == 0, res.stderr


def test_certeza_cloud_respeta_air_gapped(tmp_path: Path) -> None:
    env = _env_aislado(tmp_path)
    proj = tmp_path / "air"
    proj.mkdir()
    r = subprocess.run([sys.executable, str(CERTEZA_PY), "setup", str(proj), "--privacidad", "air-gapped"],
                       capture_output=True, text=True, env=env, timeout=20)
    assert r.returncode == 0, r.stderr
    res = subprocess.run([sys.executable, str(CERTEZA_PY), "cloud", "subir", "--carpeta", str(proj)],
                         capture_output=True, text=True, env=env, timeout=20)
    assert res.returncode == 3
    assert "BLOQUEADO" in res.stderr


def test_mem_py_alias_en_ingles(tmp_path: Path) -> None:
    env = _env_aislado(tmp_path)
    proj = tmp_path / "mproj"
    proj.mkdir()
    r = subprocess.run([sys.executable, str(CERTEZA_PY), "setup", str(proj)],
                       capture_output=True, text=True, env=env, timeout=20)
    assert r.returncode == 0, r.stderr

    def run_mem(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(MEM_PY), "--root", str(proj), *args],
                              capture_output=True, text=True, env=env, timeout=20)

    # start y startup equivalen a arranque
    r_arr = run_mem("arranque", "--json")
    r_start = run_mem("start", "--json")
    r_startup = run_mem("startup", "--json")
    assert r_arr.returncode == 0 and r_start.returncode == 0 and r_startup.returncode == 0
    assert json.loads(r_arr.stdout) == json.loads(r_start.stdout) == json.loads(r_startup.stdout)

    # boot sigue siendo su comando propio
    r_boot = run_mem("boot")
    assert r_boot.returncode == 0
    assert isinstance(json.loads(r_boot.stdout), dict)

    # status equivale a estado
    r_es = run_mem("estado", "--json")
    r_st = run_mem("status", "--json")
    assert r_es.returncode == 0 and r_st.returncode == 0
    assert json.loads(r_es.stdout) == json.loads(r_st.stdout)

    # repeated-lessons equivale a lecciones-repetidas
    r_lr = run_mem("lecciones-repetidas")
    r_rl = run_mem("repeated-lessons")
    assert r_lr.returncode == 0 and r_rl.returncode == 0
    assert r_lr.stdout == r_rl.stdout

    # related equivale a relacionados
    r_dec = run_mem("decide", "--title", "DB", "--decision", "SQLite", "--why", "local")
    assert r_dec.returncode == 0, r_dec.stderr
    dec_id = r_dec.stdout.split()[1].rstrip(":")
    r_rel_es = run_mem("relacionados", dec_id, "--json")
    r_rel_en = run_mem("related", dec_id, "--json")
    assert r_rel_es.returncode == 0 and r_rel_en.returncode == 0
    assert json.loads(r_rel_es.stdout) == json.loads(r_rel_en.stdout)
