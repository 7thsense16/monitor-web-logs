"""Sigue registros nuevos de una web y alerta fuera del proceso de la aplicación."""

import argparse
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time
from collections import Counter, deque
from pathlib import Path

from alertas import Alertas
from analizador import MINIMO, detectar, leer_evento

MAX_LINEA = 8192
MAX_LOTE = 500
BLOQUE = 65536


class Monitor:
    def __init__(self, emitir, *, ia=True):
        self.emitir = emitir
        self.ia = ia
        self.errores = deque(maxlen=5)
        self.denegados = deque(maxlen=10)
        self.lote = deque(maxlen=MAX_LOTE)
        self.proxima = time.monotonic() + 60

    def recibir(self, linea, ahora):
        if not linea.strip():
            return
        (nivel, codigo, patron), _ = leer_evento(linea.strip())
        if self.ia:
            self.lote.append((nivel, codigo, patron[:256]))
        detalle = f"HTTP {codigo}" if codigo else "Registro de aplicación"
        if nivel in ("CRITICO", "ERROR"):
            self.emitir(ahora, nivel, detalle)
            self.errores.append(ahora)
            if len(self.errores) == 5 and ahora - self.errores[0] <= 60:
                self.emitir(
                    ahora, "ERRORES_REPETIDOS", "Al menos 5 errores en 60 segundos"
                )
        if codigo in ("401", "403"):
            self.denegados.append(ahora)
            if len(self.denegados) == 10 and ahora - self.denegados[0] <= 60:
                self.emitir(
                    ahora,
                    "ACCESOS_DENEGADOS",
                    "Al menos 10 respuestas 401 o 403 en 60 segundos",
                )

    def evaluar(self, ahora, *, final=False):
        if not final and ahora < self.proxima:
            return
        self.proxima = ahora + 60
        if len(self.lote) < MINIMO:
            return
        grupos = {
            clave: {"cantidad": cantidad}
            for clave, cantidad in Counter(self.lote).items()
        }
        self.lote.clear()
        if len(grupos) < 2:
            return
        detectar(grupos)
        for (nivel, codigo, _), grupo in grupos.items():
            if grupo["atipico"] and nivel == "AVISO":
                detalle = f"HTTP {codigo}" if codigo else "Aviso"
                self.emitir(
                    ahora,
                    "AVISO_ATIPICO",
                    f"{detalle} · rareza {grupo['puntuacion']:.2f}",
                )
                break


def seguir_archivo(ruta, emitir):
    primera = True
    while True:
        try:
            with ruta.open("rb") as archivo:
                if not stat.S_ISREG(os.fstat(archivo.fileno()).st_mode):
                    raise ValueError(
                        "Se requiere un archivo regular o - para una tubería."
                    )
                if primera:
                    archivo.seek(0, os.SEEK_END)
                    primera = False
                while True:
                    bloque = archivo.read(BLOQUE)
                    if bloque:
                        yield bloque
                        continue
                    estado = ruta.stat()
                    if not os.path.samestat(estado, os.fstat(archivo.fileno())):
                        break
                    if estado.st_size < archivo.tell():
                        archivo.seek(0)
                        yield b""
                    time.sleep(0.5)
                    yield None
        except FileNotFoundError:
            emitir(
                time.monotonic(),
                "FUENTE",
                "Archivo de registros ausente. Reintentando.",
            )
            primera = False
            time.sleep(2)
        yield b""


def leer_flujo(flujo):
    while True:
        if not select.select([flujo], [], [], 1)[0]:
            yield None
            continue
        bloque = os.read(flujo.fileno(), BLOQUE)
        if not bloque:
            return
        yield bloque


def seguir_docker(contenedor, emitir):
    while True:
        with subprocess.Popen(
            ["docker", "logs", "--follow", "--tail", "0", contenedor],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as proceso:
            try:
                yield from leer_flujo(proceso.stdout)
            finally:
                if proceso.poll() is None:
                    proceso.terminate()
                    try:
                        proceso.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proceso.kill()
        emitir(
            time.monotonic(),
            "FUENTE",
            "Se interrumpió Docker. Reintento en 10 segundos.",
        )
        yield b""
        time.sleep(10)


def vigilar(bloques, monitor):
    pendiente = b""
    larga = False
    inicio = time.monotonic()
    procesadas = 0
    for bloque in bloques:
        monitor.evaluar(time.monotonic())
        if bloque is None:
            continue
        partes = (pendiente + bloque).split(b"\n")
        pendiente = partes.pop()
        for linea in partes:
            if procesadas >= 1000:
                espera = inicio + 1 - time.monotonic()
                if espera > 0:
                    time.sleep(espera)
                inicio, procesadas = time.monotonic(), 0
                monitor.evaluar(inicio)
            procesadas += 1
            if larga or len(linea) > MAX_LINEA:
                monitor.emitir(
                    time.monotonic(),
                    "LINEA_LARGA",
                    "Se omitió una línea de más de 8 KiB",
                )
                larga = False
                continue
            monitor.recibir(linea.decode("utf-8", "replace"), time.monotonic())
        if not bloque:
            pendiente, larga = b"", False
        elif larga or len(pendiente) > MAX_LINEA:
            pendiente, larga = b"", True
    if pendiente and not larga:
        monitor.recibir(pendiente.decode("utf-8", "replace"), time.monotonic())
    monitor.evaluar(time.monotonic(), final=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origen = parser.add_mutually_exclusive_group(required=True)
    origen.add_argument(
        "archivo",
        nargs="?",
        type=Path,
        help="Archivo a seguir o - para entrada estándar",
    )
    origen.add_argument(
        "--docker", metavar="CONTENEDOR", help="Seguir un contenedor de la web"
    )
    parser.add_argument("--nombre", help="Nombre público de la web en las alertas")
    parser.add_argument(
        "--alertas",
        type=Path,
        default=Path("alertas.jsonl"),
        help="Archivo JSONL de alertas",
    )
    parser.add_argument(
        "--webhook", action="store_true", help="Enviar también a MONITOR_WEBHOOK_URL"
    )
    parser.add_argument("--sin-ia", action="store_true", help="Usar solamente reglas")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    nombre = args.nombre or "Web"
    if not re.fullmatch(r"[\w .-]{1,64}", nombre):
        parser.error(
            "Usa un nombre de hasta 64 letras, números, espacios, guiones o puntos."
        )
    if args.docker and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.docker):
        parser.error("Nombre de contenedor inválido.")
    url = os.getenv("MONITOR_WEBHOOK_URL") if args.webhook else None
    if args.webhook and not url:
        parser.error("Falta MONITOR_WEBHOOK_URL.")
    if args.archivo and str(args.archivo) != "-":
        for sufijo in ("", ".1", ".2", ".3"):
            salida = Path(str(args.alertas) + sufijo)
            if args.archivo.resolve() == salida.resolve() or (
                args.archivo.exists()
                and salida.exists()
                and args.archivo.samefile(salida)
            ):
                parser.error("La entrada y las alertas deben ser archivos distintos.")
    try:
        alertas = Alertas(nombre, args.alertas, url)
        try:
            if args.docker:
                bloques = seguir_docker(args.docker, alertas.emitir)
            elif str(args.archivo) == "-":
                bloques = leer_flujo(sys.stdin.buffer)
            else:
                bloques = seguir_archivo(args.archivo, alertas.emitir)
            monitor = Monitor(alertas.emitir, ia=not args.sin_ia)
            print(
                f"{nombre} · Alertas en {args.alertas} · Ctrl+C para terminar",
                flush=True,
            )
            try:
                vigilar(bloques, monitor)
            except OSError:
                alertas.emitir(
                    time.monotonic(),
                    "FUENTE",
                    "No se pudo continuar leyendo la fuente de registros.",
                )
                raise
            finally:
                bloques.close()
        finally:
            alertas.cerrar()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
