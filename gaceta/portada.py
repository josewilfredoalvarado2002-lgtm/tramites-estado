"""Lectura de las páginas del PDF por posición: orden de columnas, recuadro del sumario e identidad impresa.

Completa a sonda.texto_columnas, que tenía dos pérdidas de texto:
  1. En la primera página, el recuadro del sumario se quitaba por el orden del texto y se llevaba el inicio del primer
     acto cuando los dos estaban a la misma altura. Aquí el recuadro se ubica por sus coordenadas.
  2. Un bloque que empezaba a la altura de otro de ancho completo quedaba fuera (se perdían encabezados y tablas).
     La página se lee de la segunda manera solo si la primera dejó palabras fuera.
Las funciones trabajan con datos simples; solo paginas_documento e identidad_documento reciben el documento de pymupdf.
"""
import datetime as dt
import re
from collections import Counter

from .sonda import texto_columnas

MESES = {m: i for i, m in enumerate("ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE "
                                    "DICIEMBRE".split(), 1)}
DIAS = {"LUNES": 0, "MARTES": 1, "MIERCOLES": 2, "JUEVES": 3, "VIERNES": 4, "SABADO": 5, "DOMINGO": 6}
RE_CAB = re.compile(r"TEGUCIGALPA, M\. ?D\. ?C\., (\d{1,2}) DE ([A-Z]+) DEL? (\d{4})\D{0,20}?NO\. ?(\d\d)[,.]?(\d{3})")


def columnas(bloques, ancho):
    """bloques: (x0, y0, x1, y1, texto). Los de ancho completo en su lugar y, entre ellos, primero la columna
    izquierda y luego la derecha. Ningún bloque queda fuera."""
    mitad = ancho / 2
    anchos = [b for b in bloques if b[0] < mitad - 20 and b[2] > mitad + 20]
    resto = sorted((b for b in bloques if b not in anchos), key=lambda b: b[1])
    izq = [b for b in resto if (b[0] + b[2]) / 2 < mitad]
    der = [b for b in resto if (b[0] + b[2]) / 2 >= mitad]
    salida = []
    for corte in sorted(anchos, key=lambda b: b[1]) + [None]:
        hasta = corte[1] if corte else float("inf")
        for col in (izq, der):
            while col and col[0][1] < hasta:
                salida.append(col.pop(0)[4])
        if corte:
            salida.append(corte[4])
    return "\n".join(salida)


def recuadro(lineas, ancho):
    """lineas: (bloque, (x0, y0, x1, y1), texto). Devuelve el rectángulo del sumario, desde «SUMARIO» (o «Sección A»)
    hasta «Desprendible para su comodidad» y solo en esa mitad de la página. None si no se ubica con certeza."""
    mitad = ancho / 2
    fin = next((b for _, b, t in lineas if t.startswith("Desprendible para su comodidad")), None)
    if fin is None:
        return None
    derecha = (fin[0] + fin[2]) / 2 >= mitad

    def en_lado(b):
        return ((b[0] + b[2]) / 2 >= mitad) == derecha

    ini = next((b for _, b, t in lineas if re.fullmatch(r"S ?U ?M ?A ?R ?I ?O", t)), None)
    if ini is None:
        arriba = [b for _, b, t in lineas if re.fullmatch(r"Secci[óo]n\s+A", t) and en_lado(b) and b[3] < fin[1]]
        ini = max(arriba, key=lambda b: b[1]) if arriba else None
    if ini is None or not en_lado(ini) or ini[1] > fin[1]:
        return None
    return (mitad if derecha else 0, ini[1] - 2, ancho if derecha else mitad, fin[3] + 2)


def primera_pagina(lineas, ancho):
    """Texto de la primera página sin el recuadro del sumario. None si el recuadro no se ubicó."""
    r = recuadro(lineas, ancho)
    return None if r is None else por_lineas(lineas, ancho, r)


def por_lineas(lineas, ancho, r=None):
    """Texto en orden de columnas a partir de los renglones, sin lo que esté dentro del rectángulo r."""
    trozos, previo = [], None
    for n, b, t in lineas:
        if r and r[0] <= (b[0] + b[2]) / 2 <= r[2] and r[1] <= (b[1] + b[3]) / 2 <= r[3]:
            previo = None
            continue
        # el lector junta en un bloque renglones de las dos columnas: se separan por lado
        lado = 0 if b[2] <= ancho / 2 + 20 else 1 if b[0] >= ancho / 2 - 20 else 2
        if (n, lado) != previo:
            trozos.append([*b, []])
            previo = (n, lado)
        q = trozos[-1]
        q[0], q[1], q[2], q[3] = min(q[0], b[0]), min(q[1], b[1]), max(q[2], b[2]), max(q[3], b[3])
        q[4].append(t)
    return columnas([(*q[:4], "\n".join(q[4])) for q in trozos], ancho)


def _plano(texto):
    return re.sub(r"\s+", " ", texto.upper().translate(str.maketrans("ÁÉÍÓÚ", "AEIOU")))


def _fecha(dia, mes, anio):
    try:
        return dt.date(int(anio), MESES[mes], int(dia))
    except (KeyError, ValueError):
        return None


def identidad_impresa(textos):
    """Número y fecha que imprime la edición. textos: el de cada página. Solo devuelve un dato cuando la portada
    y los encabezados de página coinciden y el día de la semana corresponde a la fecha; si no, None en ese dato."""
    portada = _plano(textos[0]) if textos else ""
    fecha = numero = None
    m = re.search(r"\b(" + "|".join(DIAS) + r"),?\s*(\d{1,2}) ?(?:DE)? ?([A-Z]+)\s*,?\s*(?:DEL?)? ?(\d ?\d ?\d ?\d)", portada)
    if m:
        f = _fecha(m.group(2), m.group(3), m.group(4).replace(" ", ""))
        if f and f.weekday() == DIAS[m.group(1)]:
            fecha = f.isoformat()
    m = re.search(r"NUM\.? ?(\d\d)[,. ]*(\d{3})\b", portada)
    if m:
        numero = int(m.group(1) + m.group(2))
    fechas, numeros = Counter(), Counter()
    for t in textos:
        for d, mes, a, n1, n2 in RE_CAB.findall(_plano(t)):
            numeros[int(n1 + n2)] += 1
            f = _fecha(d, mes, a)
            if f:
                fechas[f.isoformat()] += 1
    if not fechas or fechas.most_common(1)[0][0] != fecha:
        fecha = None
    if not numeros or numeros.most_common(1)[0][0] != numero:
        numero = None
    return {"numero": numero, "fecha": fecha}


def lineas_pagina(pagina):
    salida = []
    for b in pagina.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            t = "".join(s["text"] for s in ln["spans"]).strip()
            if t:
                salida.append((b["number"], tuple(ln["bbox"]), t))
    return salida


def _palabras(t):
    return Counter(re.findall(r"\w{3,}", t))


def paginas_documento(doc, ocr=None):
    """Texto de cada página del documento, listo para texto.limpiar_paginas. ocr: {índice de página: renglones} para
    las páginas que son una imagen, con el mismo formato de lineas_pagina."""
    paginas = []
    for i, p in enumerate(doc):
        if ocr and i in ocr:
            t = primera_pagina(ocr[i], p.rect.width) if i == 0 else None
            paginas.append(t if t is not None else por_lineas(ocr[i], p.rect.width))
            continue
        t = primera_pagina(lineas_pagina(p), p.rect.width) if i == 0 else None
        if t is None:
            t = texto_columnas(p)
            if _palabras(p.get_text()) - _palabras(t):      # la lectura por columnas dejó texto fuera
                t = columnas([(*b[:4], b[4].strip()) for b in p.get_text("blocks") if b[6] == 0 and b[4].strip()], p.rect.width)
        paginas.append(t)
    return paginas


def identidad_documento(doc):
    return identidad_impresa([p.get_text() for p in doc])
