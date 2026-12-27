"""Analiza logs de texto y JSONL sin conexiones externas."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from bosque import puntuar
from informe import generar_html

NIVELES = ("CRITICO", "ERROR", "AVISO", "INFO", "DEBUG", "OTRO")
MINIMO = 20
UMBRAL = 0.60
ALIAS = {
    "CRITICO": "critical crit crítico critico fatal panic emerg alert",
    "ERROR": "error err severe",
    "AVISO": "warning warn aviso advertencia",
    "INFO": "info information notice",
    "DEBUG": "debug trace",
}
NIVEL = {alias: nivel for nivel, valores in ALIAS.items() for alias in valores.split()}
ETIQUETA = re.compile(r"\b(" + "|".join(NIVEL) + r")\b", re.IGNORECASE)
FECHA = re.compile(
    r"^(?:\[?\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?"
    r"(?:Z|[+-]\d\d:?\d\d)?\]?|[a-zA-Z]{3}\s+\d{1,2} \d\d:\d\d:\d\d)\s*"
)
HTTP = re.compile(r'"(?:[A-Z]+) [^"]+ HTTP/[\d.]+"\s+([1-5]\d\d)\b')
CREDENCIAL = re.compile(
    r"""(?ix)(\b(?:password|passwd|pwd|contraseña|secret|api[_-]?key|access[_-]?token|
    refresh[_-]?token|token|authorization|cookie|session[_-]?id)\b["']?\s*[:=]\s*)"""
    r"""(?:(?:bearer|basic)\s+)?(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;&]+)"""
)
VARIABLE = re.compile(
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b"
    r"|\b(?:0x)?[a-f0-9]{12,}\b|\d+(?:\.\d+)?",
    re.IGNORECASE,
)


def proteger(texto):
    texto = re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", " ", texto)
    texto = re.sub(r"(?i)(\bcookie:\s*).*", r"\1[OCULTO]", texto)
    return CREDENCIAL.sub(r"\1[OCULTO]", texto)


def leer_evento(linea):
    texto = FECHA.sub("", linea)
    nivel = codigo = None
    if texto.startswith("{"):
        try:
            datos = json.loads(texto)
        except (ValueError, RecursionError):
            datos = {}
        nivel = NIVEL.get(str(datos.get("level") or datos.get("severity")).lower())
        codigo = str(datos.get("status") or datos.get("status_code") or "")
        mensaje = datos.get("message") or datos.get("msg")
        if isinstance(mensaje, str):
            texto = mensaje

    acceso = HTTP.search(texto)
    if acceso:
        codigo = acceso[1]
    if re.fullmatch(r"[1-5]\d\d", codigo or ""):
        nivel_http = {"5": "ERROR", "4": "AVISO"}.get(codigo[0], "INFO")
        if not nivel or NIVELES.index(nivel_http) < NIVELES.index(nivel):
            nivel = nivel_http
        texto = f"HTTP {codigo} · {texto}"
    else:
        codigo = ""

    etiqueta = ETIQUETA.search(texto)
    if not nivel and etiqueta:
        nivel = NIVEL.get(etiqueta[1].lower())
    if not nivel:
        if re.search(
            r"\b(?:exception|traceback|failed|fallo|denied|timeout)\b",
            texto,
            re.IGNORECASE,
        ):
            nivel = "ERROR"
        else:
            nivel = "OTRO"

    muestra = " ".join(proteger(texto).split())
    patron = VARIABLE.sub("#", muestra.lower())
    return (nivel, codigo, patron), muestra


def detectar(grupos):
    """Compara la frecuencia y la estructura del texto de cada patrón."""
    frecuencias = [grupo["cantidad"] for grupo in grupos.values()]
    vectores = []
    for (_, _, patron), cantidad in zip(grupos, frecuencias):
        vectores.append(
            (
                cantidad,
                len(patron),
                len(patron.split()),
                patron.count("#"),
                sum(c in "/:=[]{}@" for c in patron),
            )
        )
    for grupo, valor in zip(grupos.values(), puntuar(vectores, frecuencias)):
        grupo["puntuacion"] = round(valor, 4)
        grupo["atipico"] = grupo["puntuacion"] >= UMBRAL


def prioridad(evento):
    orden = {"CRITICO": 0, "ERROR": 1, "AVISO": 3}
    posicion = orden.get(evento["nivel"], 4)
    if evento["atipico"]:
        posicion = min(posicion, 2)
    return posicion, -(evento["puntuacion"] or 0), -evento["cantidad"]


def analizar(lineas):
    grupos = {}
    niveles = Counter()
    for numero, linea in enumerate(lineas, 1):
        linea = linea.strip()
        if not linea:
            continue
        clave, muestra = leer_evento(linea)
        nivel = clave[0]
        niveles[nivel] += 1
        if clave not in grupos:
            grupos[clave] = {
                "nivel": nivel,
                "ejemplo": muestra[:300],
                "primera_linea": numero,
                "cantidad": 0,
                "puntuacion": None,
                "atipico": False,
            }
        grupos[clave]["cantidad"] += 1

    total = sum(niveles.values())
    if not total:
        raise ValueError("El archivo no contiene eventos.")
    eventos = list(grupos.values())
    motivo = None
    if total < MINIMO:
        motivo = f"Se necesitan al menos {MINIMO} eventos para usar la IA."
    elif len(eventos) == 1:
        motivo = "Solo hay un patrón. Se necesitan al menos dos para comparar."
    else:
        detectar(grupos)

    eventos.sort(key=prioridad)
    return {
        "total": total,
        "niveles": {n: niveles[n] for n in NIVELES},
        "patrones": len(eventos),
        "atipicos": sum(e["cantidad"] for e in eventos if e["atipico"])
        if not motivo
        else None,
        "modelo": "Isolation Forest",
        "umbral": UMBRAL,
        "ia_omitida": motivo,
        "eventos": eventos,
    }


def mostrar(datos, top):
    print(f"{datos['total']} eventos en {datos['patrones']} patrones")
    print(" · ".join(f"{n} {v}" for n, v in datos["niveles"].items() if v))
    print(datos["ia_omitida"] or f"IA · {datos['atipicos']} eventos atípicos")
    print(f"\n{'Línea':>7}  {'Veces':>6}  {'Nivel':<7}  {'IA':>7}  Ejemplo")
    for e in datos["eventos"][:top]:
        valor = "—" if e["puntuacion"] is None else f"{e['puntuacion']:.4f}"
        marca = "*" if e["atipico"] else " "
        print(
            f"{e['primera_linea']:7}  {e['cantidad']:6}  {e['nivel']:<7}  "
            f"{valor:>6}{marca}  {e['ejemplo'][:120]}"
        )
    if datos["atipicos"]:
        print("\n* Patrón atípico. Revisa la línea indicada para conocer el contexto.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "archivo",
        type=Path,
        help="Log UTF-8 o - para leer de la entrada estándar",
    )
    parser.add_argument("--html", type=Path, help="Crear un informe interactivo")
    parser.add_argument("--json", type=Path, help="Guardar resultados en JSON")
    parser.add_argument(
        "--top", type=int, default=15, help="Patrones que se muestran en la terminal"
    )
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top debe ser mayor que cero.")
    try:
        salidas = [ruta for ruta in (args.html, args.json) if ruta]
        if len({p.resolve() for p in salidas}) != len(salidas):
            parser.error("Usa rutas distintas para HTML y JSON.")
        for ruta in salidas:
            if ruta.exists():
                parser.error(f"Ya existe {ruta}. Elige otro nombre de salida.")
        if str(args.archivo) == "-":
            datos = analizar(sys.stdin)
        else:
            with args.archivo.open(encoding="utf-8-sig", errors="replace") as entrada:
                datos = analizar(entrada)
        nombre = args.archivo.name
        mostrar(datos, args.top)
        if args.html:
            with args.html.open("x", encoding="utf-8") as salida:
                salida.write(generar_html(datos, nombre))
        if args.json:
            with args.json.open("x", encoding="utf-8") as salida:
                json.dump(datos, salida, ensure_ascii=False, indent=2)
        for ruta in salidas:
            print(f"Guardado en {ruta}")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
