"""Cuotas por espacio con el coste real: pares (consulta, trozo) que puntua el reranker.

Cada `ask` reserva su peor caso antes de ejecutarse: RERANK_BUDGET pares por cada formulacion (la original y sus
reformulaciones `alt`). `ASK_MAX_ALTS` del motor es 5 por consulta; aqui cada espacio tiene su propio tope de
reformulaciones (`max_alts`), asi un cliente no multiplica por 6 el coste de cada pregunta.
Contadores en memoria del proceso principal: valen para un contenedor (fase 1). Con varios nodos irian a Valkey.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque

from .motor_ref import motor

ESCRITURAS_MINUTO = 120
FALLOS_MINUTO = 20
VENTANA_S = 60.0
MAX_CUBOS = 100_000


class CuotaExcedida(Exception):
    def __init__(self, code: str, reintentar_s: int = 0):
        super().__init__(code)
        self.code = code
        self.reintentar_s = reintentar_s


def coste_ask(n_alts: int) -> int:
    return int(motor.RERANK_BUDGET) * (1 + n_alts)


class Cuotas:
    def __init__(self, reloj=time.time):
        self.reloj = reloj
        self._lock = threading.Lock()
        self._dia: dict[str, tuple[int, int]] = {}  # espacio -> (dia, pares)
        self._minuto: dict[str, tuple[int, int]] = {}  # espacio -> (minuto, pares)
        self._escrituras: dict[str, tuple[int, int]] = {}  # espacio -> (minuto, escrituras)
        self._fallos: dict[tuple[str, str], deque] = {}  # (ip, cubo) -> horas de los intentos sin verificar

    def comprobar_alts(self, alts: list, limites: dict) -> None:
        tope = min(int(limites.get("max_alts", 2)), int(motor.ASK_MAX_ALTS))
        if len(alts) > tope:
            raise CuotaExcedida("ALTS_LIMIT")

    def reservar(self, espacio: str, pares: int, limites: dict) -> None:
        ahora = self.reloj()
        dia, minuto = int(ahora // 86400), int(ahora // 60)
        with self._lock:
            d = self._dia.get(espacio)
            usados_d = d[1] if d and d[0] == dia else 0
            m = self._minuto.get(espacio)
            usados_m = m[1] if m and m[0] == minuto else 0
            if usados_d + pares > int(limites["pares_dia"]):
                raise CuotaExcedida("QUOTA_DAY", int(86400 - ahora % 86400))
            if usados_m + pares > int(limites["pares_minuto"]):
                raise CuotaExcedida("QUOTA_MINUTE", int(60 - ahora % 60) or 1)
            self._dia[espacio] = (dia, usados_d + pares)
            self._minuto[espacio] = (minuto, usados_m + pares)

    def _ventana(self, tabla: dict, clave: str, tope: int, code: str, sumar: bool) -> None:
        ahora = self.reloj()
        minuto = int(ahora // 60)
        with self._lock:
            prev = tabla.get(clave)
            n = prev[1] if prev and prev[0] == minuto else 0
            if sumar:
                if n >= tope:
                    raise CuotaExcedida(code, int(60 - ahora % 60) or 1)
                tabla[clave] = (minuto, n + 1)
            elif n >= tope:
                raise CuotaExcedida(code, int(60 - ahora % 60) or 1)
            if len(tabla) > 100000:  # contadores de minutos pasados: se vacian de golpe
                tabla.clear()

    def reservar_escritura(self, espacio: str) -> None:
        """Escrituras por minuto y espacio (decide reescribe decisiones.jsonl entero; importar pesa mucho)."""
        self._ventana(self._escrituras, espacio, ESCRITURAS_MINUTO, "WRITE_QUOTA", True)

    def reservar_intento(self, ip: str, cubo: str) -> None:
        """Antes de calcular scrypt, de forma atomica: cada (IP real, cubo de la credencial) tiene FALLOS_MINUTO
        intentos sin verificar en los ultimos 60 s. La ventana es deslizante: con minutos de reloj, un cambio de
        minuto daba el doble de intentos seguidos. Una rafaga en paralelo no pasa del tope porque se reserva antes
        de calcular. El cubo sale de `Control.cubo`: las claves inventadas no gastan el cupo de una clave real."""
        ahora = self.reloj()
        with self._lock:
            if len(self._fallos) >= MAX_CUBOS and (ip, cubo) not in self._fallos:
                self._fallos = {k: v for k, v in self._fallos.items() if self._recientes(v, ahora)}
                if len(self._fallos) >= MAX_CUBOS:
                    self._fallos.clear()
            intentos = self._recientes(self._fallos.setdefault((ip, cubo), deque()), ahora)
            if len(intentos) >= FALLOS_MINUTO:
                raise CuotaExcedida("TOO_MANY_FAILURES", max(1, math.ceil(intentos[0] + VENTANA_S - ahora)))
            intentos.append(ahora)

    @staticmethod
    def _recientes(intentos: deque, ahora: float) -> deque:
        """Quita los intentos de hace mas de 60 s (y los futuros, si el reloj del equipo ha retrocedido)."""
        while intentos and not 0 <= ahora - intentos[0] < VENTANA_S:
            intentos.popleft()
        return intentos

    def devolver_intento(self, ip: str, cubo: str) -> None:
        """La credencial resulto valida (o el fallo no era de credencial): no cuenta como fallo."""
        with self._lock:
            intentos = self._fallos.get((ip, cubo))
            if intentos:
                intentos.pop()
            if not intentos:
                self._fallos.pop((ip, cubo), None)

    def uso(self, espacio: str) -> dict:
        ahora = self.reloj()
        d = self._dia.get(espacio)
        m = self._minuto.get(espacio)
        return {"pares_dia": d[1] if d and d[0] == int(ahora // 86400) else 0,
                "pares_minuto": m[1] if m and m[0] == int(ahora // 60) else 0}
