"""Valida los CSV del plan sin necesitar Neo4j.

Uso: python -m scripts.validar_datos
Sale con código 1 si hay errores (sirve en integración continua). `scripts/load_graph.py` ejecuta esta misma
validación antes de borrar el grafo, así un error de transcripción no destruye un grafo que funcionaba.
"""
import sys

from app.graph.validacion import validar_archivos


def main():
    filas, (errores, avisos) = validar_archivos()
    creditos = sum(int(f["creditos"]) for f in filas if f["creditos"].isdigit())
    print(f"{len(filas)} asignaturas, {creditos} créditos")
    for a in avisos:
        print("AVISO:", a)
    for e in errores:
        print("ERROR:", e)
    print("Datos válidos." if not errores else f"{len(errores)} error(es): corrige los CSV antes de cargar.")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
