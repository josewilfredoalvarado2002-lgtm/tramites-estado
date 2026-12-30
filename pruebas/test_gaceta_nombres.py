"""Pruebas de los nombres de las ediciones con su tema. Sin PDF ni red."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gaceta import cotejar as C
from gaceta import extraer as E
from gaceta import nombres as N
from gaceta import texto as T

A = "11 Normativa/La Gaceta/2012/La Gaceta 100 (2012-01-05)"


def acto(numero):
    return {"tipo": "Decreto", "carpeta": "Decretos", "numero": numero, "titulo": f"DECRETO No. {numero}", "emisor": "Poder Legislativo",
            "sumario": "", "paginas": "A. 1", "parrafos": ["texto"]}


class Nombres(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for nombre, valor in (("RAIZ", self.d), ("ESTADO", os.path.join(self.d, "estado", "gaceta.json"))):
            self.addCleanup(setattr, E, nombre, getattr(E, nombre))
            setattr(E, nombre, valor)
        self.h = {}

    def cargar(self, n, actos, clave=None):
        ed = {"numero": n, "fecha": "2012-01-05", "descarga": f"https://ejemplo/{clave or n}", "sumario": []}
        rutas, usadas = [], set()
        for a in actos:
            rutas.append(T.ruta_acto(ed, a, usadas))
            E.escribir(rutas[-1], T.nota_acto(ed, a, "2026-11-01"))
        E.escribir(T.ruta_edicion(ed), T.nota_edicion(ed, actos, rutas, {"paginas_a": 1, "paginas_b": 0}, "2026-11-01"))
        self.h[str(clave or n)] = {"resultado": "ok", "fecha": "2012-01-05", "ruta": T.ruta_edicion(ed), "notas": rutas, "actos": len(actos),
                                   **({"impresa": {"numero": n, "fecha": "2012-01-05"}} if clave else {})}

    def temas(self, **t):
        E.escribir(N.TEMAS, json.dumps({k[1:]: v for k, v in t.items()}))

    def movidas(self):
        return {x["de"]: x["a"] for x in json.loads(C.leer(N.MOVIDAS))}

    def test_formato(self):
        d = lambda *n: [f"11 Normativa/Decretos/2012/{x}.md" for x in n]
        self.assertEqual(N.nombre("Código Penal", d("Decreto 1 (Gaceta 5)")), "Código Penal")
        self.assertEqual(N.nombre("Código Penal", d("Decreto 1 (Gaceta 5)", "Decreto 2 (Gaceta 5)")), "Código Penal +1")
        self.assertEqual(N.nombre("Código Penal", d("Decreto 1 (Gaceta 5)", "Decreto 1 (Gaceta 5) 2")), "Código Penal")
        self.assertEqual(N.nombre("*Indultos", d("Otros actos (Gaceta 5)", "Otros actos (Gaceta 5) 2")), "Indultos (2)")
        self.assertEqual(N.nombre(None, d("Decreto 1 (Gaceta 5)")), "Tema por revisar")
        self.assertEqual(N.nombre("Código Penal", []), "Sin texto extraído")

    def test_nota_enlaces_y_movidas(self):
        self.cargar(100, [acto("1-2012"), acto("2-2012")])
        self.temas(_100="Código Penal")
        self.assertEqual(N.nombrar(self.h), 1)
        nueva = A + " - Código Penal +1"
        self.assertEqual(self.h["100"]["ruta"], nueva + ".md")
        self.assertFalse(os.path.exists(os.path.join(self.d, A + ".md")))
        for r in self.h["100"]["notas"]:
            nota = C.leer(r)
            self.assertIn(f'gaceta: "[[{nueva}|La Gaceta 100]]"', nota)
            self.assertIn(f"[[{nueva}\\|La Gaceta 100]] del", nota)
            self.assertNotIn("(2012-01-05)|", nota)
        self.assertEqual(self.movidas(), {A + ".md": nueva + ".md"})
        self.assertEqual(N.nombrar(self.h), 0)

    def test_cambiar_el_tema_encadena(self):
        self.cargar(100, [acto("1-2012")])
        for t in ("Uno", "Dos"):
            self.temas(_100=t)
            N.nombrar(self.h)
        self.assertEqual(self.movidas(), {A + ".md": A + " - Dos.md", A + " - Uno.md": A + " - Dos.md"})
        self.assertIn(" - Dos|", C.leer(self.h["100"]["notas"][0]))

    def test_releer_quita_la_nota_anterior(self):
        self.cargar(100, [acto("1-2012")])
        self.temas(_100="Uno")
        N.nombrar(self.h)
        previa = self.h["100"]["ruta"]
        self.cargar(100, [acto("1-2012"), acto("2-2012")])      # así la deja extraer.procesar
        self.h["100"]["ruta_previa"] = previa
        N.nombrar(self.h)
        self.assertEqual(self.h["100"]["ruta"], A + " - Uno +1.md")
        self.assertFalse(os.path.exists(os.path.join(self.d, previa)))
        self.assertEqual(self.movidas()[previa], A + " - Uno +1.md")
        self.assertNotIn("ruta_previa", self.h["100"])

    def test_numero_impreso_y_edicion_nueva(self):
        self.cargar(100, [acto("1-2012")], clave=90)      # el portal la identifica como 90
        self.cargar(101, [acto("3-2012")])
        self.temas(_90="Uno", _100="De otra")
        N.nombrar(self.h)
        self.assertEqual(self.h["90"]["ruta"], A + " - Uno.md")
        self.assertTrue(self.h["101"]["ruta"].endswith("La Gaceta 101 (2012-01-05) - Tema por revisar.md"))

    def test_enlace_repetido_conserva_su_nombre(self):
        self.cargar(100, [])
        self.temas(_100="Uno")
        self.h["100"]["pdf_de_otra"] = {"numero": 101, "fecha": "2012-01-05"}
        N.nombrar(self.h)
        self.assertTrue(self.h["100"]["ruta"].endswith(" - Enlace repetido del portal.md"))

    def test_tema_invalido(self):
        for malo in ("x" * 46, "Ley 1/2012", "  "):
            self.temas(_100=malo)
            with self.assertRaises(ValueError):
                N.cargar_temas()

    def test_sin_lista_no_hace_nada(self):
        self.cargar(100, [acto("1-2012")])
        self.assertEqual(N.nombrar(self.h), 0)

    def test_lista_del_repositorio(self):
        E.RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertGreater(len(N.cargar_temas()), 4000)


if __name__ == "__main__":
    unittest.main()
