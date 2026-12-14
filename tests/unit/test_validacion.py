"""Pruebas de la validación de datos (Hito 2, 7.3 y 10.2). No necesitan Neo4j."""
from app.graph.validacion import validar, validar_archivos


def fila(codigo, nombre, req="", anio="I", sem="I", cred="3"):
    return {"codigo": codigo, "nombre": nombre, "creditos": cred, "anio": anio, "semestre": sem, "requisitos": req}


def test_los_csv_reales_son_validos():
    _, (errores, _) = validar_archivos(".")
    assert errores == []


def test_detecta_ciclo():
    errores, _ = validar([fila("0001", "A", "0002"), fila("0002", "B", "0001")])
    assert any("ciclo" in e for e in errores)


def test_detecta_requisito_inexistente_duplicados_y_codigo_corto():
    errores, _ = validar([fila("0001", "A", "9999"), fila("0001", "A2"), fila("123", "B")])
    texto = " | ".join(errores)
    assert "9999 no existe" in texto and "código duplicado 0001" in texto and "«123»" in texto


def test_detecta_nombre_duplicado_y_requisito_repetido_o_propio():
    errores, _ = validar([fila("0001", "Igual", "0001"), fila("0002", "igual", "0001 0001")])
    texto = " | ".join(errores)
    assert "nombre duplicado" in texto and "propio requisito" in texto and "repetido" in texto


def test_alias_ambiguo_o_huerfano():
    filas = [fila("0001", "A"), fila("0002", "B")]
    errores, _ = validar(filas, alias=[{"alias": "x", "codigo": "0001"}, {"alias": "x", "codigo": "0002"},
                                       {"alias": "y", "codigo": "7777"}])
    texto = " | ".join(errores)
    assert "ambiguo" in texto and "7777" in texto


def test_aviso_si_el_requisito_se_ve_despues():
    _, avisos = validar([fila("0001", "A", "0002", anio="I"), fila("0002", "B", anio="III")])
    assert avisos


def test_valida_tramites():
    t = {"codigo": "T", "metodos": "", "fuente": "http://otro.com", "consultado": "ayer", "claves": "(sin cerrar"}
    errores, _ = validar([fila("0001", "A")], tramites=[t])
    texto = " | ".join(errores)
    assert "métodos" in texto and "utp.ac.pa" in texto and "fecha" in texto and "clave inválida" in texto
