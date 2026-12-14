"""Grafo simulado en memoria para correr pruebas y la evaluación sin Neo4j.

Lee los mismos CSV que `scripts/load_graph.py` y responde las plantillas Cypher de `app/inference/engine.py`.
Identifica cada consulta por un fragmento característico de su texto. Si cambias una plantilla, actualiza aquí
la rama correspondiente; `tests/integration/test_paridad_neo4j.py` compara este simulador con Neo4j real
(cuando está disponible) para que no se desvíe.
"""
import csv
from pathlib import Path

ORDEN_ANIO = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
ORDEN_SEM = {"": 0, "I": 1, "II": 2, "Verano": 3}


def parse_requisitos(texto):
    """Misma lectura que scripts.load_graph.parse_requisitos (se duplica a propósito: es el oráculo de la prueba)."""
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


class GrafoSimulado:
    def __init__(self, raiz="."):
        raiz = Path(raiz)
        self.filas = list(csv.DictReader(open(raiz / "data/csv/asignaturas.csv", encoding="utf-8")))
        self.alias = {}
        for x in csv.DictReader(open(raiz / "data/csv/alias.csv", encoding="utf-8")):
            self.alias.setdefault(x["codigo"], []).append(x["alias"])
        self.tramites = {}
        for t in csv.DictReader(open(raiz / "data/csv/tramites.csv", encoding="utf-8")):
            lista = lambda x: [i for i in x.split(";") if i]  # noqa: E731
            self.tramites[t["codigo"]] = {**t, "metodos": lista(t["metodos"]), "pasos": lista(t["pasos"]),
                                          "claves": lista(t["claves"]), "prioridad": int(t["prioridad"])}
        self.por = {f["codigo"]: f for f in self.filas}
        self.req = {f["codigo"]: parse_requisitos(f["requisitos"]) for f in self.filas}

    # --- recorridos ---------------------------------------------------------------------------
    def _previos(self, codigo):
        """{codigo_previo: nivel mínimo} siguiendo solo aristas 'previo' (el nivel 1 son los directos)."""
        niveles, frontera, nivel = {}, [codigo], 0
        while frontera:
            nivel += 1
            siguiente = []
            for c in frontera:
                for b, tipo in self.req[c][0]:
                    if tipo == "previo" and b not in niveles:
                        niveles[b] = nivel
                        siguiente.append(b)
            frontera = siguiente
        return niveles

    def _hay_ciclo(self):
        def visita(c, camino):
            if c in camino:
                return True
            return any(visita(b, camino | {c}) for b, _ in self.req[c][0])
        return any(visita(c, frozenset()) for c in self.por)

    # --- despacho de consultas ----------------------------------------------------------------
    def run(self, cypher, **p):
        c = " ".join(cypher.split())
        if c == "MATCH (a:Asignatura) RETURN count(a) AS n":  # /salud
            return [{"n": len(self.filas)}]
        if "(t:Tramite)" in c:  # tramites_catalogo
            return [{k: t[k] for k in ("codigo", "nombre", "claves", "prioridad")}
                    for t in sorted(self.tramites.values(), key=lambda t: t["codigo"])]
        if "(t:Tramite {codigo: $codigo})" in c:
            t = self.tramites.get(p["codigo"])
            return [{k: t[k] for k in ("nombre", "aplica_a", "metodos", "pasos", "fuente", "actualizado",
                                       "consultado")}] if t else []
        if "a.alias AS alias" in c and "RETURN a.codigo" in c:
            return [{"codigo": f["codigo"], "nombre": f["nombre"], "alias": self.alias.get(f["codigo"])}
                    for f in self.filas]
        if "PERTENECE_A" in c and "a.anio AS anio" in c:
            sel = [f for f in self.filas if (p["anio"] is None or f["anio"] == p["anio"])
                   and (p["sem"] is None or f["semestre"] == p["sem"])]
            sel.sort(key=lambda f: (ORDEN_ANIO[f["anio"]], ORDEN_SEM[f["semestre"]], f["nombre"]))
            return [{"codigo": f["codigo"], "nombre": f["nombre"], "anio": f["anio"],
                     "semestre": f["semestre"] or None} for f in sel]
        if "RETURN a.nombre AS nombre, a.anio AS anio, a.semestre AS semestre" in c:
            f = self.por.get(p["codigo"])
            return [{"nombre": f["nombre"], "anio": f["anio"], "semestre": f["semestre"] or None}] if f else []
        if "AS requiere" in c:
            f = self.por.get(p["codigo"])
            if not f:
                return []
            reqs, av = self.req[f["codigo"]]
            return [{"nombre": f["nombre"], "avance": [av] if av else [],
                     "requiere": [{"codigo": b, "nombre": self.por[b]["nombre"], "tipo": t} for b, t in reqs]}]
        if "AS dependientes" in c:
            f = self.por.get(p["codigo"])
            if not f:
                return []
            deps = [{"codigo": d["codigo"], "nombre": d["nombre"], "tipo": t}
                    for d in self.filas for b, t in self.req[d["codigo"]][0] if b == p["codigo"]]
            return [{"nombre": f["nombre"], "dependientes": deps}]
        if "RETURN b.codigo AS codigo, b.nombre AS nombre, nivel" in c:  # prerrequisitos_cadena
            niv = self._previos(p["codigo"]) if p["codigo"] in self.por else {}
            filas = [{"codigo": b, "nombre": self.por[b]["nombre"], "nivel": n} for b, n in niv.items()]
            return sorted(filas, key=lambda r: (r["nivel"], r["nombre"]))
        if "RETURN d.codigo AS codigo, d.nombre AS nombre, nivel" in c:  # dependientes_cadena
            filas = []
            for d in self.por:
                n = self._previos(d).get(p["codigo"])
                if n:
                    filas.append({"codigo": d, "nombre": self.por[d]["nombre"], "nivel": n})
            return sorted(filas, key=lambda r: (r["nivel"], r["nombre"]))
        if "a.creditos AS creditos" in c:
            f = self.por.get(p["codigo"])
            return [{"nombre": f["nombre"], "creditos": int(f["creditos"])}] if f else []
        if "sum(a.creditos)" in c:
            return [{"total": sum(int(f["creditos"]) for f in self.filas), "asignaturas": len(self.filas)}]
        # consultas de calidad del grafo (scripts/evaluate.py, Hito 2 sección 10.2)
        if "MATCH p=(a:Asignatura)-[:REQUIERE*1..]->(a)" in c:
            return [{"n": 1 if self._hay_ciclo() else 0}]
        if "a.codigo AS c, count(*) AS n WHERE n > 1" in c:
            cods = [f["codigo"] for f in self.filas]
            return [{"n": len({x for x in cods if cods.count(x) > 1})}]
        if "toLower(a.nombre) AS c" in c:
            nom = [f["nombre"].lower() for f in self.filas]
            return [{"n": len({x for x in nom if nom.count(x) > 1})}]
        if "WITH a, b, count(r) AS n WHERE n > 1" in c:
            pares = [(a, b) for a, (rs, _) in self.req.items() for b, _ in rs]
            return [{"n": len({x for x in pares if pares.count(x) > 1})}]
        raise NotImplementedError(f"El grafo simulado no conoce esta consulta: {c}")
