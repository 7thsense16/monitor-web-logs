"""Entrega local de alertas y envío opcional por HTTPS."""

import json
import logging
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
from logging.handlers import RotatingFileHandler
from queue import Full, Queue
from threading import Thread
from urllib.parse import urlsplit


class Webhook:
    def __init__(self, url):
        try:
            destino = urlsplit(url)
            self.host = destino.hostname
            self.puerto = destino.port or 443
        except ValueError:
            raise ValueError("Dirección del webhook inválida.") from None
        if (
            destino.scheme != "https"
            or not self.host
            or destino.username is not None
            or destino.fragment
        ):
            raise ValueError(
                "El webhook requiere una URL HTTPS sin usuario ni fragmento."
            )
        self.ruta = destino.path or "/"
        if destino.query:
            self.ruta += "?" + destino.query
        self.cola = Queue(maxsize=16)
        self.hilo = Thread(target=self._procesar, daemon=True)
        self.hilo.start()

    def enviar(self, datos):
        try:
            self.cola.put_nowait(datos)
        except Full:
            print(
                "Webhook saturado. Alerta disponible en el archivo local.",
                file=sys.stderr,
            )

    def _procesar(self):
        while True:
            datos = self.cola.get()
            if datos is None:
                return
            try:
                conexion = HTTPSConnection(self.host, self.puerto, timeout=3)
                try:
                    conexion.request(
                        "POST",
                        self.ruta,
                        body=datos,
                        headers={"Content-Type": "application/json"},
                    )
                    if not 200 <= conexion.getresponse().status < 300:
                        raise HTTPException()
                finally:
                    conexion.close()
            except (OSError, HTTPException, ValueError):
                print(
                    "Falló el webhook. Alerta disponible en el archivo local.",
                    file=sys.stderr,
                )

    def cerrar(self):
        try:
            self.cola.put_nowait(None)
        except Full:
            return
        self.hilo.join(timeout=4)


class Alertas:
    def __init__(self, nombre, archivo, webhook=None):
        self.nombre = nombre
        self.ultimas = OrderedDict()
        self.webhook = Webhook(webhook) if webhook else None
        self.salida = RotatingFileHandler(
            archivo, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        self.registro = logging.getLogger(f"monitor.{id(self)}")
        self.registro.propagate = False
        self.registro.addHandler(self.salida)

    def emitir(self, ahora, tipo, detalle):
        clave = (tipo, detalle if tipo in ("CRITICO", "ERROR") else "")
        if ahora - self.ultimas.get(clave, float("-inf")) < 300:
            return
        self.ultimas[clave] = ahora
        self.ultimas.move_to_end(clave)
        if len(self.ultimas) > 256:
            self.ultimas.popitem(last=False)
        fecha = datetime.now(timezone.utc).isoformat(timespec="seconds")
        aviso = {"fecha": fecha, "sitio": self.nombre, "tipo": tipo, "detalle": detalle}
        texto = json.dumps(aviso, ensure_ascii=False)
        self.registro.warning(texto)
        print(f"[{fecha}] {self.nombre} · {tipo} · {detalle}", flush=True)
        if self.webhook:
            self.webhook.enviar(texto.encode("utf-8"))

    def cerrar(self):
        self.registro.removeHandler(self.salida)
        self.salida.close()
        if self.webhook:
            self.webhook.cerrar()
