"""Pruebas del índice de La Gaceta con un extracto del HTML de enag.gob.hn (sin conexión)."""
import os
import sys
import unittest
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from gaceta import extraer as E  # noqa: E402
from gaceta.listado import parsear_ediciones, tamano_mb, url_mes  # noqa: E402


class IndiceDeLaGaceta(unittest.TestCase):
    def test_edicion(self):
        with open(os.path.join(AQUI, "html", "gaceta-listado-extracto.html"), encoding="utf-8") as f:
            d = parsear_ediciones(f.read())
        self.assertEqual(len(d["ediciones"]), 1)
        e = d["ediciones"][0]
        self.assertEqual((e["fecha"], e["numero"]), ("2026-10-01", 37260))
        self.assertEqual(e["descarga"], "https://enag.gob.hn/index.php/gaceta-digital/20261001-37260/download")
        self.assertEqual(e["ver"], "https://enag.gob.hn/index.php/gaceta-digital/20261001-37260/viewdocument/4912")
        self.assertEqual(e["tamano"], "3.42 MB")
        self.assertEqual(e["fecha_creacion"], "01-10-2026")
        self.assertEqual(e["sumario"][0], "PODER EJECUTIVO")
        self.assertIn("Sección B", e["sumario"][-1])
        self.assertEqual(d["siguientes"], [5, 10])

    def test_bajar_usa_ver_si_descarga_pide_sesion(self):
        ed = {"descarga": "https://enag.gob.hn/a/download", "ver": "https://enag.gob.hn/a/viewdocument/1"}
        respuestas = {ed["descarga"]: b"<html>Iniciar sesion</html>", ed["ver"]: b"%PDF-1.7 ..."}
        with mock.patch.object(E, "pedir", lambda u, **k: respuestas[u]):
            nueva, pdf = E.bajar(ed, 200)
            self.assertEqual((nueva["descarga"], pdf[:4]), (ed["ver"], b"%PDF"))
            with self.assertRaises(ValueError):
                E.bajar({**ed, "ver": None}, 200)

    def test_utilidades(self):
        self.assertEqual(tamano_mb("3.42 MB"), 3.42)
        self.assertGreater(tamano_mb("1.16 GB"), 1000)
        self.assertEqual(url_mes(2026, "octubre", 5), "https://enag.gob.hn/index.php/gaceta-digital/2026/octubre?start=5")


if __name__ == "__main__":
    unittest.main()
