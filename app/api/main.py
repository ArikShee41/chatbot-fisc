"""Backend FastAPI (capa de servicios / gestor de diálogo, Hito 2 sección 3).

Uso: uvicorn app.api.main:app --reload   y abrir http://localhost:8000

Endpoints:
    POST   /chat          pregunta -> respuesta con explicación (P1 del Hito 2)
    GET    /sesion/{id}   memoria de trabajo de la sesión (materias declaradas aprobadas)
    DELETE /sesion/{id}   borra la memoria de trabajo ("nueva conversación")
    GET    /salud         estado del servicio y del grafo
"""
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Path as RutaParam
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.graph.db import run
from app.inference.engine import NOMBRES, responder

app = FastAPI(title="Chatbot FISC")
UI = Path(__file__).parents[1] / "ui" / "index.html"
MAX_SESIONES, TTL_SEGUNDOS = 500, 2 * 3600


class Almacen:
    """Memoria de trabajo por sesión (Hito 2, 4.1). Vive solo en el proceso, caduca a las 2 horas sin uso y
    conserva como máximo 500 sesiones, para que el servidor no crezca sin límite."""

    def __init__(self):
        self._datos = OrderedDict()

    def _purgar(self):
        ahora = time.monotonic()
        for k in [k for k, (ts, _) in self._datos.items() if ahora - ts > TTL_SEGUNDOS]:
            del self._datos[k]
        while len(self._datos) > MAX_SESIONES:
            self._datos.popitem(last=False)

    def obtener(self, sid, crear=True):
        self._purgar()
        if sid not in self._datos:
            if not crear:
                return None
            self._datos[sid] = (0, {})
        memoria = self._datos[sid][1]
        self._datos[sid] = (time.monotonic(), memoria)
        self._datos.move_to_end(sid)
        self._purgar()
        return memoria

    def borrar(self, sid):
        return self._datos.pop(sid, None) is not None


SESIONES = Almacen()


class Mensaje(BaseModel):
    sesion: str = Field(max_length=64)
    texto: str = Field(min_length=1, max_length=500)


class Opcion(BaseModel):
    codigo: str
    nombre: str
    numeral: str | None = None


class Respuesta(BaseModel):
    """Contrato de salida (Hito 2, sección 8): respuesta, intención, entidades y trazas WHY / HOW."""
    respuesta: str
    tipo: Literal["respuesta", "aclaracion", "sin_informacion", "rechazo"]
    intencion: str
    p: float
    entidades: list[str] = []
    objetivo: str | None = None
    filtro: dict[str, str] = {}
    regla: str | None = None
    why: str
    how: dict[str, Any] | None = None
    latencia_ms: dict[str, float]
    aprobadas: list[str] | None = None
    veredicto: Literal["si", "no", "depende"] | None = None
    opciones: list[Opcion] = []


@app.post("/chat", response_model=Respuesta)
def chat(m: Mensaje):
    return responder(m.texto, SESIONES.obtener(m.sesion))


@app.get("/sesion/{sesion}")
def ver_sesion(sesion: str = RutaParam(max_length=64)):
    mem = SESIONES.obtener(sesion, crear=False) or {}
    ultima = mem.get("ultima")
    return {"aprobadas": [{"codigo": c, "nombre": NOMBRES.get(c, c)} for c in mem.get("aprobadas", [])],
            "ultima": ultima and {"codigo": ultima["codigo"], "nombre": ultima["nombre"]},
            "aclaracion_pendiente": bool(mem.get("pendiente"))}


@app.delete("/sesion/{sesion}")
def borrar_sesion(sesion: str = RutaParam(max_length=64)):
    return {"borrada": SESIONES.borrar(sesion)}


@app.get("/salud")
def salud():
    try:
        return {"estado": "ok", "asignaturas": run("MATCH (a:Asignatura) RETURN count(a) AS n")[0]["n"]}
    except Exception as e:  # noqa: BLE001 - se informa cualquier fallo de conexión
        return {"estado": "sin_grafo", "detalle": str(e)[:200]}


@app.get("/", response_class=HTMLResponse)
def index():
    return UI.read_text(encoding="utf-8")
