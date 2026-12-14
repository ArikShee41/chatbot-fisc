"""Flujos de conversación completos: NLP + plantillas + reglas + memoria. Usan Neo4j real o el grafo simulado."""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402
from app.inference import engine  # noqa: E402


def conversar(*mensajes):
    mem, salidas = {}, []
    for m in mensajes:
        salidas.append(engine.responder(m, mem))
    return salidas, mem


# --- aclaraciones con estado (Obtain / Receive) ---------------------------------------------------
def test_ambigua_se_resuelve_con_numeral():
    r, _ = conversar("¿Qué prerrequisitos tiene Cálculo?", "la II")
    assert r[0]["tipo"] == "aclaracion" and len(r[0]["opciones"]) == 3
    assert r[1]["tipo"] == "respuesta" and r[1]["objetivo"] == "7988" and "Cálculo I (7987)" in r[1]["respuesta"]


@pytest.mark.parametrize("respuesta,codigo", [("2", "8320"), ("la segunda", "8320"), ("8319", "8319"),
                                              ("Física II", "8320")])
def test_ambigua_se_resuelve_de_varias_formas(respuesta, codigo):
    r, _ = conversar("¿En qué semestre se ve Física?", respuesta)
    assert r[1]["tipo"] == "respuesta" and r[1]["objetivo"] == codigo


def test_confirmar_con_si_y_con_no():
    r, mem = conversar("¿Qué prerrequisitos tiene Inteligencia Artificiall?", "sí")
    assert r[0]["tipo"] == "aclaracion" and r[1]["objetivo"] == "1197"
    r, _ = conversar("¿Qué prerrequisitos tiene Inteligencia Artificiall?", "no", "Estructura de Datos II")
    assert "Sobre qué asignatura" in r[1]["respuesta"] and r[2]["objetivo"] == "8394"


def test_falta_materia_y_se_responde_con_ella():
    r, _ = conversar("¿Cuáles son los requisitos de esa materia?", "Estructura de Datos II")
    assert r[0]["tipo"] == "aclaracion" and r[1]["tipo"] == "respuesta" and r[1]["objetivo"] == "8394"


def test_pregunta_nueva_descarta_la_aclaracion():
    r, mem = conversar("¿Qué prerrequisitos tiene Cálculo?", "¿Cuántos créditos vale Inglés I?")
    assert r[1]["intencion"] == "creditos" and r[1]["objetivo"] == "8355" and "pendiente" not in mem


def test_respuesta_corta_inutil_repite_y_luego_suelta():
    r, mem = conversar("¿Qué prerrequisitos tiene Física?", "ok", "ok", "ok")
    assert r[1]["tipo"] == "aclaracion" and r[2]["tipo"] == "aclaracion" and "pendiente" not in mem


# --- materia inexistente (R5 refinada) -----------------------------------------------------------
def test_materia_inexistente():
    r, _ = conversar("¿Qué necesito para ver Cálculo IV?", "¿Qué prerrequisitos tiene Física Cuántica?")
    assert r[0]["tipo"] == "sin_informacion" and "Cálculo I (7987)" in r[0]["respuesta"]
    assert r[1]["tipo"] == "sin_informacion" and "Física Cuántica" in r[1]["respuesta"]


# --- cadena completa ------------------------------------------------------------------------------
def test_cadena_de_prerrequisitos():
    (r,), _ = conversar("dame la cadena completa de prerrequisitos de Aprendizaje Automático")
    assert "Nivel 1" in r["respuesta"] and "Nivel 3" in r["respuesta"] and "Estadística Aplicada (1563)" in r["respuesta"]
    assert "cadena" in r["how"] and r["regla"].endswith("CAD")


def test_cadena_de_dependientes():
    (r,), _ = conversar("¿qué materias se habilitan en cadena si apruebo Cálculo I?")
    assert "Simulación de Sistemas (8456)" in r["respuesta"] and "Nivel 4" in r["respuesta"]


def test_sin_cadena_sigue_igual():
    (r,), _ = conversar("¿Qué prerrequisitos tiene Aprendizaje Automático?")
    assert "Nivel" not in r["respuesta"] and r["how"].get("cadena") is None


# --- memoria: declaraciones, negaciones y comandos -------------------------------------------------
def test_declaracion_negacion_y_olvido():
    r, mem = conversar("ya aprobé Cálculo I y Física I", "¿puedo inscribir Cálculo II?", "no he aprobado Cálculo I",
                       "¿puedo inscribir Cálculo II?", "¿qué materias he aprobado?", "olvida todo",
                       "¿qué materias he aprobado?")
    assert r[0]["intencion"] == "declaracion" and sorted(r[0]["aprobadas"]) == ["7987", "8319"]
    assert r[1]["veredicto"] == "si" and r[3]["veredicto"] == "no"
    assert "Física I" in r[4]["respuesta"] and "Cálculo I" not in r[4]["respuesta"]
    assert mem == {} and "Todavía no me has dicho" in r[6]["respuesta"]


def test_negacion_dentro_de_la_pregunta():
    (r,), _ = conversar("¿puedo inscribir Aprendizaje Automático si aprobé Inteligencia Artificial pero no Análisis de Datos?")
    assert r["veredicto"] == "no" and "Análisis de Datos" in r["respuesta"]


def test_direccion_de_requisito_corregida():
    (r,), _ = conversar("¿De qué es requisito Geografía de Panamá?")
    assert r["intencion"] == "dependientes" and "no es prerrequisito de ninguna" in r["respuesta"]


# --- pagos y trámites -------------------------------------------------------------------------------
def test_pago_de_matricula():
    (r,), _ = conversar("¿Cómo pago la matrícula?")
    assert r["tipo"] == "respuesta" and r["objetivo"] == "MAT-COMPLETA" and "Yappy" in r["respuesta"]
    assert "utp.ac.pa/pago-de-matricula-completa" in r["respuesta"] and r["how"]["parametros"] == {"codigo": "MAT-COMPLETA"}


def test_otros_servicios_solo_en_caja():
    (r,), _ = conversar("¿Dónde pago los laboratorios?")
    assert "Solo en caja" in r["respuesta"] and r["objetivo"] == "OTROS-SERV"


def test_solicitud_de_historial_tiene_pasos():
    (r,), _ = conversar("¿Cómo solicito mi historial académico?")
    assert r["objetivo"] == "HISTORIAL" and "Pasos:" in r["respuesta"] and "matricula.utp.ac.pa" in r["respuesta"]


@pytest.mark.parametrize("pregunta", ["¿Cuánto cuesta la matrícula?", "¿Hasta qué fecha puedo pagar la matrícula?"])
def test_montos_y_fechas_no_se_inventan(pregunta):
    (r,), _ = conversar(pregunta)
    assert r["tipo"] == "sin_informacion" and "B/." not in r["respuesta"] and "no publican" in r["respuesta"]


def test_pago_ambiguo_pide_elegir_trámite():
    r, _ = conversar("¿Cómo pago?", "el de postgrado")
    assert r[0]["tipo"] == "aclaracion" and len(r[0]["opciones"]) == 6
    assert r[1]["objetivo"] == "MAT-POSGRADO"


def test_fuera_de_tema_parecido_a_pago_se_rechaza():
    (r,), _ = conversar("¿Dónde puedo comer cerca de la UTP?")
    assert r["tipo"] == "rechazo"


# --- API --------------------------------------------------------------------------------------------
def test_api_chat_sesion_y_borrado():
    c = TestClient(app)
    r = c.post("/chat", json={"sesion": "t1", "texto": "ya aprobé Cálculo I"}).json()
    assert r["tipo"] == "respuesta" and r["aprobadas"] == ["7987"]
    assert c.get("/sesion/t1").json()["aprobadas"][0]["nombre"] == "Cálculo I"
    assert c.delete("/sesion/t1").json() == {"borrada": True}
    assert c.get("/sesion/t1").json()["aprobadas"] == []


def test_api_valida_entrada_y_salud():
    c = TestClient(app)
    assert c.post("/chat", json={"sesion": "t2", "texto": ""}).status_code == 422
    assert c.post("/chat", json={"sesion": "x" * 65, "texto": "hola"}).status_code == 422
    assert c.get("/salud").json()["estado"] == "ok"
    assert "Chatbot académico FISC" in c.get("/").text


def test_api_las_aclaraciones_viajan_con_opciones():
    c = TestClient(app)
    r = c.post("/chat", json={"sesion": "t3", "texto": "¿Qué prerrequisitos tiene Cálculo?"}).json()
    assert r["tipo"] == "aclaracion" and [o["codigo"] for o in r["opciones"]] == ["7987", "7988", "8322"]
    assert c.get("/sesion/t3").json()["aclaracion_pendiente"] is True


def test_almacen_limita_sesiones(monkeypatch):
    from app.api import main
    monkeypatch.setattr(main, "MAX_SESIONES", 3)
    a = main.Almacen()
    for i in range(5):
        a.obtener(f"s{i}")
    assert list(a._datos) == ["s2", "s3", "s4"]
