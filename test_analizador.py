import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analizador import analizar, leer_evento
from bosque import puntuar
from informe import generar_html


class PruebasAnalizador(unittest.TestCase):
    def test_agrupa_y_conserva_linea_original(self):
        datos = analizar(
            [
                "",
                "2026-04-01T00:00:00Z [WARN] Reintento 1 desde 192.0.2.1",
                "2026-04-01T00:00:02Z [WARN] Reintento 2 desde 192.0.2.3",
            ]
        )
        self.assertEqual(datos["patrones"], 1)
        self.assertEqual(datos["niveles"]["AVISO"], 2)
        self.assertEqual(datos["eventos"][0]["primera_linea"], 2)
        self.assertIsNone(datos["eventos"][0]["puntuacion"])
        self.assertIsNone(datos["atipicos"])

    def test_json_y_niveles(self):
        datos = analizar(
            [
                '{"severity":"fatal","msg":"Servicio detenido"}',
                '{"level":"info","status_code":503,"message":"Servicio no disponible"}',
                '{"level":"debug","message":"sin error"}',
                "{json incompleto",
                "Apr  1 09:01:01 host proceso[1]: Failed to connect",
            ]
        )
        self.assertEqual(
            datos["niveles"],
            {"CRITICO": 1, "ERROR": 2, "INFO": 0, "DEBUG": 1, "AVISO": 0, "OTRO": 1},
        )
        self.assertEqual(datos["eventos"][0]["ejemplo"], "Servicio detenido")

    def test_accesos_http(self):
        entrada = '192.0.2.8 - - [03/Apr/2026:13:55:36 +0000] "GET / HTTP/1.1" {} 15'
        datos = analizar(entrada.format(c) for c in (200, 404, 500, 503))
        self.assertEqual(datos["patrones"], 4)
        self.assertEqual(datos["niveles"]["ERROR"], 2)
        self.assertEqual(datos["niveles"]["AVISO"], 1)

    def test_oculta_valores(self):
        for linea in [
            'ERROR password="dato de prueba" token=dato',
            "Authorization: Bearer dato",
            "Cookie: a=dato; b=dato",
            '{"api_key":"dato"}',
            "GET /?access_token=dato&x=1",
        ]:
            with self.subTest(linea=linea):
                self.assertNotIn("dato", str(leer_evento(linea)))

    def test_html_escapa_entrada(self):
        peligro = "</title><script>alert(1)</script>"
        html = generar_html(analizar([peligro]), peligro)
        self.assertNotIn(peligro, html)
        self.assertIn("&lt;script&gt;", html)

    def test_vacio(self):
        with self.assertRaisesRegex(ValueError, "no contiene eventos"):
            analizar(["", "   "])

    def test_sin_variacion(self):
        self.assertTrue(analizar(["INFO evento"] * 40)["ia_omitida"])
        for valor in puntuar([(2,), (2,)], [10, 10]):
            self.assertAlmostEqual(valor, 0.5)

    def test_anomalia_sin_error_y_resultado_repetible(self):
        lineas = ["INFO Trabajo finalizado"] * 500 + [
            "INFO Exportación masiva de registros"
        ]
        datos = analizar(lineas)
        self.assertEqual(datos, analizar(lineas))
        self.assertEqual(datos["atipicos"], 1)
        self.assertEqual(datos["eventos"][0]["primera_linea"], 501)
        self.assertEqual(datos["niveles"]["INFO"], 501)

    def test_patron_unico_entre_miles_de_repeticiones(self):
        habitual, raro = puntuar([(50000, 10), (1, 50)], [50000, 1])
        self.assertLess(habitual, 0.60)
        self.assertGreater(raro, 0.60)

    def test_cli_exporta_y_no_sobrescribe(self):
        with TemporaryDirectory(dir="/var/tmp") as carpeta:
            html = Path(carpeta) / "informe.html"
            salida = Path(carpeta) / "informe.json"
            comando = [
                sys.executable,
                Path(__file__).with_name("analizador.py"),
                "-",
                "--html",
                html,
                "--json",
                salida,
            ]
            subprocess.run(
                comando,
                input="ERROR uno\nINFO dos",
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertIn("ERROR uno", html.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(salida.read_text(encoding="utf-8"))["total"], 2)
            intento = subprocess.run(
                comando, check=False, input="INFO tres", text=True, capture_output=True
            )
            self.assertNotEqual(intento.returncode, 0)
            self.assertIn("Ya existe", intento.stderr)
            self.assertNotIn("INFO tres", html.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
