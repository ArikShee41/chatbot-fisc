"""Módulo NLP: normalización, clasificador de intenciones y extractor de entidades (Hito 2, 4.2)."""
import csv
import re
import unicodedata

from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

# Hito 2, sección 8: si P < umbral se pide aclaración. Alpha usó 0.70; calibrado en el conjunto dev
# para el Beta: con 8 clases P rara vez pasa 0.70 y se rechazaban intenciones correctas.
UMBRAL_P = 0.45
FUERTE, DEBIL = 90, 75  # umbrales de similitud para entidades


def normalize(texto):
    """Minúsculas, sin tildes ni signos. Los códigos de 4 dígitos quedan como texto ('0104')."""
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = " ".join(re.sub(r"[^a-z0-9ñ]+", " ", t).split())
    # Beta: "calculo 2" / "estructura de datos ll" -> numeración romana como en el plan
    t = re.sub(r"(?<=[a-z]) ([1-5])\b", lambda m: " " + ["i", "ii", "iii", "iv", "v"][int(m.group(1)) - 1], t)
    return re.sub(r"\bll\b", "ii", t)


def entrenar_clasificador(catalogo, ruta="data/preguntas/train.csv"):
    filas = list(csv.DictReader(open(ruta, encoding="utf-8")))
    # Beta: n-gramas de caracteres (tolera "inclusiones" vs "inclusion" y faltas de ortografía)
    modelo = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                           LogisticRegression(max_iter=2000, C=10))
    modelo.fit([enmascarar(f["pregunta"], catalogo) for f in filas], [f["intencion"] for f in filas])
    return modelo


def enmascarar(texto, catalogo):
    """Beta: reemplaza las asignaturas por 'asignatura' para que sus palabras ("Inteligencia Artificial",
    "Graduación I") no influyan en la intención."""
    q = normalize(texto)
    for e in sorted(extraer_asignaturas(texto, catalogo), key=lambda e: e["inicio"], reverse=True):
        q = q[:e["inicio"]] + "asignatura" + q[e["fin"]:]
    return q


def clasificar(modelo, texto, catalogo):
    """Devuelve (intención, P) con P = probabilidad de la clase más probable."""
    probs = modelo.predict_proba([enmascarar(texto, catalogo)])[0]
    i = probs.argmax()
    return str(modelo.classes_[i]), float(probs[i])


def _en_limites(q, ini, fin):
    """Beta: la coincidencia debe empezar y terminar en límite de palabra ("calculo iv" no es "calculo i")."""
    return (ini == 0 or q[ini - 1] == " ") and (fin == len(q) or q[fin] == " ")


def extraer_asignaturas(texto, catalogo):
    """catalogo: lista de dicts {codigo, nombre, alias}. Devuelve entidades ordenadas por posición en el texto:
    [{codigo, nombre, score, inicio, fin}]. Score >= FUERTE se acepta; entre DEBIL y FUERTE es dudosa."""
    q = normalize(texto)
    candidatos = []
    for a in catalogo:
        sin_parentesis = normalize(re.sub(r"\(.*?\)", "", a["nombre"]))
        exactos = [a["codigo"], sin_parentesis] + [normalize(x) for x in a.get("alias") or []]
        m = next((m for x in exactos for m in [re.search(rf"\b{re.escape(x)}\b", q)] if m), None)
        if m:
            candidatos.append({**a, "score": 100.0, "inicio": m.start(), "fin": m.end()})
        # fuzzy para faltas de ortografía; sin el paréntesis: "Física II (Electricidad...)" -> "fisica ii"
        # si el texto es más corto que el nombre, partial_ratio busca el TEXTO dentro del nombre y "sí" o "no"
        # coinciden al 100 % con "Análisis..." o "Tecnología..."; solo se compara cuando el texto puede contener el nombre
        al = None
        if len(q) >= len(sin_parentesis) - 3:
            al = fuzz.partial_ratio_alignment(sin_parentesis, q, score_cutoff=DEBIL)
        if al and _en_limites(q, al.dest_start, al.dest_end):
            candidatos.append({**a, "score": al.score, "inicio": al.dest_start, "fin": al.dest_end})
    # el mejor score gana; en empate, el nombre más largo ("Cálculo II" antes que "Cálculo I")
    candidatos.sort(key=lambda c: (c["score"], len(c["nombre"])), reverse=True)
    elegidos = []
    for c in candidatos:
        if all(c["codigo"] != e["codigo"] and (c["fin"] <= e["inicio"] or c["inicio"] >= e["fin"]) for e in elegidos):
            elegidos.append(c)
    return sorted(elegidos, key=lambda c: c["inicio"])


ANIOS = {"primer": "I", "primero": "I", "segundo": "II", "tercer": "III", "tercero": "III",
         "cuarto": "IV", "quinto": "V"}


def extraer_filtro(texto):
    """'cuarto año segundo semestre' -> {'anio': 'IV', 'sem': 'II'}"""
    q = normalize(texto)
    filtro = {}
    m = re.search(r"\b(primer|primero|segundo|tercer|tercero|cuarto|quinto|([1-5])(?:er|ro|do|to)?)\s+ano\b", q)
    if m:
        filtro["anio"] = ["I", "II", "III", "IV", "V"][int(m.group(2)) - 1] if m.group(2) else ANIOS[m.group(1)]
    m = re.search(r"\b(primer|segundo)\s+semestre\b", q)
    if m:
        filtro["sem"] = "I" if m.group(1) == "primer" else "II"
    if "verano" in q:
        filtro["sem"] = "Verano"
    return filtro


# ---------------------------------------------------------------------------------------------
# Extensiones posteriores al Beta: familias de materias, materia desconocida, cadena completa,
# declaraciones (aprobé / no aprobé). Todas son funciones puras sobre el texto y el catálogo.
# ---------------------------------------------------------------------------------------------
ROMANOS = ["i", "ii", "iii", "iv", "v"]
# palabras que pueden seguir al nombre de una familia sin cambiar de materia ("calculo de ..." sí, "fisica cuantica" no)
SIGUE_FAMILIA = {"de", "del", "y", "o", "si", "que", "para", "en", "con", "es", "se", "tiene", "pide",
                 "cuando", "donde", "por", "la", "el", "ya", "pero", "como", "cual"}


def _base_numeral(nombre_norm):
    """'calculo ii' -> ('calculo', 'ii'); 'inteligencia artificial' -> ('inteligencia artificial', None)"""
    toks = nombre_norm.split()
    if toks and toks[-1] in ROMANOS:
        return " ".join(toks[:-1]), toks[-1]
    return nombre_norm, None


def familias(catalogo):
    """Materias que comparten nombre y solo cambian de numeral (Cálculo I, II, III).
    Devuelve {base: {numeral: {codigo, nombre}}} solo para familias con al menos dos materias.
    También se agrupan los alias terminados en numeral ('programacion i', 'tesis ii')."""
    fam = {}
    for a in catalogo:
        nombres = [normalize(re.sub(r"\(.*?\)", "", a["nombre"]))] + [normalize(x) for x in a.get("alias") or []]
        for nom in nombres:
            base, num = _base_numeral(nom)
            if num and len(base) >= 4:
                fam.setdefault(base, {})[num] = {"codigo": a["codigo"], "nombre": a["nombre"], "numeral": num}
    return {b: m for b, m in fam.items() if len({x["codigo"] for x in m.values()}) >= 2}


def _nombre_familia(base, miembros):
    """Nombre para mostrar con tildes ('Cálculo'): el de una materia miembro sin paréntesis ni numeral."""
    for m in miembros.values():
        nom = re.sub(r"\s*\(.*?\)", "", m["nombre"]).strip()
        n, num = _base_numeral(normalize(nom))
        if num and n == base:
            return " ".join(nom.split()[:-1])
    return base.title()


def parecida(mencion, catalogo, umbral=80):
    """Materia del catálogo cuyo nombre se parece a `mencion` (para faltas de ortografía como 'Inteligencia
    Artificiall'); None si ninguna supera el umbral. Se usa solo con menciones escritas con mayúscula inicial."""
    q = normalize(mencion)
    mejor = None
    for a in catalogo:
        nombre = normalize(re.sub(r"\(.*?\)", "", a["nombre"]))
        sc = fuzz.ratio(q, nombre)
        if len(q.split()) >= 2 and len(q) < len(nombre):  # 'Métdoos Numéricos' es parte de 'Métodos Numéricos para Ingeniería'
            sc = max(sc, fuzz.partial_ratio(q, nombre) - 3)
        if sc >= umbral and (mejor is None or sc > mejor["score"]):
            mejor = {"codigo": a["codigo"], "nombre": a["nombre"], "score": sc}
    return mejor


def extraer_familias(texto, catalogo, fuertes):
    """Menciones de una familia sin materia concreta.
    - 'Cálculo' / 'Física' sin numeral  -> ambigua (numeral None): hay que preguntar cuál.
    - 'Cálculo IV' (numeral que no existe) -> inexistente (existe False).
    `fuertes`: entidades ya aceptadas; si alguna miembro de la familia ya se identificó, no hay duda que resolver."""
    q = normalize(texto)
    aceptadas = {e["codigo"] for e in fuertes}
    res = []
    for base, miembros in familias(catalogo).items():
        m = re.search(rf"\b{re.escape(base)}\b(?:\s+(\w+))?", q)
        if not m:
            continue
        sig = m.group(1)
        if sig in ROMANOS:
            if sig not in miembros:
                res.append({"base": base, "nombre": _nombre_familia(base, miembros), "numeral": sig, "existe": False,
                            "miembros": list(miembros.values())})
        elif sig is None or sig in SIGUE_FAMILIA:
            if not any(x["codigo"] in aceptadas for x in miembros.values()):
                res.append({"base": base, "nombre": _nombre_familia(base, miembros), "numeral": None, "existe": True,
                            "miembros": list(miembros.values())})
        # si sigue otra palabra ("fisica cuantica") es otra materia, no esta familia
    return res


_PAL = r"[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+"
_RUN = re.compile(rf"{_PAL}(?:\s+(?:(?:de|del|la|las|los|y|e|en|para)\s+)?(?:{_PAL}|[IVX]{{1,3}}\b))*")


def mencion_desconocida(texto, catalogo=None):
    """Frase con mayúscula inicial que no es la primera palabra de la oración ('Física Cuántica').
    Si se pasa `catalogo`, se omiten las frases que sí son una materia reconocida ('Cálculo I').
    Se usa cuando el extractor no identificó la materia que se pregunta: indica que el estudiante nombró algo que
    no está en el plan (o con una falta de ortografía). Si escribe todo en minúsculas no se detecta y el sistema
    pide aclaración."""
    for m in _RUN.finditer(texto):
        previo = texto[:m.start()].rstrip()
        if not previo or previo[-1] in "¿¡.!?\n":
            continue
        frase = re.sub(r"\s+(de|del|la|las|los|y|e|en|para)$", "", m.group(0).strip())
        if catalogo and any(e["score"] >= FUERTE for e in extraer_asignaturas(frase, catalogo)):
            continue
        return frase
    return None


_CADENA = re.compile(r"\b(cadena|completa|completo|indirecto|indirectos|transitivo|transitivos|ruta|secuencia|"
                     r"hasta llegar|desde cero|desde el inicio|en cadena)\b")


def pide_cadena(texto):
    """True si el estudiante pide toda la cadena ('cadena completa de prerrequisitos de X'), no solo los directos."""
    return bool(_CADENA.search(normalize(texto)))


_NEG = re.compile(r"\b(no|ni|nunca|sin)\b")
_APROB = re.compile(r"\b(aprobe|aprobado|aprobada|aprobados|aprobadas|pase|pasado|vi|visto|curse|cursado|termine|"
                    r"terminado|complete|completado|gane|ganado)\b")
_PREGUNTA = re.compile(r"\b(que|cual|cuales|cuando|cuanto|cuantos|cuantas|como|donde|quien|puedo|puede|podria|"
                       r"hay|tiene|tienen|necesito|requiere|requisito|prerrequisito)\b")


def declaraciones(texto, fuertes, objetivo=None):
    """Separa las materias mencionadas (salvo la que se pregunta) en aprobadas y negadas.
    Una materia es 'negada' si entre la mención anterior y ella aparece no / ni / nunca / sin
    ('no he aprobado X', 'aprobé A pero no B', 'ni X ni Y'). Devuelve (aprobadas, negadas) como listas de entidades."""
    q = normalize(texto)
    ini_objetivo = objetivo["codigo"] if objetivo else None
    aprobadas, negadas, previo_fin = [], [], 0
    for e in sorted(fuertes, key=lambda e: e["inicio"]):
        tramo = q[previo_fin:e["inicio"]]
        previo_fin = e["fin"]
        if e["codigo"] == ini_objetivo:
            continue
        tramo = re.split(r"\b(pero|aunque|sin embargo)\b", tramo)[-1]
        (negadas if _NEG.search(tramo) else aprobadas).append(e)
    return aprobadas, negadas


def es_declaracion(texto, fuertes):
    """Mensaje que solo informa materias aprobadas o no aprobadas ('ya aprobé Cálculo I', 'me equivoqué, no
    aprobé Física I'): sin signos de pregunta ni palabras interrogativas, con una materia y un verbo de aprobación."""
    if "?" in texto or "¿" in texto or not fuertes:
        return False
    q = normalize(texto)
    return bool(_APROB.search(q)) and not _PREGUNTA.search(q)


_DEP = re.compile(r"\b(de|para) que\b(?:\s+\w+){0,3}\s+(es|son)\s+(un\s+|el\s+)?(?:pre)?r?requisito\b")


def pide_dependientes(texto):
    """'¿De qué es requisito X?' / '¿Para qué materias es prerrequisito X?': pregunta por las materias que X habilita.
    Usa casi las mismas palabras que '¿Qué requisitos tiene X?', y el clasificador de palabras las confunde; este
    patrón corrige la dirección de la relación REQUIERE para no dar una respuesta equivocada con seguridad."""
    return bool(_DEP.search(normalize(texto)))


def extraer_tramite(texto, tramites):
    """Trámites cuyas claves (expresiones regulares en texto normalizado, columna `claves` de tramites.csv) aparecen
    en el texto. Gana el que más claves cumple; en empate, el de mayor `prioridad` (lo específico sobre lo general:
    'matrícula de postgrado' coincide con 'matricula' y con 'postgrado', y debe ganar postgrado).
    Devuelve la lista de trámites empatados: vacía (ninguno), uno (resuelto) o varios (ambiguo)."""
    q = normalize(texto)
    puntos = []
    for t in tramites:
        n = sum(1 for c in t.get("claves") or [] if re.search(rf"\b{c}\b", q))
        if n:
            puntos.append(((n, t.get("prioridad") or 0), t))
    if not puntos:
        return []
    mejor = max(p for p, _ in puntos)
    return [t for p, t in puntos if p == mejor]


_MONTO = re.compile(r"\b(cuanto (cuesta|cobran|vale|pago|es|sale)|costo|costos|precio|precios|monto|tarifa|arancel|"
                    r"fecha limite|hasta cuando|hasta que fecha|plazo|horario|a que hora|cuando (vence|cierra|termina))\b")


def pide_monto_o_fecha(texto):
    """Pregunta por montos, fechas límite u horarios de pago: las páginas de la UTP no publican esos datos."""
    return bool(_MONTO.search(normalize(texto)))


_PRE = re.compile(r"\b(que|cuales?)\s+(?:pre)?r?requisitos?\s+(tiene|tienen|pide|piden|exige|exigen|necesita)\b|"
                  r"\bque necesito para (ver|cursar|llevar|tomar)\b")


def pide_prerrequisitos(texto):
    """'¿Qué requisitos tiene X?': lo contrario de pide_dependientes; corrige la confusión en el otro sentido."""
    return bool(_PRE.search(normalize(texto)))


_PAGOS = re.compile(r"\b(pag\w*|solicit\w*|pid\w*|pedir|sac\w+|matricul\w*|certific\w*|diploma\w*|constancia|"
                    r"historial|caja|cajas|tarjeta|yappy|banca|billetera|servicios?|saldos?|costo|costos|precio|"
                    r"monto|cuesta|tramit\w*|secretaria|laboratorios?|retiro|inclusion|copia)\b")


def habla_de_pagos(texto):
    """True si el texto menciona algo de pagos o solicitud de servicios. Evita que '¿Dónde puedo comer cerca de la UTP?'
    se trate como trámite solo porque se parece a '¿Dónde puedo pagar...?'."""
    return bool(_PAGOS.search(normalize(texto)))


_SALUDO = re.compile(r"^\s*(?:(?:hola|buenos d[ií]as|buenas(?: tardes| noches| d[ií]as)?|buen d[ií]a|hey|saludos|"
                     r"disculpa(?:me)?|disculpe|oye|por favor|una pregunta|quisiera saber|quiero saber|"
                     r"me puedes decir|podr[ií]as decirme|necesito saber)\b[\s,.!;:]*)+", re.I)


def quitar_saludo(texto):
    """'hola, buenas tardes. ¿Qué necesito para ver IA?' -> '¿Qué necesito para ver IA?'. Un saludo delante cambiaba
    los n-gramas del texto y hundía el F1 en la prueba de robustez (de 0.94 a 0.48)."""
    return _SALUDO.sub("", texto).strip() or texto


# Palabras que el sistema necesita reconocer sin error de ortografía: estructura de la pregunta y trámites.
# Los nombres de materias no están aquí: los resuelve el extractor difuso, que pide confirmación.
VOCAB_CLAVE = ["semestre", "verano", "primer", "segundo", "tercer", "cuarto", "quinto", "requisito", "requisitos",
               "prerrequisito", "prerrequisitos", "inscribir", "matricular", "llevar", "cursar", "aprobe",
               "aprobado", "creditos", "matricula", "maestria", "postgrado", "posgrado", "historial", "diploma",
               "certificado", "parcial", "laboratorio", "laboratorios", "materias", "asignaturas", "necesito"]


def corregir_clave(texto, excluir=frozenset()):
    """Corrige letras transpuestas en las palabras de VOCAB_CLAVE ('smeestre' -> 'semestre', 'requiisto' ->
    'requisito', 'llvear' -> 'llevar'), el error de tecleo más común. Una palabra se corrige solo si tiene las MISMAS
    letras que una del vocabulario en otro orden: así 'cuánto' no se vuelve 'cuarto' ni 'materia' 'materias'.
    No toca palabras de menos de 5 letras ni las de nombres de materias (`excluir`).
    Sin esto, una falta en 'semestre' hacía que el filtro 'segundo smeestre' se ignorara y el bot respondiera con
    todo el año, sin avisar."""
    def arreglar(m):
        w = m.group(0)
        n = normalize(w)
        if len(n) < 5 or n in VOCAB_CLAVE or n in excluir or n in NO_CORREGIR or not n.isalpha():
            return w
        v = next((v for v in VOCAB_CLAVE if v != n and sorted(v) == sorted(n)), None)
        return (v.capitalize() if w[0].isupper() else v) if v else w
    return re.sub(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]+", arreglar, texto)


# palabras reales que tienen las mismas letras que una de VOCAB_CLAVE ("directos" y "creditos")
NO_CORREGIR = {"directos", "directo", "cuatro", "diferencia"}
