"""Pruebas del lector de la AMDC (sin conexión)."""
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "sitios"))
import amdc as A  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402
from nucleo import Ficha  # noqa: E402

PANEL = """<html><body><div class="entry-content"><h1>Dependencia</h1><!-- nota interna -->
<div class="wpsm_panel-group">
<div class="wpsm_panel"><span class="ac_title_class">II. CONSTANCIA X</span><div class="wpsm_panel-body">
<ol start="3"><li>Copia de DNI<ul><li>Del dueño</li></ul></li><li>Pago de L. 200.00</li></ol>
<p>REQUISITOS PARA LIBROS DE ACTAS:</p><ol><li>Solicitud</li><li>Libro foliado</li></ol>
<a href="/f.pdf">Descargar formulario</a></div></div>
<div class="wpsm_panel"><span class="ac_title_class">DENUNCIA</span><div class="wpsm_panel-body">No va</div></div>
</div><div><span>Vivienda</span><span>L. 400.00</span></div></div></body></html>"""


class Lector(unittest.TestCase):
    def setUp(self):
        self.items, self.general, _ = A._acordeon(BeautifulSoup(PANEL, "html.parser"), "https://amdc.hn/x/", "DENUNCIA",
                                                  {"REQUISITOS PARA LIBROS DE ACTAS": "LIBROS DE ACTAS"})

    def test_un_tramite_por_panel_y_el_que_va_dentro(self):
        self.assertEqual([t for t, _, _ in self.items], ["II. CONSTANCIA X", "LIBROS DE ACTAS"])
        self.assertIn("REQUISITOS PARA LIBROS DE ACTAS", self.items[0][1])   # el panel conserva todo su texto

    def test_numeracion_y_subniveles_del_sitio(self):
        self.assertEqual(self.items[0][1]["Contenido"], "3. Copia de DNI\n    - Del dueño\n4. Pago de L. 200.00")

    def test_numero_repetido_y_parrafos_dentro_de_un_punto(self):
        nodo = BeautifulSoup("<ol><li>1. Nota\r\n\r\n2. Croquis</li><li>2. Otro</li></ol>", "html.parser")
        self.assertEqual(A.texto_fiel(nodo), "1. Nota\n    2. Croquis\n2. Otro")

    def test_tarifa_en_un_renglon_y_sin_comentarios(self):
        self.assertEqual(self.general, "Vivienda: L. 400.00")

    def test_el_formulario_se_enlaza_y_no_se_copia_en_el_texto(self):
        self.assertEqual(self.items[0][2], [("Descargar formulario", "https://amdc.hn/f.pdf")])
        self.assertNotIn("Descargar", str(self.items[0][1]))

    def test_dice_lo_que_no_consta(self):
        f = A._ficha("AMDC", "https://amdc.hn/x/", "Dep", *self.items[0][:2])
        self.assertEqual((f.titulo, f.falta(), f.relevante()), ("CONSTANCIA X", ["tiempo de respuesta"], True))
        solo = A._ficha("AMDC", "https://amdc.hn/x/", "Dep", "SOLICITUD Y", {})
        self.assertEqual(solo.falta(), ["requisitos", "costo", "tiempo de respuesta"])

    def test_las_demas_fichas_siguen_igual(self):
        self.assertFalse(Ficha(siglas="SAR", id_local="1", titulo="t", url_ficha="u").relevante())


if __name__ == "__main__":
    unittest.main()
