"""Pruebas de la limpieza y separación por acto con el texto real guardado por la sonda."""
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gaceta import texto as T

SONDA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gaceta_sonda")


def cargar(carpeta):
    d = os.path.join(SONDA, carpeta)
    with open(os.path.join(d, "info.json"), encoding="utf-8") as f:
        ed = json.load(f)["edicion"]
    with open(os.path.join(d, "pymupdf_columnas.txt"), encoding="utf-8") as f:
        pags = re.split(r"\n===== Página \d+ =====\n", f.read())[1:]
    reng, res = T.limpiar_paginas(pags)
    return ed, reng, res, T.separar_actos(reng, ed["sumario"])


@unittest.skipUnless(os.path.isdir(os.path.join(SONDA, "20261002_37261")), "sin datos de la sonda")
class Gaceta(unittest.TestCase):
    def test_octubre_2026_coincide_con_el_sumario(self):
        ed, reng, res, actos = cargar("20261002_37261")
        self.assertEqual((res["paginas_a"], res["paginas_b"]), (48, 20))
        self.assertEqual([(a["tipo"], a["numero"], a["paginas"]) for a in actos],
                         [("Acuerdo", "047-DP-2026", "A. 1 - 3"), ("Acuerdo", "053-DP-2026", "A. 3 - 30"),
                          ("Decreto", "196-2026", "A. 30 - 34"), ("Certificación", "", "A. 35 - 48")])
        self.assertEqual(actos[0]["emisor"], "Poder Ejecutivo")
        self.assertEqual(actos[3]["emisor"], "Instituto Nacional de Migración INM")

    def test_sin_encabezados_de_pagina_ni_sumario(self):
        for carpeta in sorted(os.listdir(SONDA)):
            if not carpeta[:1].isdigit():
                continue
            _, reng, _, actos = cargar(carpeta)
            todo = "\n".join(p for a in actos for p in a["parrafos"])
            for malo in ("Acuerdos y Leyes", "Avisos Legales", "Desprendible para su comodidad",
                         "REPÚBLICA DE HONDURAS - TEGUCIGALPA", "DECANO DE LA PRENSA"):
                self.assertNotIn(malo, todo, f"{carpeta}: quedó '{malo}'")
            self.assertFalse(any(x in ("A.", "B.", "La Gaceta") for _, x in reng), carpeta)

    def test_parrafos_corridos(self):
        _, _, _, actos = cargar("20261002_37261")
        p = actos[0]["parrafos"]
        self.assertTrue(p[1].startswith("CONSIDERANDO: Que de conformidad") and p[1].endswith("conforme a ley."))
        self.assertTrue(p[2].endswith("él les confíe."))  # párrafo cortado por el sumario y por la columna
        self.assertTrue(any(x.startswith("4. Preparar y/o aprobar") for x in p))

    def test_otras_epocas(self):
        self.assertEqual(len(cargar("20110103_32406")[3]), 21)
        a = cargar("20230102_36118")[3]
        self.assertEqual([(x["tipo"], x["numero"]) for x in a], [("Resolución", "1097-2022")])
        a = cargar("20180102_34531")[3]  # el encabezado no viene en el texto: se rotula con el sumario
        self.assertEqual((a[0]["numero"], a[0]["titulo"]), ("PCM-078-2017", ""))
        self.assertIn("Según el sumario de La Gaceta", T.nota_acto(cargar("20180102_34531")[0], a[0], "2026-11-09"))

    def test_nota_con_marcadores(self):
        ed, _, res, actos = cargar("20261005_37262")
        n = T.nota_acto(ed, actos[0], "2026-11-09")
        self.assertIn(T.INICIO, n)
        self.assertTrue(n.rstrip().endswith("## Notas propias"))
        self.assertIn("#### Artículo 1", n)
        usadas = set()
        rutas = [T.ruta_acto(ed, a, usadas) for a in actos]
        self.assertEqual(rutas[0], "11 Normativa/Decretos/2026/Decreto 176-2026 (Gaceta 37262).md")
        self.assertIn(rutas[0][:-3], T.nota_edicion(ed, actos, rutas, res, "2026-11-09"))


class Encabezados(unittest.TestCase):
    def test_encabezado_sin_la_palabra_numero(self):
        for x in ("DECRETO 198-2026", "ACUERDO EJECUTIVO 400-2026", "DECRETO No. 196-2026", "ACUERDO NÚMERO 1632"):
            reng = [(1, x), (1, "EL CONGRESO NACIONAL,"), (1, "CONSIDERANDO: Que algo.")]
            self.assertEqual(len(T.separar_actos(reng, [])), 1, x)
        for x in ("DECRETO LEGISLATIVO", "ACUERDO DE PAZ", "RESOLUCIÓN 2026"):
            reng = [(1, x), (1, "EL CONGRESO NACIONAL,"), (1, "CONSIDERANDO: Que algo. " * 20)]
            self.assertEqual(T.separar_actos(reng, [])[0]["tipo"], "Otro acto", x)

    def test_numero_con_dos_puntos_y_con_numeral(self):
        for x, n in (("ACUERDO NÚMERO: 197-A", "197-A"), ("ACUERDO INHGEOMIN # 04/2017", "04/2017")):
            self.assertEqual(T.separar_actos([(1, x), (1, "EL SECRETARIO DE ESTADO"), (1, "ACUERDA:")], [])[0]["numero"], n)

    def test_solo_cifras_cuenta_si_lo_anuncia_el_sumario(self):
        reng = [(1, "ACUERDO 0141"), (1, "20 de abril del 2017"), (1, "EL SECRETARIO DE ESTADO"), (1, "CONSIDERANDO: Que algo. " * 20)]
        self.assertEqual(T.separar_actos(reng, ["SECRETARIA DE INFRAESTRUCTURA Acuerdo 0141"])[0]["numero"], "0141")
        self.assertEqual(T.separar_actos(reng, [])[0]["tipo"], "Otro acto")

    def test_la_delegacion_de_quien_firma_no_es_un_acto(self):
        reng = [(1, "ACUERDO No. 108-2017"), (1, "EL SECRETARIO DE ESTADO"), (1, "ACUERDA:"), (2, "SECRETARIO GENERAL INTERINO"),
                (2, "ACUERDO DELEGACIÓN 024-2016"), (3, "EL CONGRESO NACIONAL,")]
        self.assertEqual([a["numero"] for a in T.separar_actos(reng, [])], ["108-2017"])

    def test_lo_que_precede_al_primer_encabezado_no_se_pierde(self):
        reng = [(1, "EMPRESA NACIONAL DE ARTES GRÁFICAS"), (1, "SÁBADO 21 DE JULIO DEL 2018. NUM. 34,698"), (1, "Sección A"),
                (1, "El Infrascrito, Secretario General, CERTIFICA:"), (1, "RESOLUCIÓN No. 111-2018"), (1, "LA SECRETARÍA DE ESTADO")]
        a = T.separar_actos(reng, [])[0]
        self.assertEqual(a["parrafos"][0], "El Infrascrito, Secretario General, CERTIFICA:")

    def test_la_fe_de_errata_no_es_parte_del_acto_anterior(self):
        r = [(17, x) for x in ("DECRETO EJECUTIVO No. 208-2017", "EL PRESIDENTE CONSTITUCIONAL DE LA REPÚBLICA", "CONSIDERANDO: Que procede.",
                               "FE DE ERRATA", "En La Gaceta número 34,335 se omitieron tres Considerandos del Acuerdo Ejecutivo No. 54-2017.")]
        a = T.separar_actos(r, ["Decreto Ejecutivo No. 208-2017"])
        self.assertEqual([(x["tipo"], x["numero"], x["titulo"]) for x in a], [("Decreto", "208-2017", "DECRETO EJECUTIVO No. 208-2017"), ("Otro acto", "", "FE DE ERRATA")])
        self.assertNotIn("34,335", " ".join(a[0]["parrafos"]))

    def test_la_convocatoria_que_sigue_a_la_fe_de_errata_es_otro_acto(self):
        r = [(12, x) for x in ("FE DE ERRATA", "En la Edición No. 35,980 se agregó un numeral repetido.", "PRIMER SECRETARIO", "Congreso Nacional",
                               "República de Honduras", "CONVOCATORIA", "Dando cumplimiento al Decreto No. 74-2022, se convoca.")]
        a = T.separar_actos(r, ["CONGRESO NACIONALFe de ErrataConvocatoria"])
        self.assertEqual([x["titulo"] for x in a], ["FE DE ERRATA", "CONVOCATORIA"])
        self.assertNotIn("convoca", " ".join(a[0]["parrafos"]))

    def test_numero_con_varias_siglas(self):
        r = [(1, "ACUERDO-DDM-COPECO-001-2022"), (1, "Secretaría de Estado en uso de sus facultades."), (1, "CONSIDERANDO: Que procede.")]
        self.assertEqual([x["numero"] for x in T.separar_actos(r, [])], ["DDM-COPECO-001-2022"])

    def test_membrete_del_siguiente_emisor_no_queda_al_pie_del_acto(self):
        r = [(7, x) for x in ("ACUERDO STSS-277-2022", "LA SECRETARIA DE ESTADO", "ACUERDA: Nombrar.", "SECRETARIA GENERAL", "Poder Judicial",
                              "Honduras", "Corte Suprema de Justicia", "ACUERDO CSJ-3-2022", "REGLAMENTO", "CONSIDERANDO: Que procede.")]
        a = T.separar_actos(r, [])
        self.assertTrue(a[0]["parrafos"][-1].endswith("SECRETARIA GENERAL"))
        self.assertEqual(a[1]["emisor"], "Corte Suprema de Justicia")

    def test_encabezado_repetido_en_la_hoja_de_firmas(self):
        r = [(1, "DECRETO No. 81-2026"), (1, "EL CONGRESO NACIONAL,"), (1, "CONSIDERANDO: Que procede. " * 10), (2108, "DECRETO No.81-2026"),
             (2108, "Dado en la ciudad de Tegucigalpa, en el Salón de Sesiones del Congreso Nacional. " * 4)]
        a = T.separar_actos(r, ["Decreto No. 81-2026"])
        self.assertEqual([x["paginas"] for x in a], ["A. 1 - 2108"])

    def test_siglas_solo_al_principio_de_la_lista(self):
        s = ["COMISIÓN REGULADORA DE ENERGÍA ELÉCTRICA CREE Acuerdos CREE Nos. 60-2026, 61-2026"]
        r = [(1, "ACUERDO CREE-60-2026"), (1, "Comisión Reguladora"), (1, "Texto del primero."), (2, "ACUERDO CREE-61-2026"),
             (2, "Comisión Reguladora"), (2, "Texto del segundo.")]
        self.assertEqual([x["numero"] for x in T.separar_actos(r, s)], ["CREE-60-2026", "CREE-61-2026"])

    def test_emisor_en_dos_renglones_con_coma(self):
        r = [(1, "ACUERDO No. 21-2016"), (1, "EL SECRETARIO DE ESTADO"), (1, "Texto del primero."), (1, "Secretario General"),
             (1, "________"), (1, "Secretaría de Derechos"), (1, "Humanos, Justicia,"), (1, "Gobernación y"), (1, "Descentralización"), (1, "ACUERDO No. 22-2016"),
             (1, "EL SECRETARIO DE ESTADO"), (1, "Texto del segundo.")]
        a = T.separar_actos(r, [])
        self.assertEqual(a[1]["emisor"], "Secretaría de Derechos Humanos, Justicia, Gobernación y Descentralización")
        self.assertEqual(" ".join(a[0]["parrafos"]), "EL SECRETARIO DE ESTADO Texto del primero. Secretario General")

    def test_quita_el_descargo_de_la_enag(self):
        lin = ["JOSÉ ANTONIO GALDAMES", "LA EMPRESA NACIONAL DE ARTES GRÁFICAS", "No es responsable del contenido de las", "publicaciones, en todos los casos la misma es fiel",
               "con el original que recibimos para el", "propósito."]
        self.assertEqual(T.quitar_anuncios(lin), lin[:1])
        self.assertEqual(T.quitar_anuncios(lin + ["ACUERDO No. 5-2015"]), [lin[0], "ACUERDO No. 5-2015"])

    def test_cuadro(self):
        p = T.parrafos(["se aprueba el cuadro", "| No | Monto |", "| 1 | 40.00 |", "Total |", "| 2 |"])
        self.assertEqual(p, ["se aprueba el cuadro", "| No | Monto |\n| 1 | 40.00 |", "Total |", "| 2 |"])
        self.assertIn("| No | Monto |\n| --- | --- |\n| 1 | 40.00 |", T._cuerpo_texto(p))

    def test_paginas_en_imagen(self):
        actos = [{"paginas": "A. 1 - 2"}, {"paginas": "A. 3 - 9"}]
        self.assertIn("(A. 3 - 5 y A. 7)", T.avisar_imagenes(actos, [3, 4, 5, 7]))
        self.assertNotIn("aviso", actos[0])
        self.assertIn("no está copiado", actos[1]["aviso"])
        self.assertEqual(T.avisar_imagenes(actos, None), "")

    def test_quita_anuncios(self):
        acto = ["SEGUNDO: Hacer las transcripciones de ley.", "COMUNÍQUESE:"]
        servicios = ["La EMPRESA NACIONAL DE", "ARTES GRÁFICAS le ofrece los", "siguientes servicios:", "LIBROS", "REVISTAS."]
        marca = ["1/ Solicitud: 41583-2011", "2/ Fecha de presentación: 13-Dic.-2011", "3/ Solicitud de registro de: MARCA DE SERVICIO", "A.- TITULAR"]
        self.assertEqual(T.quitar_anuncios(acto + servicios), acto)
        self.assertEqual(T.quitar_anuncios(servicios + acto), acto)
        self.assertEqual(T.quitar_anuncios(acto + marca), acto)
        self.assertEqual(T.quitar_anuncios(acto + ["Avance", "Próxima Edición", "Suplementos", "1) Acuerda: Que el período"]), acto)
        self.assertEqual(T.quitar_anuncios(acto + ["Avance", "1) Acuerda:", "CENTROS DE DISTRIBUCIÓN:"]), acto)
        # si después de la marca viene un acto, no se corta; «Avance» como título de un cuadro tampoco
        self.assertEqual(T.quitar_anuncios(marca + ["ACUERDO No. 12-2012"] + acto), marca + ["ACUERDO No. 12-2012"] + acto)
        self.assertEqual(T.quitar_anuncios(["Avance", "Físico y financiero"] + acto), ["Avance", "Físico y financiero"] + acto)

    def test_quita_avisos_al_pie(self):
        acto = ["mil quince.", "CARLOS RODRÍGUEZ", "SECRETARIO ADJUNTO"]
        aviso = ["JUZGADO DE LETRAS CIVIL", "AVISO", "El infrascrito, Secretario, hace saber:", "12 S. 2015"]
        self.assertEqual(T.quitar_avisos(acto + aviso), acto)
        self.assertEqual(T.quitar_avisos(acto + aviso[:-1] + ["1, 15 F. y 1 M. 2012", "_______"]), acto + ["_______"])
        # sin sello, con un acto en medio o a mitad de una frase, no se toca
        for lin in (acto + aviso[:-1], acto + aviso[:-1] + ["ACUERDO No. 12-2012"] + aviso[-1:], ["según resolvió el", "JUZGADO DE LETRAS CIVIL", "en su fallo", "12 S. 2015"]):
            self.assertEqual(T.quitar_avisos(lin), lin)

    def test_aviso_que_ocupa_toda_la_pagina(self):
        cab = "REPÚBLICA DE HONDURAS - TEGUCIGALPA, M. D. C., 21 DE ABRIL DEL 2017 No. 34,319"
        aviso = ["Aviso de Licitación Pública Internacional", "La Empresa Nacional Portuaria invita a las empresas", "Gerente General", "21 A. 2017", "2"]
        self.assertEqual(T.quitar_avisos([cab] + aviso), [cab])
        for sello in ("24 A. 10y25 M. 2017..", "15 J. 2016.", "2 M. 2017"):
            self.assertTrue(T.RE_SELLO.fullmatch(sello), sello)
        for texto in ("5 de mayo de 2017", "Acta 2 de 2017", "2017"):
            self.assertFalse(T.RE_SELLO.fullmatch(texto), texto)

    def test_encabezado_de_pagina_partido(self):
        cab = ["REPÚBLICA DE HONDURAS - TEGUCIGALPA, M. D. C., 27 DE JUNIO DEL 2016", "No. 34,070", "SecciónA Acuerdos y Leyes",
               "La Gaceta REPÚBLICA DE HONDURAS - TEGUCIGALPA, M. D.C., 4DE MAYO DEL 2017 No. 34,329", "REPÚBLICA DE HONDURAS - TEGUCIGALPA, M. D. C.,"]
        reng, _ = T.limpiar_paginas(["LUNES 27 DE JUNIO DEL 2016. NUM. 34,070\nTexto uno", "\n".join(cab + ["publicado en La Gaceta", "No. 33,403", "Texto dos"])])
        self.assertEqual([x for _, x in reng], ["Texto uno", "publicado en La Gaceta", "No. 33,403", "Texto dos"])

    def test_indices_en_arbol(self):
        n = T.notas_indice([("2026-10-02", 37261, "11 Normativa/La Gaceta/2026/La Gaceta 37261 (2026-10-02).md", 4)])
        self.assertEqual(sorted(n), ["11 Normativa/La Gaceta/2026/2026-10 Octubre.md", "11 Normativa/La Gaceta/La Gaceta 2026.md",
                                     "11 Normativa/Índice de normativa.md"])
        self.assertIn("La Gaceta 2026]]", n["11 Normativa/Índice de normativa.md"])
        self.assertNotIn("37261", n["11 Normativa/Índice de normativa.md"])
        self.assertIn("La Gaceta 37261]]", n["11 Normativa/La Gaceta/2026/2026-10 Octubre.md"])


if __name__ == "__main__":
    unittest.main()
