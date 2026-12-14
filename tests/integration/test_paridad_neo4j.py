"""Compara el grafo simulado con Neo4j real: mismas consultas, mismos resultados.
Se omite si Neo4j no está levantado con el grafo cargado (`docker compose up -d` y `python -m scripts.load_graph`).
Es también la única prueba que valida la sintaxis de las plantillas Cypher nuevas (cadena y trámites)."""
import pytest

from fake_graph import GrafoSimulado

pytestmark = pytest.mark.usefixtures("requiere_neo4j")


def _norm(filas):
    """Neo4j no garantiza el orden dentro de las listas; se compara como conjuntos."""
    def n(v):
        if isinstance(v, list):
            return sorted((n(x) for x in v), key=repr)
        if isinstance(v, dict):
            return {k: n(x) for k, x in v.items()}
        return v
    return n(filas)


def test_todas_las_plantillas_coinciden():
    from app.graph.db import run
    from app.inference.engine import PLANTILLAS
    sim = GrafoSimulado(".")
    for codigo in sim.por:
        for nombre in ("semestre_materia", "prerrequisitos", "dependientes", "creditos_asignatura",
                       "prerrequisitos_cadena", "dependientes_cadena"):
            assert _norm(run(PLANTILLAS[nombre], codigo=codigo)) == _norm(sim.run(PLANTILLAS[nombre], codigo=codigo)), \
                (nombre, codigo)
    for t in sim.tramites:
        assert _norm(run(PLANTILLAS["tramite"], codigo=t)) == _norm(sim.run(PLANTILLAS["tramite"], codigo=t)), t
    for anio, sem in [(None, None), ("II", None), ("IV", "II"), (None, "Verano")]:
        assert run(PLANTILLAS["plan_materias"], anio=anio, sem=sem) == sim.run(PLANTILLAS["plan_materias"], anio=anio, sem=sem)
    assert run(PLANTILLAS["creditos_plan"]) == sim.run(PLANTILLAS["creditos_plan"])
    assert _norm(run(PLANTILLAS["tramites_catalogo"])) == _norm(sim.run(PLANTILLAS["tramites_catalogo"]))
