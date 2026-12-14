"""Configuración de pytest.

Si Neo4j no responde (o si defines GRAFO_SIMULADO=1), las pruebas usan `tests/fake_graph.py`, un grafo en memoria
construido con los mismos CSV. Así `pytest` corre sin Docker. Con Neo4j levantado y el grafo cargado se usa el real,
y `tests/integration/test_paridad_neo4j.py` comprueba que ambos devuelven lo mismo.
"""
import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")


def _neo4j_disponible():
    if os.getenv("GRAFO_SIMULADO") == "1":
        return False
    if not os.getenv("NEO4J_PASSWORD"):
        return False
    try:
        from neo4j import GraphDatabase
        with GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                                  auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD"))) as d:
            d.verify_connectivity()
            return d.execute_query("MATCH (a:Asignatura) RETURN count(a) AS n")[0][0]["n"] > 0
    except Exception:
        return False


NEO4J_REAL = _neo4j_disponible()

if not NEO4J_REAL:
    # el motor hace `from app.graph.db import run` al importarse: hay que sustituir `run` antes de importarlo
    os.chdir(RAIZ)
    import app.graph.db as db
    from fake_graph import GrafoSimulado
    db.run = GrafoSimulado(RAIZ).run


def pytest_report_header(config):
    return "grafo: Neo4j real" if NEO4J_REAL else "grafo: SIMULADO en memoria (Neo4j no disponible o GRAFO_SIMULADO=1)"


@pytest.fixture
def requiere_neo4j():
    if not NEO4J_REAL:
        pytest.skip("necesita Neo4j levantado con el grafo cargado")
