"""Gestor de diálogo (Hito 2, capa 2 y sección 5): aclaraciones pendientes (Obtain / Receive), comandos de
memoria y respuestas a la pregunta que el propio chatbot hizo.

La memoria de trabajo es un dict por sesión (Hito 2, 4.1). Claves:
    ultima      última asignatura mencionada (entidad)
    aprobadas   códigos que el estudiante declaró aprobados (no se verifican ni se guardan fuera de la sesión)
    pendiente   aclaración que el chatbot espera en el siguiente mensaje (ver `nueva_pendiente`)
"""
import re

from app.nlp import nlp

AFIRMA = re.compile(r"^(si|sii|sip|claro|correcto|exacto|asi es|esa|ese|esa misma|eso|ok|dale|afirmativo|yes)\b")
NIEGA = re.compile(r"^(no|nop|nope|negativo|otra|otro|ninguna|ninguno)\b")
ORDINALES = {"primera": 0, "primero": 0, "primer": 0, "segunda": 1, "segundo": 1, "tercera": 2, "tercero": 2,
             "tercer": 2, "cuarta": 3, "cuarto": 3, "ultima": -1, "ultimo": -1}
ARABIGOS = {"1": "i", "2": "ii", "3": "iii", "4": "iv", "5": "v"}

_VER = [re.compile(p) for p in (
    r"\b(mis|las) (materias|asignaturas) (aprobadas|declaradas|anotadas)\b",
    r"\bque (materias |asignaturas )?(llevo|tengo|he) (declarado|declaradas|anotado|anotadas|aprobado|aprobadas)\b",
    r"\bque (tienes|llevas) anotado\b")]
_OLVIDAR = [re.compile(p) for p in (
    r"\b(olvida|borra|limpia|elimina|reinicia|resetea)\b.*\b(todo|aprobadas|aprobado|declaradas|materias|memoria|conversacion)\b",
    r"\b(empezar|empecemos|comenzar) de nuevo\b",
    r"\bnueva conversacion\b")]


def comando_memoria(texto):
    """'ver' (qué materias llevo declaradas) | 'olvidar' (borrar la memoria de la sesión) | None."""
    q = nlp.normalize(texto)
    if any(p.search(q) for p in _OLVIDAR):
        return "olvidar"
    if any(p.search(q) for p in _VER):
        return "ver"
    return None


def nueva_pendiente(tipo, intencion, texto, p, candidatos=()):
    """Aclaración que el chatbot espera en el siguiente mensaje.
    tipo: 'confirmar'  (¿Te refieres a X?)           -> responde sí / no / otra materia
          'elegir'     (¿Cuál: Cálculo I, II o III?)  -> responde numeral, ordinal, nombre o código
          'falta_asignatura' (¿Sobre qué materia?)    -> responde con la materia
          'tramite'    (¿Qué quieres pagar?)          -> responde con el trámite (nombre, palabra clave u orden)
    `texto` es la pregunta original: al resolverse la aclaración se vuelve a procesar con la materia elegida."""
    cands = [{"codigo": c["codigo"], "nombre": c["nombre"], "numeral": c.get("numeral"),
              **({"claves": c["claves"], "prioridad": c.get("prioridad")} if "claves" in c else {})}
             for c in candidatos]
    return {"tipo": tipo, "intencion": intencion, "texto": texto, "p": p, "candidatos": cands, "opciones": cands}


def _elegir(texto, q, fuertes, cands):
    """Entre las candidatas de una ambigüedad, la que indica el mensaje (nombre, código, numeral u ordinal).
    Numeral y ordinal solo valen en respuestas cortas: en '¿Cuántos créditos vale Inglés I?' el 'I' no elige nada."""
    cods = {c["codigo"] for c in cands}
    for e in fuertes:
        if e["codigo"] in cods:
            return e
    if fuertes:  # nombró otra materia: es una pregunta nueva
        return None
    toks = q.split()
    for c in cands:
        if c["codigo"] in toks:
            return c
    if "?" in texto or len(toks) > 4:
        return None
    for t in toks:
        num = ARABIGOS.get(t, t)
        for c in cands:
            if c.get("numeral") == num:
                return c
    for t in toks:
        if t in ORDINALES:
            i = ORDINALES[t]
            return cands[i] if -len(cands) <= i < len(cands) else None
    return None


def _repetir(pend, texto, q, mensaje):
    """Respuesta corta que no aclara nada ('sí' cuando se pidió elegir): se repite la pregunta, hasta 2 veces.
    Un mensaje largo o con signo de pregunta se trata como pregunta nueva (devuelve None)."""
    if "?" in texto or len(q.split()) > 3 or pend.get("intentos", 0) >= 2:
        return None
    return ("pedir", mensaje, {**pend, "intentos": pend.get("intentos", 0) + 1})


def resolver_pendiente(texto, pend, catalogo):
    """Interpreta `texto` como respuesta a la aclaración `pend`.
    Devuelve ('objetivo', entidad)           la materia quedó identificada: se re-procesa la pregunta original;
             ('pedir', mensaje, pendiente)   hay que seguir preguntando;
             None                            el mensaje es una pregunta nueva: se descarta la aclaración."""
    q = nlp.normalize(texto)
    ents = nlp.extraer_asignaturas(texto, catalogo)
    fuertes = [e for e in ents if e["score"] >= nlp.FUERTE]
    tipo = pend["tipo"]
    if tipo == "tramite":
        ts = nlp.extraer_tramite(texto, pend["candidatos"])
        if len(ts) == 1:
            return ("objetivo", ts[0])
        c = _elegir(texto, q, [], pend["candidatos"])
        if c:
            return ("objetivo", c)
        opciones = "; ".join(c["nombre"] for c in pend["candidatos"])
        return _repetir(pend, texto, q, f"No identifiqué cuál. Elige una: {opciones}.")
    if tipo == "elegir":
        c = _elegir(texto, q, fuertes, pend["candidatos"])
        if c:
            return ("objetivo", c)
        opciones = ", ".join(f"{c['nombre']} ({c['codigo']})" for c in pend["candidatos"])
        return _repetir(pend, texto, q, f"No identifiqué cuál. Elige una: {opciones}. "
                        "Puedes responder con el numeral (II), el orden (la segunda) o el código.")
    if tipo == "confirmar":
        c = pend["candidatos"][0]
        if fuertes and len(q.split()) <= 8:
            return ("objetivo", fuertes[0])
        if AFIRMA.match(q):
            return ("objetivo", c)
        if NIEGA.match(q):
            nueva = nueva_pendiente("falta_asignatura", pend["intencion"], pend["texto"], pend["p"])
            return ("pedir", "Entendido. ¿Sobre qué asignatura preguntas? Escribe su nombre o su código.", nueva)
        return _repetir(pend, texto, q, f"¿Te refieres a {c['nombre']} ({c['codigo']})? Responde sí o no, "
                        "o escribe la materia.")
    if tipo == "falta_asignatura":
        if len(fuertes) == 1 and ("?" not in texto or len(q.split()) <= 6):
            return ("objetivo", fuertes[0])
        dudosas = [e for e in ents if e["score"] < nlp.FUERTE]
        if not fuertes and dudosas and len(q.split()) <= 6:
            d = dudosas[0]
            nueva = nueva_pendiente("confirmar", pend["intencion"], pend["texto"], pend["p"], [d])
            return ("pedir", f"¿Te refieres a {d['nombre']} ({d['codigo']})?", nueva)
        return _repetir(pend, texto, q, "No identifiqué la materia. Escribe su nombre completo o su código de 4 dígitos.")
    return None
