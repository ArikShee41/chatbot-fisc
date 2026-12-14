"""Pruebas de las funciones NLP agregadas después del Beta (no necesitan Neo4j)."""
import pytest

from app.nlp import nlp
from fake_graph import GrafoSimulado


@pytest.fixture(scope="module")
def catalogo():
    return GrafoSimulado(".").run("MATCH (a:Asignatura) RETURN a.codigo AS codigo, a.nombre AS nombre, a.alias AS alias")


@pytest.fixture(scope="module")
def tramites():
    return GrafoSimulado(".").run("MATCH (t:Tramite) RETURN t.codigo AS codigo, t.nombre AS nombre")


@pytest.mark.parametrize("texto", ["sí", "no", "esa", "la II", "ok", "hola"])
def test_texto_corto_no_es_una_materia(texto, catalogo):
    # antes "sí" coincidía al 100 % con "Análisis de Datos..." y "no" con "Tecnología de Información..."
    assert [e for e in nlp.extraer_asignaturas(texto, catalogo) if e["score"] >= nlp.FUERTE] == []


def test_familias_agrupa_series(catalogo):
    fam = nlp.familias(catalogo)
    assert set(fam["calculo"]) == {"i", "ii", "iii"}
    assert set(fam["fisica"]) == {"i", "ii"}
    assert "inteligencia artificial" not in fam  # una sola materia: no hay ambigüedad


@pytest.mark.parametrize("texto,numeral,existe", [
    ("¿qué prerrequisitos tiene Cálculo?", None, True),         # ambigua
    ("¿qué necesito para ver Cálculo IV?", "iv", False),         # inexistente
    ("requisitos de calculo 5", "v", False),
])
def test_extraer_familias(texto, numeral, existe, catalogo):
    fams = nlp.extraer_familias(texto, catalogo, [])
    assert len(fams) == 1 and fams[0]["numeral"] == numeral and fams[0]["existe"] is existe
    assert fams[0]["nombre"] == "Cálculo"


def test_familia_no_se_confunde_con_otra_materia(catalogo):
    assert nlp.extraer_familias("¿qué prerrequisitos tiene Física Cuántica?", catalogo, []) == []


def test_familia_resuelta_no_se_marca_ambigua(catalogo):
    fuertes = [e for e in nlp.extraer_asignaturas("requisitos de calculo ii", catalogo) if e["score"] >= 90]
    assert nlp.extraer_familias("requisitos de calculo ii", catalogo, fuertes) == []


@pytest.mark.parametrize("texto,esperado", [
    ("¿Qué prerrequisitos tiene Física Cuántica?", "Física Cuántica"),
    ("¿Cuándo se ve Programación Avanzada?", "Programación Avanzada"),
    ("¿Cuáles son los requisitos de esa materia?", None),
    ("¿qué necesito para ver física cuántica?", None),  # sin mayúsculas no se detecta (limitación documentada)
])
def test_mencion_desconocida(texto, esperado):
    assert nlp.mencion_desconocida(texto) == esperado


def test_parecida_corrige_faltas(catalogo):
    assert nlp.parecida("Inteligencia Artificiall", catalogo)["codigo"] == "1197"
    assert nlp.parecida("Física Cuántica", catalogo) is None


@pytest.mark.parametrize("texto,esperado", [
    ("dame la cadena completa de prerrequisitos de Tesis", True),
    ("¿qué necesito desde cero para llegar a Aprendizaje Automático?", True),
    ("¿qué prerrequisitos tiene Aprendizaje Automático?", False),
])
def test_pide_cadena(texto, esperado):
    assert nlp.pide_cadena(texto) is esperado


def test_declaraciones_aprobadas_y_negadas(catalogo):
    texto = "aprobé Cálculo I pero no Física I, ¿puedo ver Cálculo II?"
    fuertes = [e for e in nlp.extraer_asignaturas(texto, catalogo) if e["score"] >= 90]
    objetivo = next(e for e in fuertes if e["codigo"] == "7988")
    aprob, neg = nlp.declaraciones(texto, fuertes, objetivo)
    assert [e["codigo"] for e in aprob] == ["7987"] and [e["codigo"] for e in neg] == ["8319"]


def test_es_declaracion(catalogo):
    def f(t): return [e for e in nlp.extraer_asignaturas(t, catalogo) if e["score"] >= 90]
    assert nlp.es_declaracion("ya aprobé Cálculo I", f("ya aprobé Cálculo I"))
    assert nlp.es_declaracion("me equivoqué, no aprobé Física I", f("me equivoqué, no aprobé Física I"))
    assert not nlp.es_declaracion("¿aprobé Cálculo I?", f("¿aprobé Cálculo I?"))
    assert not nlp.es_declaracion("¿Qué prerrequisitos tiene Cálculo I?", f("¿Qué prerrequisitos tiene Cálculo I?"))


@pytest.mark.parametrize("texto,dep,pre", [
    ("¿De qué es requisito Geografía de Panamá?", True, False),
    ("¿para qué materias es prerrequisito Cálculo I?", True, False),
    ("¿Qué requisito tiene la materia 8462?", False, True),
    ("¿Qué necesito para ver Redes?", False, True),
])
def test_direccion_de_requisito(texto, dep, pre):
    assert nlp.pide_dependientes(texto) is dep and nlp.pide_prerrequisitos(texto) is pre


@pytest.mark.parametrize("texto,codigo", [
    ("¿Cómo pago la matrícula?", "MAT-COMPLETA"),
    ("¿Cómo pago la matrícula de maestría?", "MAT-POSGRADO"),        # empate con 'matricula': gana lo específico
    ("¿Cómo pago el saldo pendiente de matrícula?", "MAT-PARCIAL"),
    ("¿Cómo solicito mi historial académico?", "HISTORIAL"),
    ("¿Cómo pido un diploma?", "SEC-GENERAL"),
    ("¿Cómo pago la inclusión?", "OTROS-SERV"),
    ("¿Dónde pago los laboratorios?", "OTROS-SERV"),
])
def test_extraer_tramite(texto, codigo):
    ts = GrafoSimulado(".").run("MATCH (t:Tramite) RETURN t.codigo AS codigo, t.nombre AS nombre")
    cat = GrafoSimulado(".").run("MATCH (t:Tramite)\n RETURN t.codigo AS codigo, t.nombre AS nombre, t.claves AS claves, t.prioridad AS prioridad")
    assert [t["codigo"] for t in nlp.extraer_tramite(texto, cat)] == [codigo]


def test_tramite_sin_claves_no_se_inventa():
    cat = GrafoSimulado(".").run("MATCH (t:Tramite) RETURN t.codigo AS codigo, t.nombre AS nombre, t.claves AS claves, t.prioridad AS prioridad")
    assert nlp.extraer_tramite("¿Se puede pagar con Yappy?", cat) == []


@pytest.mark.parametrize("texto,monto", [("¿Cuánto cuesta la matrícula?", True), ("¿Hasta cuándo puedo pagar?", True),
                                          ("¿Cuál es el monto de la matrícula?", True), ("¿Cómo pago la matrícula?", False)])
def test_pide_monto_o_fecha(texto, monto):
    assert nlp.pide_monto_o_fecha(texto) is monto


def test_habla_de_pagos():
    assert nlp.habla_de_pagos("¿Cómo pago la matrícula?")
    assert not nlp.habla_de_pagos("¿Dónde puedo comer cerca de la UTP?")
