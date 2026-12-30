"""Pruebas de la lectura por posición, de la identidad impresa y de las alertas de cotejo."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gaceta import extraer as E
from gaceta import portada as P
from gaceta import texto as T

# Posiciones reales de la portada de La Gaceta 32839: el lector juntó renglones de las dos columnas en un bloque
PORTADA = [
    (8, (104, 404, 690, 415), "MIÉRCOLES 6  DE  JUNIO  DEL  2012.    NUM. 32,839"),
    (17, (478, 459, 614, 487), "SUMARIO"),
    (17, (146, 460, 340, 486), "Poder Legislativo"),
    (14, (480, 492, 603, 521), "Decretos y Acuerdos"),
    (18, (182, 504, 304, 517), "DECRETO No. 56-2012"),
    (15, (450, 529, 642, 608), "PODER LEGISLATIVO"),
    (20, (654, 539, 690, 555), "A. 1-11"),
    (20, (120, 539, 300, 555), "EL CONGRESO NACIONAL,"),
    (21, (102, 569, 384, 656), "CONSIDERANDO: Que la Constitución"),
    (31, (493, 677, 613, 686), "Desprendible para su comodidad"),
    (25, (408, 707, 690, 797), "CONSIDERANDO: Que de conformidad"),
]


def encabezado(fecha, numero):
    return f"REPÚBLICA DE HONDURAS  - TEGUCIGALPA, M. D. C.,  {fecha}      No. {numero}\ntexto"


class Lectura(unittest.TestCase):
    def test_el_sumario_no_se_lleva_el_inicio_del_acto(self):
        self.assertEqual(P.primera_pagina(PORTADA, 792).split("\n")[1:],
                         ["Poder Legislativo", "DECRETO No. 56-2012", "EL CONGRESO NACIONAL,",
                          "CONSIDERANDO: Que la Constitución", "CONSIDERANDO: Que de conformidad"])

    def test_sin_recuadro_no_se_quita_nada(self):
        self.assertIsNone(P.primera_pagina([x for x in PORTADA if x[2] != "SUMARIO"], 792))

    def test_sumario_sin_seccion_b(self):
        # sin «Desprendible para su comodidad», el recuadro termina en la última página que anuncia
        lineas = [(1, (104, 404, 690, 415), "VIERNES 4 DE SEPTIEMBRE DEL 2026. NÚM. 37,238"), (2, (478, 459, 614, 487), "SUMARIO"),
                  (3, (120, 460, 340, 486), "DECRETO No. 51-2026"), (4, (450, 500, 640, 510), "Decreto No. 51-2026"),
                  (4, (640, 530, 690, 540), "A. 1 - 1500"), (5, (408, 640, 690, 650), "CONSIDERANDO: Que algo."),
                  (6, (640, 700, 690, 710), "A. 7")]
        self.assertEqual(P.primera_pagina(lineas, 792).split("\n")[1:], ["DECRETO No. 51-2026", "CONSIDERANDO: Que algo.", "A. 7"])

    def test_portada_leida_de_una_imagen(self):
        # la banda del número va antes que el primer acto aunque el lector la haya partido
        lineas = [(9, (60, 470, 330, 480), "ACUERDO No. 128-A-2014"), (1, (300, 440, 640, 450), "DEL 2016. NUM. 33,964"),
                  (2, (60, 440, 250, 450), "AÑO CXXXVIII TEGUCIGALPA"), (3, (60, 460, 120, 468), "Sección A")]
        self.assertEqual(P.portada_ocr(lineas, 700).split("\n"), ["DEL 2016. NUM. 33,964", "ACUERDO No. 128-A-2014"])

    def test_paginas_impresas_al_reves(self):
        self.assertEqual(P.orden_paginas([None, ("A", 3), ("A", 2), ("A", 4), ("B", 2), ("B", 1)]), [0, 2, 1, 3, 4, 5])

    def test_bloque_a_la_altura_de_uno_ancho_no_se_pierde(self):
        r = P.columnas([(100, 100, 700, 200, "ancho"), (100, 150, 300, 160, "DECRETO No. 132-2013"), (420, 90, 700, 95, "der"),
                        (100, 210, 300, 220, "sigue")], 792)
        self.assertEqual(r.split("\n"), ["der", "ancho", "DECRETO No. 132-2013", "sigue"])


class Identidad(unittest.TestCase):
    def test_numero_y_fecha_impresos(self):
        t = ["JUEVES 5 DE NOVIEMBRE DEL 2026.           NUM. 37,287"] + [encabezado("5 DE NOVIEMBRE DEL 2026", "37,287")] * 3
        self.assertEqual(P.identidad_impresa(t), {"numero": 37287, "fecha": "2026-11-05"})

    def test_dia_de_semana_que_no_corresponde_no_se_da_por_bueno(self):
        t = ["LUNES 5 DE NOVIEMBRE DEL 2026.           NUM. 37,287"] + [encabezado("5 DE NOVIEMBRE DEL 2026", "37,287")] * 3
        self.assertEqual(P.identidad_impresa(t), {"numero": 37287, "fecha": None})

    def test_portada_y_encabezados_distintos(self):
        t = ["LUNES 2 DE ABRIL DEL 2012.    NUM. 32,789"] + [encabezado("1 DE ABRIL DEL 2012", "32,789")] * 3
        self.assertEqual(P.identidad_impresa(t), {"numero": 32789, "fecha": None})

    def test_pagina_sin_texto(self):
        self.assertEqual(P.identidad_impresa(["", ""]), {"numero": None, "fecha": None})

    def test_manda_la_portada(self):
        ed = {"numero": 27287, "fecha": "2026-11-05"}
        nueva, reg, ok = E.identificar(ed, {"numero": 37287, "fecha": "2026-11-05"}, {})
        self.assertEqual((nueva["numero"], reg["impresa"]["numero"], ok), (37287, 37287, True))
        self.assertIn("27287", nueva["cotejo_detalle"])

    def test_pdf_de_otra_edicion_ya_cargada(self):
        hechas = {"32789": {"resultado": "ok", "fecha": "2012-04-02"}}
        ed = {"numero": 32736, "fecha": "2012-02-01"}
        nueva, reg, ok = E.identificar(ed, {"numero": 32789, "fecha": "2012-04-02"}, hechas)
        self.assertEqual((nueva["numero"], "pdf_de_otra" in reg, ok), (32736, True, False))

    def test_indice_usa_la_identidad_impresa(self):
        h = {"27287": {"resultado": "ok", "fecha": "2026-11-05", "ruta": "r.md", "actos": 3,
                       "impresa": {"numero": 37287, "fecha": "2026-11-05"}}}
        self.assertEqual(E.lista_ediciones(h), [("2026-11-05", 37287, "r.md", 3)])


class Actos(unittest.TestCase):
    def actos(self, lineas, sumario):
        return [(a["tipo"], a["numero"]) for a in T.separar_actos([(1, x) for x in lineas], sumario)]

    def test_numero_con_espacios(self):
        self.assertEqual(self.actos(["ACUERDO MINISTERIAL NÚMERO 478 - 2011", "El Secretario de Estado", "texto."],
                                    ["INDUSTRIAAcuerdo Ministerial Número 478-2011."]), [("Acuerdo", "478-2011")])

    def test_encabezado_con_texto_en_el_mismo_renglon(self):
        self.assertEqual(self.actos(["RESOLUCIÓN No. 247-2011. SECRETARÍA DE", "ESTADO EN LOS DESPACHOS", "texto."],
                                    ["INDUSTRIAResolución No. 247-2011."]), [("Resolución", "247-2011")])

    def test_mencion_fuera_del_sumario_no_corta(self):
        self.assertEqual(self.actos(["DECRETO No. 1-2020", "EL CONGRESO NACIONAL,", "RESOLUCIÓN No. 247-2011. SECRETARÍA DE", "x"],
                                    ["PODER LEGISLATIVODecreto No. 1-2020."]), [("Decreto", "1-2020")])

    def test_encabezado_repetido_al_pie_no_es_otro_acto(self):
        self.assertEqual(self.actos(["ACUERDO No. 045-2019", "EL SECRETARIO DE ESTADO", "texto.", "ACUERDO No. 045-2019",
                                     "ALEJANDRA GARCÍA", "SECRETARIA GENERAL"], ["FINANZASAcuerdo No. 045-2019."]),
                         [("Acuerdo", "045-2019")])

    def test_alertas(self):
        ed = {"sumario": ["GOBERNACIÓNAcuerdo No. 244-2011 (B-24).", "FINANZASAcuerdo No. 7-2011."]}
        self.assertEqual(T.anunciados(ed["sumario"]), ["7-2011"])
        acto = {"tipo": "Acuerdo", "numero": "7-2011", "titulo": "", "parrafos": ["x"]}
        self.assertEqual(T.alertas(ed, [acto]), [])
        self.assertEqual(len(T.alertas(ed, [], sin_texto=2, identidad=False)), 4)


if __name__ == "__main__":
    unittest.main()
