import json
import subprocess
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from alertas import Alertas, Webhook
from monitor import MAX_LINEA, MAX_LOTE, Monitor, seguir_archivo, seguir_docker, vigilar


class PruebasMonitor(unittest.TestCase):
    def setUp(self):
        directorio = TemporaryDirectory(dir="/var/tmp")
        self.addCleanup(directorio.cleanup)
        self.archivo = Path(directorio.name) / "alertas.jsonl"
        self.avisos = []

    def aviso(self, ahora, tipo, detalle):
        self.avisos.append(tipo)

    def test_ventana_y_errores_independientes_de_ia(self):
        monitor = Monitor(self.aviso, ia=False)
        for i in (0, 16, 32, 48, 64):
            monitor.recibir('{"status":503}', i)
        self.assertEqual(self.avisos, ["ERROR"] * 5)
        monitor.recibir("CRITICAL Detenido", 65)
        self.assertEqual(self.avisos[-2:], ["CRITICO", "ERRORES_REPETIDOS"])
        self.assertFalse(monitor.lote)

    def test_401_y_403_no_generan_avisos_individuales(self):
        monitor = Monitor(self.aviso)
        for i in range(10):
            monitor.recibir(f'"GET /login HTTP/1.1" {401 if i % 2 else 403} -', i)
        self.assertEqual(self.avisos, ["ACCESOS_DENEGADOS"])

    def test_ia_por_lotes_acotados(self):
        monitor = Monitor(self.aviso)
        for i in range(900):
            monitor.recibir("INFO OK", i)
        monitor.recibir("WARN Tardanza inusual", 901)
        self.assertEqual(len(monitor.lote), MAX_LOTE)
        monitor.evaluar(monitor.proxima - 1)
        self.assertEqual(self.avisos, [])
        monitor.evaluar(monitor.proxima)
        self.assertEqual(self.avisos, ["AVISO_ATIPICO"])
        self.assertFalse(monitor.lote)

    def test_lineas_partidas_y_limite(self):
        vigilar(
            [
                b"ER",
                None,
                b"ROR evento\n" + b"x" * (MAX_LINEA + 1),
                b"ERROR ignorado\nCRITICAL fin",
            ],
            Monitor(self.aviso),
        )
        self.assertEqual(self.avisos, ["ERROR", "LINEA_LARGA", "CRITICO"])

    @patch("monitor.time.sleep")
    def test_archivo_nuevo_truncado_y_rotado(self, dormir):
        ruta = self.archivo.with_name("web.log")
        ruta.write_bytes(b"ERROR anterior\n")
        bloques = seguir_archivo(ruta, self.aviso)
        self.addCleanup(bloques.close)
        self.assertIsNone(next(bloques))
        with ruta.open("ab") as archivo:
            archivo.write(b"ERROR nuevo\n")
        self.assertEqual(next(bloques), b"ERROR nuevo\n")
        ruta.write_bytes(b"INFO\n")
        self.assertEqual(next(bloques), b"")
        self.assertIsNone(next(bloques))
        self.assertEqual(next(bloques), b"INFO\n")
        ruta.rename(ruta.with_suffix(".1"))
        ruta.write_bytes(b"CRITICAL nuevo\n")
        self.assertEqual(next(bloques), b"")
        self.assertEqual(next(bloques), b"CRITICAL nuevo\n")
        dormir.assert_called_with(0.5)

    @patch("monitor.time.sleep")
    @patch("monitor.leer_flujo", return_value=[b"INFO ok\n"])
    @patch("monitor.subprocess.Popen")
    def test_docker_reintenta_y_usa_seguimiento(self, iniciar, leer, dormir):
        bloques = seguir_docker("web", self.aviso)
        self.addCleanup(bloques.close)
        self.assertEqual(next(bloques), b"INFO ok\n")
        self.assertEqual(next(bloques), b"")
        self.assertEqual(self.avisos, ["FUENTE"])
        self.assertEqual(next(bloques), b"INFO ok\n")
        self.assertEqual(iniciar.call_count, 2)
        self.assertEqual(
            iniciar.call_args.args[0],
            ["docker", "logs", "--follow", "--tail", "0", "web"],
        )
        dormir.assert_called_once_with(10)

    @patch("sys.stdout", new_callable=StringIO)
    def test_silencia_duplicados_y_preserva_privacidad(self, consola):
        alertas = Alertas("Web", self.archivo)
        monitor = Monitor(alertas.emitir)
        for t in (10, 11, 309, 310):
            monitor.recibir("ERROR texto privado", t)
        monitor.recibir('"GET /privado HTTP/1.1" 500 -', 311)
        alertas.cerrar()
        salida = self.archivo.read_text(encoding="utf-8")
        self.assertEqual(len(salida.splitlines()), 3)
        self.assertNotIn("privado", salida + consola.getvalue())
        self.assertEqual(json.loads(salida.splitlines()[-1])["detalle"], "HTTP 500")

    @patch("alertas.HTTPSConnection")
    def test_webhook_explicito_y_sin_redireccion(self, conexion):
        with self.assertRaises(ValueError):
            Webhook("http://example.invalid/")
        respuesta = conexion.return_value
        respuesta.getresponse.return_value.status = 302
        with patch("sys.stderr", new_callable=StringIO) as errores:
            canal = Webhook("https://example.invalid/canal?valor=privado")
            canal.enviar(b"{}")
            canal.cerrar()
        self.assertIn("Falló", errores.getvalue())
        self.assertNotIn("privado", errores.getvalue())
        respuesta.request.assert_called_once_with(
            "POST",
            "/canal?valor=privado",
            body=b"{}",
            headers={"Content-Type": "application/json"},
        )
        respuesta.close.assert_called_once()

    def test_cli_no_escribe_en_entrada(self):
        self.archivo.write_bytes(b"original")
        comando = [
            sys.executable,
            Path(__file__).with_name("monitor.py"),
            self.archivo,
            "--alertas",
            self.archivo,
        ]
        proceso = subprocess.run(comando, capture_output=True, check=False, timeout=3)
        self.assertNotEqual(proceso.returncode, 0)
        self.assertEqual(self.archivo.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
