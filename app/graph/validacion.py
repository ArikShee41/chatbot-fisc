"""Validación de los datos del plan antes de cargarlos al grafo (Hito 2, 7.3 y 10.2).

Detecta en los CSV lo mismo que las métricas semánticas buscan después en Neo4j: ciclos, duplicados, requisitos que
apuntan a códigos inexistentes. Es Python puro, sin Neo4j, así que corre en cualquier computadora y en las pruebas.
Devuelve (errores, avisos): un error impide cargar; un aviso se revisa a mano (puede ser correcto).
"""
import csv
import re
from pathlib import Path

ANIOS = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
SEMESTRES = {"": 0, "I": 1, "II": 2, "Verano": 3}
# el plan escribe «CURSAR IV AÑO» y también «CURSAR SEGUNDO AÑO»; ambas formas son válidas
REQ_AVANCE = re.compile(r"^CURSAR (I|II|III|IV|V|PRIMER|SEGUNDO|TERCER|CUARTO|QUINTO) AÑO$")


def _parse(texto):
    """Misma lectura que scripts.load_graph.parse_requisitos (importarla crearía una dependencia circular)."""
    if texto.startswith("CURSAR"):
        return [], texto
    reqs, tipo = [], "previo"
    for tok in texto.split():
        if tok == "S":
            tipo = "S"
        else:
            reqs.append((tok, tipo))
            tipo = "previo"
    return reqs, None


def _ciclo(req):
    """Devuelve un ciclo {a -> b -> ... -> a} como lista de códigos, o None. DFS con colores."""
    estado, pila = {}, []

    def visita(c):
        estado[c] = 1
        pila.append(c)
        for b in req.get(c, []):
            if estado.get(b) == 1:
                return pila[pila.index(b):] + [b]
            if b not in estado and (ciclo := visita(b)):
                return ciclo
        pila.pop()
        estado[c] = 2
        return None

    for c in list(req):
        if c not in estado and (ciclo := visita(c)):
            return ciclo
    return None


def validar(filas, alias=(), tramites=()):
    """filas: dicts del CSV del plan (codigo, nombre, creditos, anio, semestre, requisitos);
    alias: dicts del CSV de alias (alias, codigo); tramites: dicts del CSV de trámites."""
    errores, avisos = [], []
    por = {}
    for i, f in enumerate(filas, start=2):  # línea 2 = primera fila de datos
        c = f["codigo"]
        if not re.fullmatch(r"\d{4}", c):
            errores.append(f"línea {i}: el código «{c}» no son 4 dígitos (¿se perdió un cero a la izquierda?)")
        if c in por:
            errores.append(f"línea {i}: código duplicado {c} ({por[c]['nombre']} y {f['nombre']})")
        por[c] = f
        if not f["nombre"].strip():
            errores.append(f"línea {i}: la asignatura {c} no tiene nombre")
        if not f["creditos"].isdigit() or int(f["creditos"]) <= 0:
            errores.append(f"línea {i}: créditos inválidos en {c}: «{f['creditos']}»")
        if f["anio"] not in ANIOS:
            errores.append(f"línea {i}: año inválido en {c}: «{f['anio']}»")
        if f["semestre"] not in SEMESTRES:
            errores.append(f"línea {i}: semestre inválido en {c}: «{f['semestre']}»")
    nombres = {}
    for f in filas:
        nombres.setdefault(f["nombre"].strip().lower(), []).append(f["codigo"])
    for n, cods in nombres.items():
        if len(cods) > 1:
            errores.append(f"nombre duplicado «{n}» en los códigos {', '.join(cods)}")

    req = {}
    for f in filas:
        c = f["codigo"]
        reqs, avance = _parse(f["requisitos"])
        req[c] = [b for b, _ in reqs]
        vistos = set()
        for b, tipo in reqs:
            if not re.fullmatch(r"\d{4}", b):
                errores.append(f"{c}: el requisito «{b}» no es un código de 4 dígitos")
            elif b not in por:
                errores.append(f"{c}: el requisito {b} no existe en el plan")
            elif b == c:
                errores.append(f"{c}: la asignatura es su propio requisito")
            if b in vistos:
                errores.append(f"{c}: el requisito {b} está repetido")
            vistos.add(b)
            if b in por and f["anio"] in ANIOS and por[b]["anio"] in ANIOS:
                orden = lambda x: (ANIOS[x["anio"]], SEMESTRES.get(x["semestre"], 0))  # noqa: E731
                if orden(por[b]) > orden(f):
                    avisos.append(f"{c} {f['nombre']} (año {f['anio']}) requiere {b} {por[b]['nombre']}, que se ve "
                                  f"después (año {por[b]['anio']}): revisa que el plan lo diga así")
        if avance and not REQ_AVANCE.match(avance):
            errores.append(f"{c}: requisito especial no reconocido «{avance}» (se esperaba «CURSAR IV AÑO» o «CURSAR SEGUNDO AÑO»)")
    ciclo = _ciclo(req)
    if ciclo:
        errores.append("ciclo en los prerrequisitos: " + " -> ".join(ciclo))

    por_alias = {}
    for a in alias:
        if a["codigo"] not in por:
            errores.append(f"alias «{a['alias']}» apunta al código {a['codigo']}, que no existe")
        por_alias.setdefault(a["alias"].strip().lower(), set()).add(a["codigo"])
    for a, cods in por_alias.items():
        if len(cods) > 1:
            errores.append(f"alias «{a}» ambiguo: apunta a {', '.join(sorted(cods))}")
        if a in nombres and nombres[a] and set(nombres[a]) != cods:
            avisos.append(f"el alias «{a}» coincide con el nombre de otra asignatura")
    codigos_t = set()
    for t in tramites:
        c = t["codigo"]
        if c in codigos_t:
            errores.append(f"trámite duplicado {c}")
        codigos_t.add(c)
        if not [m for m in t["metodos"].split(";") if m.strip()]:
            errores.append(f"trámite {c}: no tiene métodos de pago")
        if not t["fuente"].startswith("https://utp.ac.pa/"):
            errores.append(f"trámite {c}: la fuente debe ser una página de utp.ac.pa")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", t["consultado"]):
            errores.append(f"trámite {c}: fecha de consulta inválida «{t['consultado']}»")
        for clave in t["claves"].split(";"):
            try:
                re.compile(clave)
            except re.error as e:
                errores.append(f"trámite {c}: clave inválida «{clave}» ({e})")
    return errores, avisos


def validar_archivos(raiz="."):
    raiz = Path(raiz)
    filas = list(csv.DictReader(open(raiz / "data/csv/asignaturas.csv", encoding="utf-8")))
    alias = list(csv.DictReader(open(raiz / "data/csv/alias.csv", encoding="utf-8")))
    tramites = list(csv.DictReader(open(raiz / "data/csv/tramites.csv", encoding="utf-8")))
    return filas, validar(filas, alias, tramites)
