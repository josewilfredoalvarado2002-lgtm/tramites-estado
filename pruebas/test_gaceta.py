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

    def test_titulos_irregulares(self):
        html = "".join(f'<div class="edocman-document"><a class="edocman-document-title-link" href="/x">{x}</a></div>' for x in
                       ("20220701", "20230303 - 36,170", "20250616 - -36865", "20231111 TOMO II-36381", "[Copy] 20260102 - 37033"))
        self.assertEqual([(e["fecha"], e["numero"], e["tomo"]) for e in parsear_ediciones(html)["ediciones"]],
                         [("2022-07-01", None, None), ("2023-03-03", 36170, None), ("2025-06-16", 36865, None),
                          ("2023-11-11", 36381, "II"), (None, None, None)])

    def test_reunir_numera_con_la_portada_y_junta_los_tomos(self):
        def ed(titulo, fecha, numero=None, tomo=None):
            return {"titulo": titulo, "fecha": fecha, "numero": numero, "tomo": tomo, "descarga": titulo}
        eds = [ed("a", "2022-07-01"), ed("b", "2022-07-02"), ed("c", "2022-07-04"), ed("T2", "2023-11-11", 36381, "II"),
               ed("T1", "2023-11-11", 36381, "I")]
        impresas = {"a": 35964, "b": None, "c": 1}
        with mock.patch.object(E, "numerar", lambda e, _: {**e, "numero": impresas[e["titulo"]]}):
            r = E.reunir(eds, {"9": {"fecha": "2022-07-04"}}, 200)       # la del 4 de julio ya está cargada: no se baja otra vez
        self.assertEqual([(e["numero"], e["titulo"]) for e in r], [(36381, "T1"), (35964, "a")])
        self.assertEqual([x["titulo"] for x in r[0]["tomos"]], ["T1", "T2"])

    def test_utilidades(self):
        self.assertEqual(tamano_mb("3.42 MB"), 3.42)
        self.assertGreater(tamano_mb("1.16 GB"), 1000)
        self.assertEqual(url_mes(2026, "octubre", 5), "https://enag.gob.hn/index.php/gaceta-digital/2026/octubre?start=5")


if __name__ == "__main__":
    unittest.main()
