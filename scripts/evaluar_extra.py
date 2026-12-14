"""Evaluación ampliada (plan inicial, fases 4 a 6). Cada subcomando responde una pregunta del informe.

Uso: python -m scripts.evaluar_extra <subcomando>
  umbral     ¿Qué umbral de confianza P conviene? Barrido sobre dev (Hito 2, sección 8: calibrar el 0.70 inicial).
  modelos    ¿Qué clasificador de intenciones es mejor y qué tan calibrada está su P? (F1, ECE, Brier, validación cruzada)
  robustez   ¿Aguanta el sistema mayúsculas, falta de tildes, signos y faltas de ortografía? (sobre test)
  baseline   ¿Qué aporta el grafo? Compara contra una línea base solo de palabras clave (sobre test).
  confusion  Matriz de confusión y errores por componente que falló (sobre test o dev: agrega `dev`).
  kappa A B  Acuerdo entre dos etiquetadores (Cohen's kappa) sobre dos CSV con las columnas pregunta,intencion,tipo.

Nota de método: umbral y modelos se ajustan con dev; test solo se usa para reportar.
"""
import csv
import random
import re
import sys
import unicodedata

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import cohen_kappa_score, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import make_pipeline

from app.inference.engine import CATALOGO
from app.nlp import nlp
from scripts import evaluate as ev


def leer(split):
    return list(csv.DictReader(open(f"data/preguntas/{split}.csv", encoding="utf-8")))


def tabla(cabecera, filas):
    anchos = [max(len(str(x)) for x in col) for col in zip(cabecera, *filas)]
    for f in [cabecera, ["-" * a for a in anchos], *filas]:
        print("  ".join(str(x).ljust(a) for x, a in zip(f, anchos)))


# ---------------------------------------------------------------------------------------------- umbral
def cmd_umbral():
    original = nlp.UMBRAL_P
    filas = []
    try:
        for t in [x / 100 for x in range(20, 76, 5)]:
            nlp.UMBRAL_P = t
            r = ev.evaluar("dev")
            innecesarias = sum(e["esperado"]["tipo"] == "respuesta" and e["obtenido"]["tipo"] == "aclaracion"
                               for e in r["errores"])
            filas.append((t, r["tasa_exito_e2e"], r["respuestas_incorrectas"], innecesarias))
    finally:
        nlp.UMBRAL_P = original
    tabla(["umbral P", "éxito e2e (dev)", "respuestas incorrectas", "aclaraciones innecesarias"], filas)
    seguros = [f for f in filas if f[2] == 0] or filas
    mejor = max(seguros, key=lambda f: (f[1], f[0]))
    print(f"\nUmbral actual: {original}. Sugerido por dev: {mejor[0]} (máximo éxito sin respuestas incorrectas; "
          "en empate, el más alto por prudencia). Cámbialo en app/nlp/nlp.py solo si la diferencia es clara y reevalúa en test.")


# --------------------------------------------------------------------------------------------- modelos
def ece(proba, y_idx, bins=10):
    conf, pred = proba.max(1), proba.argmax(1)
    acierto = pred == y_idx
    total = 0.0
    for lo in np.linspace(0, 1, bins, endpoint=False):
        m = (conf > lo) & (conf <= lo + 1 / bins)
        if m.any():
            total += m.mean() * abs(acierto[m].mean() - conf[m].mean())
    return total


def candidatos():
    c = {
        "palabras + regresión logística (Alpha)": lambda: make_pipeline(
            TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True), LogisticRegression(max_iter=2000, C=10)),
        "caracteres + regresión logística (Beta)": lambda: make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
            LogisticRegression(max_iter=2000, C=10)),
        "caracteres + regresión logística, C=1": lambda: make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
            LogisticRegression(max_iter=2000, C=1)),
        "caracteres + Naive Bayes": lambda: make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True), ComplementNB(alpha=0.3)),
    }
    try:  # opcional: necesita `pip install sentence-transformers` y descargar el modelo (internet)
        from sentence_transformers import SentenceTransformer
        from sklearn.preprocessing import FunctionTransformer
        st = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        c["embeddings multilingües + regresión logística"] = lambda: make_pipeline(
            FunctionTransformer(lambda xs: st.encode(list(xs))), LogisticRegression(max_iter=2000, C=10))
    except Exception as e:  # noqa: BLE001
        print(f"(embeddings omitidos: {type(e).__name__}; instala sentence-transformers para incluirlos)\n")
    return c


def cmd_modelos():
    enm = lambda filas: [nlp.enmascarar(f["pregunta"], CATALOGO) for f in filas]  # noqa: E731
    train, dev, test = leer("train"), leer("dev"), leer("test")
    Xtr, ytr = enm(train), [f["intencion"] for f in train]
    conjuntos = {"dev": (enm(dev), [f["intencion"] for f in dev]), "test": (enm(test), [f["intencion"] for f in test])}
    filas = []
    for nombre, fabrica in candidatos().items():
        cv = cross_val_predict(fabrica(), Xtr, ytr, cv=StratifiedKFold(3, shuffle=True, random_state=0))
        modelo = fabrica().fit(Xtr, ytr)
        fila = [nombre, round(f1_score(ytr, cv, average="macro"), 3)]
        for X, y in conjuntos.values():
            proba = modelo.predict_proba(X)
            idx = [list(modelo.classes_).index(v) if v in modelo.classes_ else -1 for v in y]
            pred = modelo.classes_[proba.argmax(1)]
            onehot = np.zeros_like(proba)
            for i, j in enumerate(idx):
                if j >= 0:
                    onehot[i, j] = 1
            fila += [round(f1_score(y, pred, average="macro"), 3), round(ece(proba, np.array(idx)), 3),
                     round(float(((proba - onehot) ** 2).sum(1).mean()), 3)]
        filas.append(fila)
    tabla(["modelo", "F1 macro CV(train)", "F1 dev", "ECE dev", "Brier dev", "F1 test", "ECE test", "Brier test"], filas)
    print("\nECE y Brier miden calibración: cuanto más bajos, más se parece P a la probabilidad real de acertar "
          "(el umbral de aclaración depende de eso).")


# ------------------------------------------------------------------------------------------- robustez
def sin_tildes(t):
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).replace("¿", "").replace("?", "")


def con_falta(t, rng):
    """Intercambia dos letras contiguas en una palabra de 6+ letras (error de tecleo típico)."""
    palabras = [m for m in re.finditer(r"[A-Za-záéíóúñ]{6,}", t)]
    if not palabras:
        return t
    m = rng.choice(palabras)
    i = rng.randrange(1, len(m.group()) - 2)
    w = m.group()
    return t[:m.start()] + w[:i] + w[i + 1] + w[i] + w[i + 2:] + t[m.end():]


def cmd_robustez():
    base = leer("test")
    rng = random.Random(7)
    variantes = {"original": lambda t: t, "MAYÚSCULAS": str.upper, "minúsculas": str.lower,
                 "sin tildes ni signos": sin_tildes, "una falta de tecleo": lambda t: con_falta(t, rng),
                 "con saludo": lambda t: "hola, buenas tardes. " + t}
    filas = []
    for nombre, f in variantes.items():
        r = ev.evaluar_filas([{**x, "pregunta": f(x["pregunta"])} for x in base], "test")
        filas.append((nombre, r["tasa_exito_e2e"], r["respuestas_incorrectas"],
                      round(r["intenciones"]["macro avg"]["f1-score"], 3)))
    tabla(["variante del texto", "éxito e2e", "respuestas incorrectas", "F1 macro"], filas)
    print("\nLas respuestas incorrectas importan más que la caída del éxito: aclarar es un fallo seguro, responder mal no.")


# -------------------------------------------------------------------------------------------- baseline
PALABRAS = [("fuera_alcance", ["beca", "retiro", "inclusion", "graduacion", "graduar"]),
            ("tramites", ["pagar", "pago", "pagan", "certificado", "diploma", "historial", "constancia", "cuesta"]),
            ("creditos", ["credito"]), ("puedo_inscribir", ["puedo", "me dejan", "se puede inscribir"]),
            ("dependientes", ["de que es", "que materias abre", "habilita", "dependen", "requieren"]),
            ("prerrequisitos", ["prerrequisito", "requisito", "necesito", "debo aprobar", "pide"]),
            ("semestre_materia", ["semestre", "que ano", "cuando"]),
            ("plan_materias", ["materias", "asignaturas", "pensum"])]


def baseline(pregunta):
    """Línea base: intención por palabra clave y materia por coincidencia exacta del nombre o código (sin alias,
    sin coincidencia difusa, sin grafo, sin memoria). Es lo que se haría con una búsqueda de texto."""
    q = nlp.normalize(pregunta)
    intencion = next((i for i, ks in PALABRAS if any(k in q for k in ks)), "fuera_dominio")
    ents = [a["codigo"] for a in CATALOGO if re.search(rf"\b{a['codigo']}\b", q) or
            re.search(rf"\b{re.escape(nlp.normalize(re.sub(r'[(].*?[)]', '', a['nombre'])))}\b", q)]
    necesita = intencion in ("semestre_materia", "prerrequisitos", "puedo_inscribir", "dependientes")
    if intencion.startswith("fuera"):
        tipo = "rechazo"
    elif necesita and not ents:
        tipo = "aclaracion"
    else:
        tipo = "respuesta"
    return intencion, tipo, ents


def cmd_baseline():
    filas_csv = leer("test")
    sistema = ev.evaluar("test")
    obt = {c["pregunta"]: c["obtenido"] for c in sistema["errores"]}
    b = [baseline(f["pregunta"]) for f in filas_csv]
    y = [f["intencion"] for f in filas_csv]
    sys_pred = []
    for f in filas_csv:  # el sistema acierta lo que no está en la lista de errores
        o = obt.get(f["pregunta"])
        sys_pred.append(o["intencion"] if o else f["intencion"])
    ent_esp = [(f, b_) for f, b_ in zip(filas_csv, b) if f["tipo"] == "respuesta" and re.fullmatch(r"\d{4}", f["entidades"] or "x")]
    ent_base = sum(e[1][2][:1] == [e[0]["entidades"]] for e in ent_esp) / len(ent_esp)
    tipo_base = sum(bb[1] == f["tipo"] for f, bb in zip(filas_csv, b)) / len(b)
    tabla(["métrica (test)", "línea base (palabras clave)", "chatbot (NLP + grafo + reglas)"], [
        ("F1 macro de intención", round(f1_score(y, [x[0] for x in b], average="macro"), 3),
         round(f1_score(y, sys_pred, average="macro"), 3)),
        ("tipo de salida correcto", round(tipo_base, 3), "ver 'éxito e2e'"),
        ("materia identificada (códigos)", round(ent_base, 3), sistema["exactitud_entidades"]),
        ("éxito de extremo a extremo", "no aplica: no verifica veredictos ni responde desde un grafo",
         sistema["tasa_exito_e2e"])])


# ------------------------------------------------------------------------------------------ confusión
def cmd_confusion(split="test"):
    r = ev.evaluar(split)
    et, m = r["matriz_confusion"]["etiquetas"], r["matriz_confusion"]["filas_real_columnas_predicho"]
    print(f"Matriz de confusión ({split}); filas = real, columnas = predicho\n")
    tabla(["real \\ predicho"] + [e[:10] for e in et], [[e] + fila for e, fila in zip(et, m)])
    print("\nErrores por componente que falló:", r["errores_por_origen"] or "ninguno")
    for e in r["errores"]:
        print(f"  [{e['origen']}] {e['pregunta']}")


# ---------------------------------------------------------------------------------------------- kappa
def cmd_kappa(a, b):
    A = {f["pregunta"]: f for f in csv.DictReader(open(a, encoding="utf-8"))}
    B = {f["pregunta"]: f for f in csv.DictReader(open(b, encoding="utf-8"))}
    comunes = sorted(set(A) & set(B))
    if len(comunes) < 10:
        sys.exit(f"Solo {len(comunes)} preguntas en común: deben ser las mismas preguntas en ambos archivos.")
    for col in ("intencion", "tipo"):
        k = cohen_kappa_score([A[q][col] for q in comunes], [B[q][col] for q in comunes])
        nivel = ("casi perfecto" if k > .8 else "sustancial" if k > .6 else "moderado" if k > .4 else "bajo")
        print(f"{col}: kappa = {k:.3f} ({nivel}, escala de Landis y Koch) sobre {len(comunes)} preguntas")
    difieren = [q for q in comunes if A[q]["intencion"] != B[q]["intencion"]]
    print(f"\n{len(difieren)} preguntas con intención distinta (revísenlas juntos y aclaren el criterio):")
    for q in difieren:
        print(f"  {q}: {A[q]['intencion']} vs {B[q]['intencion']}")


def main(args):
    if not args or args[0] not in ("umbral", "modelos", "robustez", "baseline", "confusion", "kappa"):
        sys.exit(__doc__)
    cmd = args[0]
    if cmd == "kappa":
        cmd_kappa(*args[1:3]) if len(args) >= 3 else sys.exit("Uso: kappa etiquetador_a.csv etiquetador_b.csv")
    elif cmd == "confusion":
        cmd_confusion(*args[1:2])
    else:
        {"umbral": cmd_umbral, "modelos": cmd_modelos, "robustez": cmd_robustez, "baseline": cmd_baseline}[cmd]()


if __name__ == "__main__":
    main(sys.argv[1:])
