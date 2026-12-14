"""Motor de inferencia + subsistema explicativo (Hito 2, secciones 4.2, 4.3 y 6).

Flujo: NLP (intención + entidades) -> plantilla Cypher -> Neo4j -> reglas -> respuesta con trazas WHY/HOW.
"""
import re
import time

from app.dialog import dialogo
from app.graph.db import run
from app.nlp import nlp

PLANTILLAS = {
    "plan_materias": """MATCH (:PlanDeEstudio {codigo: 'LISC-2025'})<-[:PERTENECE_A]-(a:Asignatura)
        WHERE ($anio IS NULL OR a.anio = $anio) AND ($sem IS NULL OR a.semestre = $sem)
        RETURN a.codigo AS codigo, a.nombre AS nombre, a.anio AS anio, a.semestre AS semestre
        ORDER BY a.anio, a.semestre, a.nombre""",
    "semestre_materia": """MATCH (a:Asignatura {codigo: $codigo})
        RETURN a.nombre AS nombre, a.anio AS anio, a.semestre AS semestre""",
    "prerrequisitos": """MATCH (a:Asignatura {codigo: $codigo})
        RETURN a.nombre AS nombre,
               [(a)-[r:REQUIERE]->(b) | {codigo: b.codigo, nombre: b.nombre, tipo: r.tipo}] AS requiere,
               [(a)-[:TIENE_REQUISITO]->(q) | q.descripcion] AS avance""",
    "dependientes": """MATCH (a:Asignatura {codigo: $codigo})
        RETURN a.nombre AS nombre,
               [(d)-[r:REQUIERE]->(a) | {codigo: d.codigo, nombre: d.nombre, tipo: r.tipo}] AS dependientes""",
    "creditos_asignatura": """MATCH (a:Asignatura {codigo: $codigo}) RETURN a.nombre AS nombre, a.creditos AS creditos""",
    "creditos_plan": """MATCH (:PlanDeEstudio {codigo: 'LISC-2025'})<-[:PERTENECE_A]-(a:Asignatura)
        RETURN sum(a.creditos) AS total, count(a) AS asignaturas""",
}
# Cadena completa (CQ3 y CQ5, Hito 2 sección 6.1: recorrido hacia atrás en REQUIERE). Solo sigue prerrequisitos
# obligatorios ('previo'); la marca S (posible correquisito) y los requisitos de año se informan aparte.
PLANTILLAS["prerrequisitos_cadena"] = """MATCH p = (a:Asignatura {codigo: $codigo})-[:REQUIERE*1..]->(b:Asignatura)
        WHERE ALL(r IN relationships(p) WHERE r.tipo = 'previo')
        WITH b, min(length(p)) AS nivel
        RETURN b.codigo AS codigo, b.nombre AS nombre, nivel
        ORDER BY nivel, b.nombre"""
PLANTILLAS["dependientes_cadena"] = """MATCH p = (d:Asignatura)-[:REQUIERE*1..]->(a:Asignatura {codigo: $codigo})
        WHERE ALL(r IN relationships(p) WHERE r.tipo = 'previo')
        WITH d, min(length(p)) AS nivel
        RETURN d.codigo AS codigo, d.nombre AS nombre, nivel
        ORDER BY nivel, d.nombre"""
# Pagos y solicitud de servicios (páginas de utp.ac.pa cargadas desde data/csv/tramites.csv)
PLANTILLAS["tramites_catalogo"] = """MATCH (t:Tramite)
        RETURN t.codigo AS codigo, t.nombre AS nombre, t.claves AS claves, t.prioridad AS prioridad
        ORDER BY t.codigo"""
PLANTILLAS["tramite"] = """MATCH (t:Tramite {codigo: $codigo})
        RETURN t.nombre AS nombre, t.aplica_a AS aplica_a, t.metodos AS metodos, t.pasos AS pasos,
               t.fuente AS fuente, t.actualizado AS actualizado, t.consultado AS consultado"""
PLANTILLAS["puedo_inscribir"] = PLANTILLAS["prerrequisitos"]
NECESITA_ASIGNATURA = {"semestre_materia", "prerrequisitos", "puedo_inscribir", "dependientes"}
FUENTE = "Plan de estudio LISC vigente desde el I semestre 2025 (Secretaría General UTP)"

CATALOGO = run("MATCH (a:Asignatura) RETURN a.codigo AS codigo, a.nombre AS nombre, a.alias AS alias")
MODELO = nlp.entrenar_clasificador(CATALOGO)
NOMBRES = {a["codigo"]: a["nombre"] for a in CATALOGO}
PALABRAS_NOMBRE = {w for a in CATALOGO for w in nlp.normalize(a["nombre"] + " " + " ".join(a["alias"] or [])).split()}
TRAMITES = run(PLANTILLAS["tramites_catalogo"])  # vacío si el grafo se cargó antes de existir tramites.csv
MSG_MONTO = ("No tengo esa información: las páginas de pago de la UTP que usa este chatbot no publican montos, fechas "
             "límite ni horarios (remiten a un PDF de costos de 2017, que puede estar desactualizado). Consulta "
             "https://utp.ac.pa/procedimientos-de-solicitud-y-pago o a Secretaría General. Sí puedo explicarte cómo "
             "pagar la matrícula o solicitar un servicio.")


def _semestre(r):
    return f"{r['anio']} año" + (f", {'verano' if r['semestre'] == 'Verano' else r['semestre'] + ' semestre'}"
                                 if r["semestre"] else "")


def _lista(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def _condiciones(fila):
    """Reglas R1/R2/R4 + avance + marca S sobre los requisitos de una asignatura."""
    previos = [f"{r['nombre']} ({r['codigo']})" for r in fila["requiere"] if r["tipo"] == "previo"]
    simult = [f"{r['nombre']} ({r['codigo']})" for r in fila["requiere"] if r["tipo"] == "S"]
    partes, reglas = [], []
    if previos:
        partes.append("aprobar " + _lista(previos))
    if simult:
        partes.append(_lista(simult) + " (marcada con 'S' en el plan: normalmente indica que puede cursarse "
                      "simultáneamente; confírmalo en Secretaría Académica)")
        reglas.append("RS")
    if fila["avance"]:
        partes.append(_lista([a.lower() for a in fila["avance"]]))
        reglas.append("RA")
    n = len(fila["requiere"]) + len(fila["avance"])
    reglas.insert(0, "R4" if n == 0 else "R1" if n == 1 else "R2")
    return partes, reglas


def _simple(t0, tipo, respuesta, regla, intencion, why, p=1.0, objetivo=None, **extra):
    """Respuesta que no consulta el grafo (comandos de memoria, declaraciones, aclaraciones pendientes)."""
    out = {"intencion": intencion, "p": round(p, 3), "entidades": [], "objetivo": objetivo, "filtro": {},
           "regla": regla, "how": None, "tipo": tipo, "respuesta": respuesta, "why": why,
           "latencia_ms": {"nlp": 0.0, "cypher": 0.0, "total": round((time.perf_counter() - t0) * 1000, 1)}}
    out.update(extra)
    return out


def _nombres(codigos):
    return _lista([f"{NOMBRES[c]} ({c})" for c in codigos])


def _opciones_texto(miembros):
    return _lista([f"{m['nombre']} ({m['codigo']})" for m in miembros])


def _comando(cmd, memoria, t0):
    """Comandos de memoria: 'qué llevo declarado' y 'olvida lo aprobado'."""
    if cmd == "olvidar":
        memoria.clear()
        return _simple(t0, "respuesta", "Listo, borré lo que tenía anotado en esta conversación (materias aprobadas "
                       "y última materia consultada).", "MEM", "memoria", "Comando de memoria: olvidar.")
    ap = memoria.get("aprobadas", [])
    txt = ("Tienes declaradas como aprobadas: " + _nombres(ap) + ". Solo lo sé por lo que me dijiste en esta "
           "conversación; no lo verifico con tu historial.") if ap else (
        "Todavía no me has dicho qué materias aprobaste. Puedes escribir, por ejemplo, «ya aprobé Cálculo I».")
    return _simple(t0, "respuesta", txt, "MEM", "memoria", "Comando de memoria: ver materias declaradas.",
                   aprobadas=sorted(ap))


def _declaracion(texto, fuertes, memoria, t0):
    """Mensaje que solo informa materias aprobadas o no aprobadas: se actualiza la memoria de trabajo."""
    aprob, negadas = nlp.declaraciones(texto, fuertes)
    ca, cn = {e["codigo"] for e in aprob}, {e["codigo"] for e in negadas}
    previas = set(memoria.get("aprobadas", []))
    memoria["aprobadas"] = sorted((previas | ca) - cn)
    partes = []
    if ca - cn:
        partes.append("Anotado: aprobaste " + _nombres(sorted(ca - cn)) + ".")
    if cn:
        quitadas = cn & previas
        partes.append("Entendido, " + (("quité de tu lista " + _nombres(sorted(quitadas)) + ".") if quitadas else
                                       "no cuento " + _nombres(sorted(cn)) + " como aprobada" +
                                       ("s." if len(cn) > 1 else ".")))
    partes.append("Lo uso para tus preguntas de inscripción; solo vive en esta conversación y no lo verifico.")
    return _simple(t0, "respuesta", " ".join(partes), "MEM", "declaracion",
                   f"Declaración de materias; aprobadas: {sorted(ca - cn) or 'ninguna'}, negadas: {sorted(cn) or 'ninguna'}.",
                   entidades=[e["codigo"] for e in fuertes], aprobadas=memoria["aprobadas"])


def _tramite(texto, forzar, out, fin, aclarar):
    """Intención 'tramites': cómo pagar o solicitar un servicio, según las páginas de utp.ac.pa (Hito 2: nodo Tramite).
    Montos, fechas límite y horarios no están en esas páginas: se responde 'no tengo esa información' (R5)."""
    if not TRAMITES:
        return fin("sin_informacion", "Los datos de pagos y trámites no están cargados en el grafo "
                   "(ejecuta python -m scripts.load_graph).", "R5")
    if nlp.pide_monto_o_fecha(texto):
        return fin("sin_informacion", MSG_MONTO, "R5")
    cands = [forzar["objetivo"]] if forzar else nlp.extraer_tramite(texto, TRAMITES)
    if len(cands) != 1:
        opciones = cands if len(cands) > 1 else TRAMITES
        return aclarar("tramite", "¿Sobre qué trámite preguntas? " + "; ".join(c["nombre"] for c in opciones) + ".",
                       opciones)
    params = {"codigo": cands[0]["codigo"]}
    tc = time.perf_counter()
    filas = run(PLANTILLAS["tramite"], **params)
    out["_t_cypher"] = round((time.perf_counter() - tc) * 1000, 1)
    out["how"] = {"cypher": " ".join(PLANTILLAS["tramite"].split()), "parametros": params, "registros": filas}
    out["objetivo"] = params["codigo"]
    if not filas:
        return fin("sin_informacion", "No encontré información sobre ese trámite.", "R5")
    t = filas[0]
    pago = (f"Cómo pagar: {t['metodos'][0]}." if len(t["metodos"]) == 1
            else "Cómo pagar (cualquiera de estos):\n" + "\n".join(f"- {m}" for m in t["metodos"]))
    txt = f"{t['nombre']}. Aplica a: {t['aplica_a']}.\n{pago}"
    if t["pasos"]:
        txt += "\nPasos:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(t["pasos"], 1))
    txt += ("\nNo tengo montos ni fechas límite: esa página no los publica.\n"
            f"Fuente: {t['fuente']} (página actualizada el {t['actualizado']}; consultada el {t['consultado']}).")
    return fin("respuesta", txt, "T1")


def responder(texto, memoria=None):
    """Devuelve dict con: respuesta, tipo (respuesta|aclaracion|sin_informacion|rechazo), intencion, p,
    entidades, regla, why, how, latencia_ms y, según el caso, opciones (aclaración con botones), aprobadas y
    veredicto. `memoria` es la memoria de trabajo de la sesión (dict)."""
    memoria = memoria if memoria is not None else {}
    t0 = time.perf_counter()
    pend = memoria.pop("pendiente", None)
    corregida = False
    texto = nlp.corregir_clave(nlp.quitar_saludo(texto), PALABRAS_NOMBRE)

    cmd = dialogo.comando_memoria(texto)
    if cmd:
        return _comando(cmd, memoria, t0)

    # Receive: si el chatbot había pedido una aclaración, este mensaje puede ser la respuesta (Hito 2, sección 5)
    forzar = None
    if pend:
        res = dialogo.resolver_pendiente(texto, pend, CATALOGO)
        if res and res[0] == "objetivo":
            forzar = {**pend, "objetivo": res[1]}
            texto = pend["texto"]
        elif res:
            memoria["pendiente"] = res[2]
            return _simple(t0, "aclaracion", res[1], "R5", pend["intencion"], p=pend["p"],
                           why="Aclaración pendiente: la respuesta no identificó la materia.",
                           opciones=res[2]["opciones"])

    ents = nlp.extraer_asignaturas(texto, CATALOGO)
    fuertes = [e for e in ents if e["score"] >= nlp.FUERTE]
    if not forzar and nlp.es_declaracion(texto, fuertes):
        return _declaracion(texto, fuertes, memoria, t0)

    if forzar:
        intencion, p = forzar["intencion"], forzar["p"]
    else:
        intencion, p = nlp.clasificar(MODELO, texto, CATALOGO)
        if intencion == "prerrequisitos" and nlp.pide_dependientes(texto):
            intencion, corregida = "dependientes", True  # "¿de qué es requisito X?" no es "¿qué requisitos tiene X?"
        elif intencion == "dependientes" and nlp.pide_prerrequisitos(texto):
            intencion, corregida = "prerrequisitos", True
    filtro = nlp.extraer_filtro(texto)
    objetivo, ambiguo = None, None  # asignatura sobre la que se pregunta; en puedo_inscribir, la que va tras el verbo
    if forzar:
        objetivo = forzar["objetivo"]
    elif fuertes and intencion != "plan_materias":
        m = re.search(r"\b(inscribir|llevar|ver|meter|tomar|cursar|matricular|habilitado)\b", nlp.normalize(texto))
        despues = [e for e in fuertes if intencion == "puedo_inscribir" and m and e["inicio"] > m.start()]
        if intencion == "puedo_inscribir" and not despues:
            # Sin materia reconocida tras el verbo: usar otra mención como objetivo respondería sobre la materia
            # equivocada ("¿puedo ver Métdoos Numéricos si aprobé Ecuaciones?" no debe responder sobre Ecuaciones).
            dudosa_despues = m and any(e["score"] < nlp.FUERTE and e["inicio"] > m.start() for e in ents)
            if dudosa_despues or (m and nlp.mencion_desconocida(texto, CATALOGO)):
                pass  # objetivo None: se pide confirmar o se informa que no existe
            elif len(fuertes) >= 2:
                ambiguo = fuertes  # no hay verbo que indique cuál se quiere inscribir
            else:
                objetivo = fuertes[0]
        else:
            objetivo = (despues or fuertes)[0]
    elif intencion in NECESITA_ASIGNATURA and memoria.get("ultima"):
        objetivo = memoria["ultima"]  # Beta, memoria multi-turno: "¿y en qué semestre se ve?"
    t_nlp = time.perf_counter()

    out = {"intencion": intencion, "p": round(p, 3), "entidades": [e["codigo"] for e in fuertes],
           "objetivo": objetivo and objetivo["codigo"], "filtro": filtro, "regla": None, "how": None}
    plantilla, params = None, {}

    def fin(tipo, respuesta, regla=None, **extra):
        t_fin = time.perf_counter()
        out.update(tipo=tipo, respuesta=respuesta, regla=regla or out["regla"], **extra)
        out["why"] = (f"Intención '{intencion}' con P={p:.2f}; entidades: "
                      f"{[e['nombre'] for e in fuertes] or 'ninguna'}; plantilla: {plantilla or 'ninguna'}"
                      + (f"; regla: {out['regla']}" if out["regla"] else "")
                      + ("; aclaración resuelta por el estudiante" if forzar else "")
                      + ("; dirección de la relación corregida por patrón («requisito de» / «requisitos que tiene»)" if corregida else ""))
        out["latencia_ms"] = {"nlp": round((t_nlp - t0) * 1000, 1),
                              "cypher": out.pop("_t_cypher", 0.0),
                              "total": round((t_fin - t0) * 1000, 1)}
        return out

    def aclarar(tipo_pend, mensaje, candidatos=(), tipo="aclaracion", regla="R5"):
        pd = dialogo.nueva_pendiente(tipo_pend, intencion, texto, p, candidatos)
        memoria["pendiente"] = pd
        return fin(tipo, mensaje, regla, opciones=pd["opciones"])

    if p < nlp.UMBRAL_P:
        return fin("aclaracion", "No estoy seguro de haber entendido. ¿Puedes reformular la pregunta? "
                   "Puedo ayudarte con materias del plan, semestres, prerrequisitos, inscripción y créditos.")
    if intencion in ("fuera_alcance", "fuera_dominio"):
        msg = ("Por ahora solo respondo sobre el plan de estudios de la Lic. en Ingeniería de Sistemas y "
               "Computación (materias, semestres, prerrequisitos y créditos) y sobre cómo pagar la matrícula o "
               "solicitar servicios.")
        if intencion == "fuera_alcance":
            msg = "Ese trámite (retiro, inclusión, becas, graduación u otros) aún no está cubierto. " + msg
        return fin("rechazo", msg)

    if intencion == "tramites":
        if not forzar and not nlp.habla_de_pagos(texto):  # parece trámite por la forma de la frase, no por el tema
            return fin("rechazo", "Por ahora solo respondo sobre el plan de estudios de la Lic. en Ingeniería de "
                       "Sistemas y Computación (materias, semestres, prerrequisitos y créditos) y sobre cómo pagar "
                       "la matrícula o solicitar servicios de Secretaría General.")
        return _tramite(texto, forzar, out, fin, aclarar)

    if ambiguo and not forzar:
        return aclarar("elegir", "¿Cuál de estas materias quieres inscribir? " + _opciones_texto(ambiguo) + ".", ambiguo)

    if intencion in NECESITA_ASIGNATURA and objetivo is None:
        # R5 refinada: no basta con "no entendí"; se distingue entre materia inexistente, ambigua y dudosa
        fams = nlp.extraer_familias(texto, CATALOGO, fuertes)
        inexistentes = [f for f in fams if not f["existe"]]
        ambiguas = [f for f in fams if f["existe"]]
        dudosas = [e for e in ents if e["score"] < nlp.FUERTE]
        if inexistentes:
            f = inexistentes[0]
            return fin("sin_informacion", f"No encontré «{f['nombre']} {f['numeral'].upper()}» en el plan de "
                       f"estudios. Las materias de esa serie son: {_opciones_texto(f['miembros'])}.", "R5",
                       opciones=[{k: m[k] for k in ("codigo", "nombre")} for m in f["miembros"]])
        if ambiguas:
            f = ambiguas[0]
            return aclarar("elegir", f"«{f['nombre']}» tiene varias materias en el plan: "
                           f"{_opciones_texto(f['miembros'])}. ¿Cuál te interesa?", f["miembros"])
        if dudosas:
            d = dudosas[0]
            return aclarar("confirmar", f"¿Te refieres a {d['nombre']} ({d['codigo']})?", [d])
        desconocida = nlp.mencion_desconocida(texto, CATALOGO)
        if desconocida and (cercana := nlp.parecida(desconocida, CATALOGO)):
            return aclarar("confirmar", f"No encontré «{desconocida}», ¿te refieres a {cercana['nombre']} "
                           f"({cercana['codigo']})?", [cercana])
        if desconocida:
            return fin("sin_informacion", f"No encontré «{desconocida}» en el plan de estudios de la Lic. en "
                       "Ingeniería de Sistemas y Computación. Revisa el nombre o escribe el código de la materia.",
                       "R5")
        return aclarar("falta_asignatura", "¿Sobre qué asignatura preguntas? Puedes escribir su nombre o su código.")

    cadena = intencion in ("prerrequisitos", "dependientes") and nlp.pide_cadena(texto)
    if intencion == "creditos":
        plantilla = "creditos_asignatura" if objetivo else "creditos_plan"
    else:
        plantilla = intencion + "_cadena" if cadena else intencion
    if objetivo:
        params["codigo"] = objetivo["codigo"]
        memoria["ultima"] = objetivo
    if intencion == "plan_materias":
        params = {"anio": filtro.get("anio"), "sem": filtro.get("sem")}

    tc = time.perf_counter()
    if cadena:
        # la cadena necesita también la consulta directa (nombre, marca S y requisitos de año)
        directa = "prerrequisitos" if intencion == "prerrequisitos" else "dependientes"
        filas = run(PLANTILLAS[directa], **params)
        nivel = run(PLANTILLAS[plantilla], **params)
        out["how"] = {"cypher": " ".join(PLANTILLAS[directa].split()), "parametros": params, "registros": filas,
                      "cadena": {"cypher": " ".join(PLANTILLAS[plantilla].split()), "registros": nivel}}
    else:
        filas = run(PLANTILLAS[plantilla], **params)
        out["how"] = {"cypher": " ".join(PLANTILLAS[plantilla].split()), "parametros": params, "registros": filas}
    out["_t_cypher"] = round((time.perf_counter() - tc) * 1000, 1)
    if not filas:
        return fin("sin_informacion", "No encontré información sobre eso en el plan de estudios.", "R5")
    f = filas[0]

    if intencion == "plan_materias":
        titulo = " ".join(x for x in [f"{filtro['anio']} año" if "anio" in filtro else "",
                                       f"semestre {filtro['sem']}" if "sem" in filtro else ""] if x)
        cuerpo = "\n".join(f"- {r['codigo']} {r['nombre']} ({_semestre(r)})" for r in filas)
        return fin("respuesta", f"Materias del plan{' (' + titulo + ')' if titulo else ''}: {len(filas)}\n{cuerpo}"
                   f"\nFuente: {FUENTE}.", "CQ1")
    if intencion == "semestre_materia":
        return fin("respuesta", f"{f['nombre']} se ve en {_semestre(f)} del plan. Fuente: {FUENTE}.", "CQ2")
    if plantilla == "creditos_plan":
        return fin("respuesta", f"El plan tiene {f['total']} créditos en {f['asignaturas']} asignaturas. "
                   f"Fuente: {FUENTE}.", "CQ10")
    if plantilla == "creditos_asignatura":
        return fin("respuesta", f"{f['nombre']} tiene {f['creditos']} créditos. Fuente: {FUENTE}.", "CQ10")
    if intencion == "dependientes":
        deps = [f"{d['nombre']} ({d['codigo']})" for d in f["dependientes"]]
        if not deps:
            return fin("respuesta", f"Según el plan, {f['nombre']} no es prerrequisito de ninguna asignatura. "
                       f"Fuente: {FUENTE}.", "CQ5")
        txt = f"{f['nombre']} es prerrequisito de: {_lista(deps)}."
        if cadena:
            txt += "\n" + _texto_niveles(out["how"]["cadena"]["registros"],
                                         "Materias que se habilitan en cadena, por niveles (solo prerrequisitos obligatorios)")
        return fin("respuesta", txt + ("\n" if cadena else " ") + f"Fuente: {FUENTE}.", "CQ5" + ("+CAD" if cadena else ""))

    partes, reglas = _condiciones(f)
    if intencion == "prerrequisitos":
        if not partes:
            return fin("respuesta", f"El plan oficial no establece prerrequisitos para {f['nombre']}. "
                       f"Fuente: {FUENTE}.", "+".join(reglas))
        extra = " Deben cumplirse todos." if reglas[0] == "R2" else ""
        txt = f"Para cursar {f['nombre']} se requiere: {'; '.join(partes)}.{extra}"
        if cadena:
            niveles = out["how"]["cadena"]["registros"]
            txt += "\n" + (_texto_niveles(niveles, "Cadena completa de materias previas, por niveles (solo "
                           "prerrequisitos obligatorios; las marcas S y los requisitos de año se informan arriba)")
                           if niveles else "No hay materias previas obligatorias más atrás en la cadena.")
            reglas.append("CAD")
        return fin("respuesta", txt + ("\n" if cadena else " ") + f"Fuente: {FUENTE}.", "+".join(reglas))

    # puedo_inscribir (R6): SI A REQUIERE B Y B no está aprobada ENTONCES no puede inscribir A
    aprob, negadas = nlp.declaraciones(texto, fuertes, objetivo)
    cn = {e["codigo"] for e in negadas}
    previas = set(memoria.get("aprobadas", []))
    aprobadas = ({e["codigo"] for e in aprob} | previas) - cn
    memoria["aprobadas"] = out["aprobadas"] = sorted(aprobadas)
    faltan = [r for r in f["requiere"] if r["tipo"] == "previo" and r["codigo"] not in aprobadas]
    faltan_s = [r for r in f["requiere"] if r["tipo"] == "S" and r["codigo"] not in aprobadas]
    reglas.append("R6")
    base = f"Según lo que indicas y el plan oficial, "
    if faltan:
        out["veredicto"] = "no"
        txt = (base + f"no puedes inscribir {f['nombre']}: te falta aprobar "
               + _lista([f"{r['nombre']} ({r['codigo']})" for r in faltan]) + ".")
    elif faltan_s or f["avance"]:
        out["veredicto"] = "depende"
        conds = [f"{r['nombre']} ({r['codigo']}), marcada 'S' (posible correquisito)" for r in faltan_s]
        conds += [a.lower() for a in f["avance"]]
        txt = base + f"para inscribir {f['nombre']} depende de: {_lista(conds)}. Confírmalo en Secretaría Académica."
    else:
        out["veredicto"] = "si"
        txt = base + f"cumples los prerrequisitos de {f['nombre']}."
    corregidas = cn & set(previas)
    if corregidas:
        txt += f" (Quité {_nombres(sorted(corregidas))} de tus aprobadas porque dijiste que no la aprobaste.)"
    return fin("respuesta", txt + f" Fuente: {FUENTE}.", "+".join(reglas))


def _texto_niveles(filas, titulo):
    """Agrupa [{codigo, nombre, nivel}] por nivel: 'Nivel 1: A (0001), B (0002)'."""
    por_nivel = {}
    for r in filas:
        por_nivel.setdefault(r["nivel"], []).append(f"{r['nombre']} ({r['codigo']})")
    return f"{titulo}:\n" + "\n".join(f"- Nivel {n}: {_lista(v)}" for n, v in sorted(por_nivel.items()))
