"""Isolation Forest unidimensional por corte, con muestreo por frecuencia."""

from bisect import bisect_right
from itertools import accumulate
from math import ceil, log2
from random import Random


def _aislar(muestra, candidatos, profundidad, limite, ajuste, distancias, azar):
    """Suma la longitud de las rutas sin guardar el árbol en memoria."""
    if not candidatos:
        return
    if profundidad < limite and len(muestra) > 1:
        columnas = list(range(len(muestra[0])))
        azar.shuffle(columnas)
        for columna in columnas:
            valores = [fila[columna] for fila in muestra]
            minimo, maximo = min(valores), max(valores)
            if minimo == maximo:
                continue
            corte = minimo + (maximo - minimo) * azar.random()
            if corte >= maximo:
                corte = minimo
            for izquierda in (True, False):
                rama = [v for v in muestra if (v[columna] <= corte) == izquierda]
                grupo = [v for v in candidatos if (v[columna] <= corte) == izquierda]
                _aislar(rama, grupo, profundidad + 1, limite, ajuste, distancias, azar)
            return

    # Si hay puntos sin separar, estimamos el recorrido que falta para aislarlos.
    longitud = profundidad + ajuste[len(muestra)]
    for vector in candidatos:
        distancias[vector] += longitud


def puntuar(vectores, frecuencias, arboles=100, semilla=42):
    """Devuelve una puntuación por patrón. Las rutas cortas indican rareza."""
    azar = Random(semilla)
    total = sum(frecuencias)
    cantidad = min(256, total)
    limite = ceil(log2(cantidad))
    # c(n) = 2 * (H_n - 1), longitud media de una búsqueda sin éxito.
    ajuste = [0.0, 0.0]
    for n in range(2, cantidad + 1):
        ajuste.append(ajuste[-1] + 2 / n)

    # Separamos una aparición de cada patrón de las repeticiones. Reservamos
    # al menos un cuarto de la muestra para esas primeras apariciones si hay
    # suficientes. Así una línea aislada no se pierde entre miles de copias.
    patrones = len(vectores)
    cuota = min(patrones, max(cantidad // 4, ceil(cantidad * patrones / total)))
    repeticiones = list(accumulate(n - 1 for n in frecuencias))
    distancias = dict.fromkeys(vectores, 0.0)
    for _ in range(arboles):
        muestra = azar.sample(vectores, cuota)
        indices = azar.sample(range(total - patrones), cantidad - cuota)
        muestra.extend(vectores[bisect_right(repeticiones, i)] for i in indices)
        _aislar(muestra, list(distancias), 0, limite, ajuste, distancias, azar)

    escala = arboles * ajuste[cantidad]
    return [2 ** (-distancias[v] / escala) for v in vectores]
