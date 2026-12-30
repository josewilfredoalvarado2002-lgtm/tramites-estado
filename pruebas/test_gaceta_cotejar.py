"""Pruebas del cotejo: qué se corrige, qué queda pendiente y qué se anota como cambio de nombre. Sin PDF ni red."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gaceta import cotejar as C
from gaceta import extraer as E
from gaceta import texto as T

LARGO = " ".join(f"palabra{n}" for n in range(60))


def acto(numero, texto, emisor="Poder Legislativo"):
    return {"tipo": "Decreto", "carpeta": "Decretos", "numero": numero, "titulo": f"DECRETO No. {numero}", "emisor": emisor,
            "sumario": f"Decreto No. {numero}", "paginas": "A. 1", "parrafos": [texto]}


class Cotejo(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for nombre, valor in (("RAIZ", self.d), ("ESTADO", os.path.join(self.d, "estado", "gaceta.json"))):
            self.addCleanup(setattr, E, nombre, getattr(E, nombre))
            setattr(E, nombre, valor)
        self.hechas = {}
        for n in (100, 101, 102):
            self.cargar(n, "2012-01-05", [acto(f"{n}-2012", f"{LARGO} propio{n}")])

    def cargar(self, n, fecha, actos):
        ed = self.ed(n, fecha)
        rutas, usadas = [], set()
        for a in actos:
            rutas.append(T.ruta_acto(ed, a, usadas))
            E.escribir(rutas[-1], T.nota_acto(ed, a, "2026-11-01"))
        E.escribir(T.ruta_edicion(ed), T.nota_edicion(ed, actos, rutas, {"paginas_a": 1, "paginas_b": 0}, "2026-11-01"))
        self.hechas[str(n)] = {"resultado": "ok", "version": 2, "fecha": fecha, "ruta": T.ruta_edicion(ed), "notas": rutas, "actos": len(actos)}
        E.escribir("estado/gaceta.json", json.dumps({"ediciones": self.hechas}))

    def ed(self, n, fecha):
        return {"numero": n, "fecha": fecha, "descarga": f"https://ejemplo/{n}", "detalle": "", "sumario": [f"PODER LEGISLATIVODecreto No. {n}-2012."]}

    def resultado(self, n, actos, reg=None, **res):
        ed = C.edicion(n, self.hechas[str(n)])
        ed2 = {**ed, **reg["impresa"], "cotejo_detalle": "El portal dice otra cosa."} if reg and "impresa" in reg else ed
        viejas = {r: C.leer(r) for r in self.hechas[str(n)]["notas"]}
        usadas, rutas, notas = set(), [], {}
        for a in actos:
            rutas.append(T.ruta_acto(ed2, a, usadas))
            notas[rutas[-1]] = T.nota_acto(ed2, a, "2026-12-28")
        base = {"numero": n, "reg": reg or {}, "avisos": [], "paginas": 1, "resumen": {"paginas_a": 1, "paginas_b": 0}, "sin_texto": 0,
                "ocr": 0, "ganadas": 0, "perdidas": 0, "letras": [500, 500], "letras_leidas": [500, 500],
                "omitidas_lector": 0, "omitidas_actos": 0}
        return {**base, **res}, ed, ed2, actos, rutas, notas, viejas

    def aplicar(self, *r):
        return {x["numero"]: x for x in C.aplicar(list(r), "2026-12-28")}

    def test_sin_diferencias_queda_igual(self):
        ruta = self.hechas["100"]["notas"][0]
        antes = C.leer(ruta)
        i = self.aplicar(self.resultado(100, [acto("100-2012", f"{LARGO}  propio-100")]))
        self.assertEqual((i[100]["estado"], C.leer(ruta)), ("cotejada", antes))
        self.assertIn('cotejo: "cotejada"', C.leer(self.hechas["100"]["ruta"]))

    def test_texto_recuperado(self):
        i = self.aplicar(self.resultado(100, [acto("100-2012", f"{LARGO} propio100 recuperado")], ganadas=1))
        self.assertEqual(i[100]["estado"], "corregida")
        self.assertIn("recuperado", C.leer(self.hechas["100"]["notas"][0]))

    def test_leida_por_reconocimiento_optico(self):
        aviso = "4 páginas del PDF son imagen y su texto viene de reconocimiento óptico"
        i = self.aplicar(self.resultado(100, [acto("100-2012", f"{LARGO} propio100 recuperado")], ganadas=1, ocr=4, avisos=[aviso]))
        self.assertEqual(i[100]["estado"], "corregida")
        self.assertIn(aviso, i[100]["detalle"])
        self.assertEqual(self.hechas_ahora()["100"]["ocr"], 4)

    def test_enlace_nuevo_se_empareja_con_el_que_tiene_la_boveda(self):
        with mock.patch.dict(C._enlaces, {"100": {"url": "https://ejemplo/ver/100"}}):
            r = self.resultado(100, [acto("555-2012", f"{LARGO} propio100")])
            self.aplicar(r)
        self.assertIn("https://ejemplo/ver/100", C.leer(self.hechas_ahora()["100"]["ruta"]))
        self.assertEqual({m["url"] for m in json.loads(C.leer(C.MOVIDAS))}, {"https://ejemplo/100"})

    def hechas_ahora(self):
        return json.loads(C.leer("estado/gaceta.json"))["ediciones"]

    def test_si_pierde_texto_no_se_toca(self):
        antes = C.leer(self.hechas["100"]["notas"][0])
        i = self.aplicar(self.resultado(100, [acto("100-2012", "corto")], perdidas=60, letras=[500, 5], omitidas_actos=60))
        self.assertEqual((i[100]["estado"], C.leer(self.hechas["100"]["notas"][0])), ("pendiente", antes))

    def test_numeros_corridos(self):
        imp = lambda n: {"impresa": {"numero": n, "fecha": "2012-01-06"}}
        self.aplicar(self.resultado(100, [acto("100-2012", f"{LARGO} propio100")], imp(101)),
                     self.resultado(101, [acto("101-2012", f"{LARGO} propio101")], imp(102)),
                     self.resultado(102, [acto("102-2012", f"{LARGO} propio102")], imp(103)))
        self.assertIn("propio100", C.leer("11 Normativa/Decretos/2012/Decreto 100-2012 (Gaceta 101).md"))
        self.assertIn("propio102", C.leer("11 Normativa/Decretos/2012/Decreto 102-2012 (Gaceta 103).md"))
        self.assertFalse(os.path.exists(os.path.join(self.d, "11 Normativa/Decretos/2012/Decreto 100-2012 (Gaceta 100).md")))
        mov = {x["de"]: x["a"] for x in json.loads(C.leer(C.MOVIDAS))}
        self.assertEqual(mov["11 Normativa/La Gaceta/2012/La Gaceta 100 (2012-01-05).md"],
                         "11 Normativa/La Gaceta/2012/La Gaceta 101 (2012-01-06).md")
        self.assertEqual(len(mov), 6)

    def test_pdf_de_otra_edicion(self):
        i = self.aplicar(self.resultado(100, [], {"pdf_de_otra": {"numero": 101, "fecha": "2012-01-05"}},
                                        avisos=["el enlace del portal abre el PDF de la edición 101 del 2012-01-05"]))
        self.assertEqual((i[100]["estado"], i[100]["actos"]), ("pendiente", []))
        self.assertIn("propio101", C.leer(self.hechas["101"]["notas"][0]))

    def test_enlace_repetido_no_ocupa_el_nombre_de_la_verdadera(self):
        otra = {"pdf_de_otra": {"numero": 100, "fecha": "2012-01-05"}}
        self.aplicar(self.resultado(101, [], otra),
                     self.resultado(102, [acto("102-2012", f"{LARGO} propio102")], {"impresa": {"numero": 101, "fecha": self.hechas["101"]["fecha"]}}))
        self.assertIn("propio102", C.leer("11 Normativa/Decretos/2012/Decreto 102-2012 (Gaceta 101).md"))
        est = json.loads(C.leer("estado/gaceta.json"))["ediciones"]
        self.assertTrue(est["101"]["ruta"].endswith(" - Enlace repetido del portal.md"))
        self.assertNotEqual(est["101"]["ruta"], est["102"]["ruta"])

    def test_fecha_corregida_a_otro_mes_mueve_los_actos(self):
        self.aplicar(self.resultado(100, [acto("100-2012", f"{LARGO} propio100")], {"impresa": {"numero": 100, "fecha": "2012-02-05"}}))
        ruta, mov = self.hechas["100"]["notas"][0], json.loads(C.leer(C.MOVIDAS))
        self.assertIn((ruta, ruta, "2012-01-05"), [(x["de"], x["a"], x["fecha"]) for x in mov])

    def test_encabezado_repetido_no_es_perdida(self):
        i = self.aplicar(self.resultado(100, [acto("100-2012", "corto")], perdidas=60, letras=[500, 5]))
        self.assertFalse(i[100]["conservada"])

    def test_no_pisa_una_edicion_sin_cotejar(self):
        with self.assertRaises(ValueError):
            self.aplicar(self.resultado(100, [acto("101-2012", "x")], {"impresa": {"numero": 101, "fecha": "2012-01-05"}}))

    def test_marcar_pendiente_repetido(self):
        for motivo in ("uno", "dos"):
            C.marcar_pendientes({100: motivo}, "2026-12-28")
        nota = C.leer(self.hechas["100"]["ruta"])
        self.assertEqual((nota.count("\ncotejo_detalle:"), nota.count("\n---\n")), (1, 1))
        self.assertIn('cotejo_detalle: "dos"', nota)

    def test_movidas_en_cadena(self):
        m = C.anotar_movidas([], [("a", "f", "b", "u")])
        C.anotar_movidas(m, [("b", "f", "c", "u"), ("b", "f", "z", "otra")])
        self.assertEqual([(x["de"], x["a"], x["url"]) for x in m], [("a", "c", "u"), ("b", "z", "otra"), ("b", "c", "u")])


if __name__ == "__main__":
    unittest.main()
