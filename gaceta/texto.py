"""Limpieza del texto de La Gaceta y separación por acto. Solo texto: no descarga ni lee PDF.

Entrada: el texto de cada página tal como lo entrega gaceta.sonda.texto_columnas (columna izquierda
y luego derecha). Salida: los actos de la Sección A con su texto corrido, sin encabezados de página,
sin el recuadro del sumario y sin la Sección B. Nada se resume ni se completa: lo que no aparece en
la fuente se escribe "No consta en la fuente".
"""
import hashlib
import re

NO_CONSTA = "No consta en la fuente"
INICIO, FIN = "<!-- portal:inicio -->", "<!-- portal:fin -->"
CARPETA = "11 Normativa"
MAYUS = "A-ZÁÉÍÓÚÑÜ"

RE_CAB = re.compile(
    r"^(?:L?a Gaceta|Secci[óo]n\s*[“\"]A-\d[”\"]|Secci[óo]n\s*[AB]\s+(?:Acuerdos y Leyes|Avisos Legales)"
    r"|(?:La Gaceta )?REP[ÚU]BLICA\s+DE\s+HONDURAS\s*-\s*TEGUCIGALPA.{0,70}No\.\s*[\d,. ]+\S{0,4}"
    # en las páginas escaneadas el número va en otro renglón, o la fecha no se leyó
    r"|REP[ÚU]BLICA\s+DE\s+HONDURAS\s*-\s*TEGUCIGALPA(?:, ?M[. ]*(?:D[. ]*)?(?:C[., ]*)?(?:La Gaceta)?(?:\d+ ?DE ?[A-Z]+ ?DEL? ?\d*)?)?)$")
RE_SEC_B = re.compile(r"^Secci[óo]n\s+B\W+Avisos Legales")
RE_ACTO = re.compile(
    # «ACUERDO DELEGACIÓN 024-2016» al pie de una firma cita la delegación de quien firma: no es un acto
    rf"^(?!ACUERDO DELEGACI)(?:CERTIFICACI[ÓO]N,?\s+)?(DECRETO|ACUERDO|RESOLUCI[ÓO]N|CERTIFICACI[ÓO]N)"
    # calificativo: EJECUTIVO, MINISTERIAL, C.G., S.D.N., /SENASA... (palabras completas, nunca NÚMERO)
    rf"((?:[ /](?!N[ÚU]MERO\b|No\b)[{MAYUS}][{MAYUS}.]*(?=[\s/]|$)){{0,3}})\s*[-–]?\s*"
    rf"(No\.?|N[ÚU]MERO(?:\s+No\.?|\s?:)?|N[°º]\.?|\#)?[\s.\-–]*"
    # número: 034-2023, SEN-026-2021, PCM 20-2025, PCM- 055-2020, J.D. 001-05-02-2020
    rf"((?:[A-Z][A-Z.]*(?:-\s?|\s)(?=\d))?[A-Z0-9][\w\-/]*(?:\.\d+)?)\s*"
    rf"(?:[.\-]+(?:\s*Sesi[óo]n.*)?)?(?:\s+DEL?\s+[{MAYUS} ]+)?$")
RE_NUM_SOLO = re.compile(r"(?:[A-Z][A-Z.]*-){0,3}\d\w*[-/][\w\-/]*\d")


def numero_acto(m):
    """Número del encabezado normalizado: «PCM 20-2025» y «PCM- 20-2025» -> «PCM-20-2025»."""
    return re.sub(r"(?<=[A-Z.])(?:-\s|\s)(?=\d)", "-", m.group(4)).rstrip(".-")


RE_PEGADO = re.compile(r"(?<=\d)(?=[A-ZÁÉÍÓÚ]{4,}|[A-Z][a-z])")      # «111-2018SECRETARÍA»: el portal pegó lo que sigue
RE_ERRATA = re.compile(r"^FES? DE ERRATAS?\.?$")
RE_CERT = re.compile(r"^CERTIFICACI[ÓO]N\.?$")
RE_SUSCRITO = re.compile(r"^(?:El|La)\s+(?:infrascrit|suscrit)[oa]")
RE_SUM = re.compile(r"(Decreto|Acuerdo|Resoluci[óo]n|Certificaci[óo]n)[\w ]*?\s(?:No\.?|N[úu]mero)\s*([A-Z0-9][\w\-/]*)")
RE_MARCA = re.compile(r"(?:\d{1,3}[.)]|[a-zñ][.)]|[•●▪■])")
RE_FILA = re.compile(r"\| .*\|")       # fila de un cuadro leído celda por celda (gaceta/cotejar.py, carpeta de OCR)
RE_AUTORIDAD = re.compile(rf"^(?:(?:EL|LA|LOS|LAS) [{MAYUS}]{{3,}}|CONSIDERANDO|RESULTA)")
RE_EMISOR = re.compile(
    r"^(?:Poder|Presidencia|Secretar[íi]a|Instituto|Banco|Comisi[óo]n|Direcci[óo]n|Corte|Tribunal|Ministerio"
    r"|Congreso|Empresa|Servicio|Consejo|Procuradur[íi]a|Agencia|Superintendencia|Universidad|Municipalidad"
    r"|Alcald[íi]a|Registro|Fondo|Administraci[óo]n|Patronato|Aduanas)\b")
RE_ARRANQUE = re.compile(
    rf"^(?:CONSIDERANDO|POR TANTO|Por Tanto|ART[ÍI]CULO|Art[íi]culo|ACUERDA|A C U E R D A|DECRETA|D E C R E T A"
    rf"|RESUELVE|R E S U E L V E|PRIMERO|SEGUNDO|TERCERO|CUARTO|QUINTO|SEXTO|S[ÉE]PTIMO|OCTAVO|NOVENO|D[ÉE]CIMO"
    rf"|COMUN[ÍI]QUESE|PUBL[ÍI]QUESE|NOTIF[ÍI]QUESE|C[ÚU]MPLASE|Dado\s+en|CAP[ÍI]TULO|T[ÍI]TULO|SECCI[ÓO]N|CL[ÁA]USULA"
    rf"|[•●▪■\-–]\s|\d{{1,3}}[.)]\s|\d{{1,3}}\.\d{{1,3}}\.?\s|[a-zñ][.)]\s|[IVXL]{{1,5}}[.)]\s|\(\w{{1,3}}\)\s)")
RE_ARTICULO = re.compile(r"^(ART[ÍI]CULO|Art[íi]culo)\s+(\d+[\w\-]*|[A-ZÁÉÍÓÚ]{3,})\s*[.:\-–°º]")
TIPOS = {"DECRETO": ("Decreto", "Decretos"), "ACUERDO": ("Acuerdo", "Acuerdos"),
         "RESOLUCION": ("Resolución", "Resoluciones"), "CERTIFICACION": ("Certificación", "Certificaciones")}


def _sin_tildes(s):
    return s.translate(str.maketrans("ÁÉÍÓÚáéíóú", "AEIOUaeiou"))


def _compacto(s):
    return re.sub(r"[\s.]+", "", _sin_tildes(s or "")).upper()


RE_SERVICIO = re.compile(r"(?:LIBROS|FOLLETOS|TRIFOLIOS|FORMAS CONTINUAS|AFICHES|FACTURAS|REVISTAS|TARJETAS DE PRESENTACI[ÓO]N"
                         r"|CAR[ÁA]TULAS DE ESCRITURAS|CALENDARIOS|EMPASTES DE LIBROS|[\s.]+)+")


RE_SELLO = re.compile(r"\d{1,2}(?:, ?\d{1,2})* ?[A-Z]{1,2}\.?(?:,? ?(?:y ?)?\d{1,2}(?:(?:, ?| ?y ?)\d{1,2})* ?[A-Z]{1,2}\.)* ?(?:19|20)\d\d\.{0,2}")
RE_AVISO = re.compile(r"(?:AVISO(?: DE [A-ZÁÉÍÓÚÑ ,]+)?|Aviso de Licitaci[óo]n.{0,40}|JUZGADO DE LETRAS[A-ZÁÉÍÓÚÑ ,]*|CONVOCATORIA"
                      r"|LICITACI[ÓO]N P[ÚU]BLICA(?: (?:NACIONAL|INTERNACIONAL))?)[.:]?")


def quitar_avisos(lin):
    """Quita los avisos pagados que van al pie de una página de la Sección A, después de la firma de un acto: desde su título
    («AVISO», «JUZGADO DE LETRAS», «LICITACIÓN PÚBLICA») hasta el sello con las fechas de publicación («12 S. 2015»)."""
    for k, x in enumerate(lin):
        if not RE_AVISO.fullmatch(x):
            continue
        antes = lin[k - 1] if k else ""
        if antes and not (RE_CAB.match(antes) or antes == antes.upper() or re.match(r"(?:Secretari|Gerente|Director|Sub|Acuerdo|_)", antes)):
            continue
        sellos = [j for j in range(k + 1, len(lin)) if RE_SELLO.fullmatch(lin[j])]
        if sellos and not any(RE_ACTO.match(y) for y in lin[k:sellos[-1]]):
            return lin[:k] + [y for y in lin[sellos[-1] + 1:] if not re.fullmatch(r"\d", y)]
    return lin


def quitar_anuncios(lin):
    """Quita de una página lo que no es parte de ningún acto: la contraportada («Avance / Próxima Edición», que anuncia
    otra edición), el recuadro de servicios de la ENAG y las solicitudes de marcas que van en páginas sin rótulo de Sección B."""
    for k, x in enumerate(lin):
        sigue = " ".join(lin[k:k + 4])
        if re.fullmatch(r"Avance\.?", x) and (
                re.match(r"Avance\W+Pr[óo]xima Edici[óo]n", sigue) or any("CENTROS DE DISTRIBUCI" in y for y in lin[k:])):
            lin = lin[:k]
            break
    for k, x in enumerate(lin):
        m = re.match(r"LA EMPRESA NACIONAL DE ARTES GR[ÁA]FICAS le ofrece los siguientes servicios:", " ".join(lin[k:k + 4]), re.I)
        if m:
            fin, largo = k, 0
            while largo < m.end():
                largo += len(lin[fin]) + 1
                fin += 1
            while fin < len(lin) and RE_SERVICIO.fullmatch(lin[fin]):
                fin += 1
            lin = lin[:k] + lin[fin:]
            break
    for k, x in enumerate(lin):         # «... no es responsable del contenido de las publicaciones, en todos los casos la misma es fiel...»
        m = re.match(r"LA EMPRESA NACIONAL DE ARTES GR[ÁA]FICAS no es responsable del contenido de las publicaciones.{0,130}?prop[óo]sito\.?",
                     " ".join(lin[k:k + 8]), re.I)
        if m:
            fin, largo = k, 0
            while largo < m.end():
                largo += len(lin[fin]) + 1
                fin += 1
            lin = lin[:k] + lin[fin:]
            break
    k = next((k for k, x in enumerate(lin) if re.match(r"\W*(?:1\W*)?(?:No\. )?Solicitud: ?[\d-]+", x)
              and "olicitud de registro de:" in " ".join(lin[k:k + 6])), None)
    if k is not None and not any(RE_ACTO.match(x) for x in lin[k:]):
        lin = lin[:k]
    return quitar_avisos(lin)


def limpiar_paginas(paginas, imagenes=()):
    """paginas: lista de textos (uno por página del PDF). Devuelve la lista de renglones de la
    Sección A como (número de página A, renglón) y un resumen de páginas. imagenes: índices de las páginas que
    solo traen texto en el encabezado; el resumen dice cuáles son de la Sección A."""
    renglones, pag_a, pag_b, en_imagen = [], 0, 0, []
    n = next((m.group(1) + m.group(2) for t in paginas[:1] for m in re.finditer(r"NUM\.\s*(\d\d)[,. ]*(\d{3})\b", t)), None)
    numero = re.compile(rf"No\W+{n[:2]}[,.]{n[2:]}\.?") if n else None  # «No. 34,070» suelto en su renglón: es del encabezado
    for i, texto in enumerate(paginas):
        lin = [re.sub(r"[ \t ]+", " ", x).strip() for x in texto.split("\n")]
        lin = [x for x in lin if x]
        es_b = i > 0 and (any(RE_SEC_B.match(x) or RE_SEC_B.match(x + " " + y) for x, y in zip(lin, lin[1:] + [""])) or ("B." in lin and "A." not in lin))
        if es_b:
            pag_b += 1
            continue
        pag_a += 1
        if i in imagenes:
            en_imagen.append(pag_a)
        if i == 0:
            lin = _portada(lin)
        else:
            lin = _recuadro(lin, r"^DIARIO OFICIAL DE LA REP", r"^CENTRO C[ÍI]VICO GUBERNAMENTAL")
        k = next((k for k, x in enumerate(lin) if x.startswith("El Diario Oficial La Gaceta circula")), None)
        if k is not None and any("Suscripciones" in x for x in lin[k:k + 6]):
            lin = lin[:k]  # recuadro de suscripciones de la contraportada
        if i:
            lin = quitar_anuncios(lin)
        fuera = set()
        for k, x in enumerate(lin):
            if RE_CAB.match(x) or (i and numero and numero.fullmatch(x)):
                fuera.add(k)
            elif x in ("A.", "B."):
                fuera.add(k)
                for v in (k - 1, k + 1):
                    if 0 <= v < len(lin) and re.fullmatch(r"\d{1,4}", lin[v]):
                        fuera.add(v)
        renglones += [(pag_a, x) for k, x in enumerate(lin) if k not in fuera]
    return renglones, {"paginas_a": pag_a, "paginas_b": pag_b, **({"en_imagen": en_imagen} if en_imagen else {})}


def rangos(numeros):
    """[1, 2, 3, 7] -> «A. 1 - 3 y A. 7»."""
    tramos = []
    for n in sorted(numeros):
        if tramos and tramos[-1][1] == n - 1:
            tramos[-1][1] = n
        else:
            tramos.append([n, n])
    t = [f"A. {a}" if a == b else f"A. {a} - {b}" for a, b in tramos]
    return t[0] if len(t) == 1 else ", ".join(t[:-1]) + " y " + t[-1]


def _paginas_texto(n):
    return "Una página" if n == 1 else f"{n} páginas"


def avisar_imagenes(actos, en_imagen):
    """Pone en cada acto el aviso de las páginas suyas que son una imagen. Devuelve la frase para la edición, o ''."""
    if not en_imagen:
        return ""
    for a in actos:
        nums = [int(x) for x in re.findall(r"\d+", a["paginas"])]
        suyas = [n for n in en_imagen if nums and nums[0] <= n <= nums[-1]]
        if suyas:
            t = rangos(suyas)
            t = f" ({t})" if len(t) < 200 else ""
            propio = (f"{_paginas_texto(len(suyas))} de este acto{t} solo trae{'n' if len(suyas) > 1 else ''} una imagen o un documento "
                      "escaneado: ese contenido no está copiado aquí y hay que verlo en el PDF.")
            a["aviso"] = " ".join(x for x in (a.get("aviso"), propio) if x)
    t = rangos(en_imagen)
    return (f"{_paginas_texto(len(en_imagen))} de la Sección A" + (f" ({t})" if len(t) < 200 else "")
            + (" son imágenes" if len(en_imagen) > 1 else " es una imagen") + " y su contenido no está copiado en las notas")


def _recuadro(lin, ini, fin):
    a = next((k for k, x in enumerate(lin) if re.match(ini, x)), None)
    b = next((k for k, x in enumerate(lin) if re.match(fin, x)), None)
    if a is None or b is None or b < a:
        return lin
    return lin[:a] + lin[b + 1:]


def _portada(lin):
    """Quita de la primera página la cabecera del diario y el recuadro del sumario."""
    k = next((k for k, x in enumerate(lin) if re.search(r"NUM\.\s*[\d,. ]+$", x)), None)
    if k is not None:
        lin = lin[k + 1:]
    if lin and re.fullmatch(r"Secci[óo]n\s+A", lin[0]):
        lin = lin[1:]
    fin = next((k for k, x in enumerate(lin) if x.startswith("Desprendible para su comodidad")), None)
    if fin is not None:
        ini = next((k for k, x in enumerate(lin[:fin]) if re.fullmatch(r"SUMARIO|Secci[óo]n\s+A", x)), None)
        if ini is not None:
            lin = lin[:ini] + lin[fin + 1:]
    return lin


def _mayus(x):
    letras = [c for c in x if c.isalpha()]
    return len(letras) >= 3 and all(c.isupper() for c in letras)


def parrafos(lineas):
    """Une los renglones cortados por la columna en párrafos corridos."""
    out = []
    for x in lineas:
        if not out:
            out.append(x)
            continue
        p = out[-1]
        if RE_FILA.fullmatch(x) or p.startswith("| "):
            if RE_FILA.fullmatch(x) and p.startswith("| "):
                out[-1] = p + "\n" + x
            else:
                out.append(x)
            continue
        if RE_MARCA.fullmatch(p):  # marcador de lista solo en su renglón
            out[-1] = p + " " + x
            continue
        nuevo = bool(RE_ARRANQUE.match(x) or RE_ACTO.match(x) or RE_MARCA.fullmatch(x))
        if not nuevo and p[-1] in ".:;" and not x[0].islower():
            nuevo = True
        if not nuevo and _mayus(p) and not _mayus(x) and len(p) < 60 and p[-1] != "," and not x[0].islower():
            nuevo = True
        if not nuevo and _mayus(x) and not _mayus(p) and len(p) < 40 and p[-1] != ",":
            nuevo = True
        if re.fullmatch(r"(?:ART[ÍI]CULO|Art[íi]culo)\s+\S+?[.:\-–]*", p):
            nuevo = False
        if nuevo:
            out.append(x)
        elif re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]-$", p) and x[0].isalpha() and p[-2].isupper() == x[0].isupper():
            out[-1] = p[:-1] + x
        else:
            out[-1] = p + " " + x
    return out


def leer_sumario(sumario):
    """['PODER LEGISLATIVODecreto No. 196-2026', ...] -> [{'emisor', 'detalle'}]."""
    res = []
    for s in sumario or []:
        m = re.match(rf"^([{MAYUS} ,.\-()]+?)(?=[{MAYUS}][a-záéíóúñ])", s)
        res.append({"emisor": m.group(1).strip(" ,.-") if m else "", "detalle": s[m.end():].strip() if m else s})
    return res


RE_LARGO = re.compile(r"^((?:DECRETO|ACUERDO|RESOLUCI[ÓO]N)\b[^a-záéíóúñ]{0,40}?(?:No\.?|N[ÚU]MERO|N[°º]\.?)\s*"
                      r"[A-Z0-9][\w\-/.]*\d[A-Z\d-]*)\s*[.,]\s*[-–—]*\s*(\S.*)$")


def _encabezados(renglones, todo):
    """Normaliza «478 - 2011» y separa el encabezado cuando el texto sigue en el mismo renglón («RESOLUCIÓN No.
    247-2011. SECRETARÍA DE...»). Solo si ese número está en el sumario; si no, el renglón queda igual."""
    out = []
    for p, x in renglones:
        if re.match(r"(?:CERTIFICACI[ÓO]N,?\s+)?(?:DECRETO|ACUERDO|RESOLUCI[ÓO]N)\b", x) and not RE_ACTO.match(x):
            y = re.sub(r"(?<=\w)\s*[-–]\s*(?=\d)", "-", x) if len(x) < 90 else x
            m = RE_ACTO.match(y)
            if m and _compacto(numero_acto(m)) in todo:
                x = y
            else:
                n = RE_LARGO.match(y)
                m = RE_ACTO.match(n.group(1)) if n else None
                if m and len(_compacto(numero_acto(m))) > 4 and _compacto(numero_acto(m)) in todo:
                    out.append((p, n.group(1)))
                    x = n.group(2)
        out.append((p, x))
    return out


def sin_membrete(lin):
    """Renglones de la portada sin el membrete («EMPRESA NACIONAL DE ARTES GRÁFICAS ... DEL 2025. NÚM. 36,950», «Sección A»)."""
    fin = next((k for k, x in enumerate(lin[:12]) if re.search(r"M\.\s*\d\d[,. ]\s?\d{3}$", x)), -1) + 1
    while fin < len(lin) and re.fullmatch(r"Secci[óo]n\s+A", lin[fin]):
        fin += 1
    return lin[fin:]


def _anunciado(num, sumario):
    """¿Está el número en ese texto del sumario? También cuando la lista solo pone las siglas al principio
    («Acuerdos CREE Nos. 60-2026, 61-2026» anuncia el «CREE-61-2026»)."""
    if _compacto(num) in _compacto(sumario):
        return True
    m = re.fullmatch(r"([A-Z]{2,})-(\d+-\d{4})", num)
    return bool(m and re.search(rf"\b{m.group(1)}\b", sumario) and re.search(rf"(?<![\d\-]){m.group(2)}(?!\d)", sumario))


def separar_actos(renglones, sumario):
    """Corta la Sección A en actos. Un encabezado cuenta como inicio de acto si su número está en el
    sumario o si lo sigue la autoridad que lo emite (o un CONSIDERANDO)."""
    entradas = leer_sumario(sumario)
    todo = _compacto(" ".join(sumario or []))
    renglones = _encabezados(renglones, todo)
    lin = [x for _, x in renglones]
    cortes = []
    for k, x in enumerate(lin):
        if RE_CERT.match(x) and k + 1 < len(lin) and RE_SUSCRITO.match(lin[k + 1]):
            cortes.append((k, None, ""))
            continue
        if RE_ERRATA.match(x):          # corrige otra publicación: no es texto del acto que la precede
            cortes.append((k, None, None))
            continue
        if x == "CONVOCATORIA" and cortes and cortes[-1][2] is None:      # sigue a la fe de errata y no es parte de ella
            cortes.append((k, None, None))
            continue
        m = RE_ACTO.match(x)
        if not m or len(x) > 90:
            continue
        num = numero_acto(m)
        # sin «No.», el número tiene forma de tal («PCM-20-2025») o, si es solo cifras («ACUERDO 0141»), lo anuncia el sumario
        if not m.group(3) and not RE_NUM_SOLO.fullmatch(num) and not (re.fullmatch(r"\d{3,}", num) and num in todo):
            continue
        if cortes and cortes[-1][2] == num and k - cortes[-1][0] < 15:
            continue
        cerca = [y for y in lin[k + 1:k + 5]]
        if _anunciado(num, " ".join(sumario or [])) or any(RE_AUTORIDAD.match(y) for y in cerca):
            cortes.append((k, m, num))
    actos = []

    def emisor_impreso(k):
        for j in range(k - 1, max(k - 6, -1), -1):
            # «Secretaría de Derechos Humanos, Justicia, / Gobernación y Descentralización»: la coma no corta el nombre
            if RE_ACTO.match(lin[j]) or lin[j][-1] in ".;:" or lin[j][-1] == "," and j == k - 1:
                break
            if RE_EMISOR.match(lin[j]) and all(len(y) < 60 for y in lin[j:k]):
                return j
        return None

    limites = []
    for k, m, num in cortes:
        j = emisor_impreso(k)
        ini = j if j is not None else k
        for i in range(ini - 1, max(ini - 3, -1), -1):      # «Poder Judicial / Honduras / Corte Suprema de Justicia»
            if re.fullmatch(r"Poder (?:Judicial|Legislativo|Ejecutivo)", lin[i]) and lin[i + 1:ini] in ([], ["Honduras"]):
                ini = i
                break
        limites.append((ini, k, m, num))
    # un encabezado repetido, seguido de una o dos líneas o del cierre del acto («Dado en...»), es la cita del número
    # al pie o un rótulo de página
    vistos, propios = set(), []
    for n, x in enumerate(limites):
        fin = limites[n + 1][0] if n + 1 < len(limites) else len(lin)
        if x[3] and x[3] in vistos and (len(" ".join(lin[x[1] + 1:fin])) < 200 or lin[x[1] + 1].startswith("Dado en")):
            continue
        vistos.add(x[3])
        propios.append(x)
    limites = propios
    primero = limites[0][0] if limites else len(lin)
    previo = sin_membrete(lin[:primero])        # si es muy corto para ser un acto, pasa al primero («... CERTIFICA:»)
    if len(" ".join(lin[:primero])) > 300:
        previo = []
        det = "; ".join(e["detalle"] for e in entradas) if not limites else ""
        ms = RE_SUM.search(det) if len(entradas) == 1 and not limites else None
        tipo, carpeta = TIPOS[_sin_tildes(ms.group(1)).upper()] if ms else ("Otro acto", "Otros actos")
        actos.append({"tipo": tipo, "carpeta": carpeta, "numero": RE_PEGADO.split(ms.group(2))[0].rstrip(".-") if ms else "", "titulo": "",
                      "emisor": (entradas[0]["emisor"] if entradas and not limites else ""), "sumario": det,
                      "desde": 0, "hasta": primero})
    for n, (ini, k, m, num) in enumerate(limites):
        fin = limites[n + 1][0] if n + 1 < len(limites) else len(lin)
        tipo, carpeta = TIPOS[_sin_tildes(m.group(1))] if m else ("Otro acto", "Otros actos") if num is None else TIPOS["CERTIFICACION"]
        if num is None:
            busca = r"\bConvocatoria\b" if lin[k] == "CONVOCATORIA" else r"\bFes? de erratas?\b"
            num, ent = "", next((e for e in entradas if re.search(busca, e["detalle"], re.I)), None)
        elif num:
            ent = next((e for e in entradas if _anunciado(num, e["detalle"])), None)
        else:
            ent = next((e for e in entradas if e["detalle"].startswith("Certificaci")), None)
        emisor = " ".join(x for x in lin[ini:k] if x not in ("Poder Judicial", "Honduras") or k - ini < 3) if ini < k else (ent["emisor"] if ent else "")
        actos.append({"tipo": tipo, "carpeta": carpeta, "numero": num, "titulo": lin[k], "emisor": emisor,
                      "sumario": ent["detalle"] if ent else "", "desde": k + 1, "hasta": fin})
    for a in actos:
        tramo = renglones[a["desde"]:a["hasta"]]
        while tramo and re.fullmatch(r"[_ ]{4,}", tramo[-1][1]):        # raya que separa un acto del siguiente
            tramo = tramo[:-1]
        a["parrafos"] = parrafos(previo + [x for _, x in tramo] if a is actos[0] else [x for _, x in tramo])
        pags = [p for p, _ in tramo] or [0]
        a["paginas"] = f"A. {pags[0]}" + (f" - {pags[-1]}" if pags[-1] != pags[0] else "")
        del a["desde"], a["hasta"]
    return [a for a in actos if a["parrafos"]]


def anunciados(sumario):
    """Números que el sumario anuncia para la Sección A. Los que llevan «(B-24)» están en Avisos Legales, que no se copia."""
    res = []
    for s in sumario or []:
        for m in RE_SUM.finditer(s):
            sigue = s[m.end():m.end() + 25]
            num = re.split(r"(?<=\d)(?=[A-Z][a-z])", m.group(2))[0].rstrip(".-/")
            if re.search(r"\d", num) and not re.match(r"[^A-Za-z]{0,6}\(?\s*(?:P[áa]gs?\.?\s*)?B[-. ]*\d", sigue):
                res.append(num)
    return res


def alertas(ed, actos, sin_texto=0, identidad=True):
    """Señales de que la edición necesita cotejo contra el PDF. Lista vacía: sin alertas (no significa cotejada)."""
    res = []
    if not identidad:
        res.append("el número o la fecha no se pudieron confirmar con la portada")
    if sin_texto:
        res.append(f"{sin_texto} páginas sin texto (imagen)")
    if not actos:
        res.append("sin actos identificados")
    if any(a["tipo"] == "Otro acto" and not a["titulo"] for a in actos):
        res.append("hay texto sin encabezado de acto")
    todo = _compacto(" ".join(f"{a['numero']} {a['titulo']} {' '.join(a['parrafos'])}" for a in actos)).replace("/", "-")
    faltan = [n for n in anunciados(ed.get("sumario")) if _compacto(n).replace("/", "-") not in todo]
    if faltan:
        res.append("el sumario anuncia y no aparece: " + ", ".join(faltan))
    return res


# ---------------------------------------------------------------------------
# Notas
# ---------------------------------------------------------------------------
def _yaml(v):
    if isinstance(v, int):
        return str(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _archivo(s):
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#^\[\]]', "-", s)).strip(" .-")[:120]


MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]


def ruta_anio(anio):
    return f"{CARPETA}/La Gaceta/La Gaceta {anio}.md"


def ruta_mes(fecha):
    return f"{CARPETA}/La Gaceta/{fecha[:4]}/{fecha[:7]} {MESES[int(fecha[5:7]) - 1]}.md"


def ruta_edicion(ed, repetida=False):
    """repetida: el portal enlaza el PDF de otra edición. Lleva otro nombre para no ocupar el de la edición verdadera.
    ed["nombre"]: el tema, que lo pone gaceta/nombres.py."""
    extra = " - Enlace repetido del portal" if repetida else f" - {ed['nombre']}" if ed.get("nombre") else ""
    return f"{CARPETA}/La Gaceta/{ed['fecha'][:4]}/La Gaceta {ed['numero']} ({ed['fecha']}){extra}.md"


def ruta_acto(ed, a, usadas):
    base = f"{a['tipo']} {a['numero']}".strip() if a["tipo"] != "Otro acto" else "Otros actos"
    nombre = _archivo(f"{base} (Gaceta {ed['numero']})")
    ruta, n = f"{CARPETA}/{a['carpeta']}/{ed['fecha'][:4]}/{nombre}.md", 2
    while ruta in usadas:
        ruta, n = f"{CARPETA}/{a['carpeta']}/{ed['fecha'][:4]}/{nombre} {n}.md", n + 1
    usadas.add(ruta)
    return ruta


def _cuadro(p):
    """Filas «| a | b |» como tabla de Markdown: todas con las mismas columnas; la primera es el encabezado."""
    filas = [[c.strip() for c in x.strip()[1:-1].split("|")] for x in p.split("\n")]
    n = max(len(f) for f in filas)
    filas = ["| " + " | ".join(f + [""] * (n - len(f))) + " |" for f in filas]
    return "\n".join([filas[0], "|" + " --- |" * n] + filas[1:]).replace("<", "&lt;")


def _cuerpo_texto(pars):
    out = []
    for p in pars:
        if all(RE_FILA.fullmatch(x) for x in p.split("\n")):
            out.append(_cuadro(p))
            continue
        m = RE_ARTICULO.match(p)
        if m:
            out.append(f"#### Artículo {m.group(2)}")
        if re.match(r"^(#|>|\||={3,}|-{3,}$|\d+\)\s)", p):
            p = "\\" + p
        out.append(p.replace("<", "&lt;"))
    return "\n\n".join(out)


def nota_acto(ed, a, hoy):
    texto = _cuerpo_texto(a["parrafos"])
    huella = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]
    titulo = a["titulo"] or (f"Según el sumario de La Gaceta: {a['sumario']}" if a["sumario"] else NO_CONSTA)
    enlace = f"[[{ruta_edicion(ed)[:-3]}|La Gaceta {ed['numero']}]]"
    props = [("tipo", "norma"), ("tipo_acto", a["tipo"]), ("numero", a["numero"] or NO_CONSTA), ("titulo", titulo),
             ("emisor", a["emisor"] or NO_CONSTA), ("gaceta_numero", ed["numero"]), ("gaceta_fecha", ed["fecha"]),
             ("gaceta", enlace), ("paginas", a["paginas"]), ("sumario", a["sumario"] or NO_CONSTA),
             ("url_pdf", ed["descarga"]), ("extraido", hoy), ("huella", huella)]
    if a.get("aviso"):
        props.append(("aviso_texto", a["aviso"]))
    fm = "\n".join(f"{k}: {_yaml(v)}" for k, v in props)
    cab = [("Tipo de acto", a["tipo"]), ("Número", a["numero"] or NO_CONSTA), ("Emisor", a["emisor"] or NO_CONSTA),
           ("Publicado en", f"{enlace.replace('|', chr(92) + '|')} del {ed['fecha']}"), ("Páginas", a["paginas"]),
           ("Según el sumario de La Gaceta", a["sumario"] or NO_CONSTA)]
    tabla = "| Dato | Valor |\n| --- | --- |\n" + "\n".join(f"| {k} | {str(v).replace('|', chr(92) + '|') if k != 'Publicado en' else v} |" for k, v in cab)
    if a.get("aviso"):
        tabla += f"\n\n> [!warning] {a['aviso']}"
    return (f"---\n{fm}\n---\n{INICIO}\n# {titulo}\n\n{tabla}\n\n## Texto\n\n{texto}\n\n## Fuente\n\n"
            f"Texto extraído del PDF de La Gaceta No. {ed['numero']} del {ed['fecha']}, publicado por la ENAG: "
            f"{ed['descarga']}. Copia de consulta; el texto oficial es el del PDF.\n{FIN}\n\n## Notas propias\n\n")


PROPS_COTEJO = ("cotejo", "cotejo_detalle", "cotejo_fecha")


def nota_edicion(ed, actos, rutas, resumen, hoy):
    props = [("tipo", "gaceta"), ("gaceta_numero", ed["numero"]), ("gaceta_fecha", ed["fecha"]),
             ("paginas_seccion_a", resumen["paginas_a"]), ("paginas_seccion_b", resumen["paginas_b"]),
             ("actos", len(actos)), ("url_pdf", ed["descarga"]), ("url_detalle", ed.get("detalle") or NO_CONSTA),
             ("extraido", hoy)]
    props += [(k, ed[k]) for k in PROPS_COTEJO if ed.get(k)]
    fm = "\n".join(f"{k}: {_yaml(v)}" for k, v in props)
    sumario = "\n".join(f"- {s}" for s in ed.get("sumario") or []) or NO_CONSTA
    lista = "\n".join(f"- [[{r[:-3]}|{a['titulo'] or 'Otros actos'}]] ({a['paginas']})" for a, r in zip(actos, rutas))
    return (f"---\n{fm}\n---\n{INICIO}\n# La Gaceta No. {ed['numero']} del {ed['fecha']}\n\n"
            f"{enlace_mes(ed['fecha'])}\n\n## Sumario según el portal de la ENAG\n\n{sumario}\n\n"
            f"## Actos de la Sección A\n\n{lista or 'No se identificaron actos en la Sección A.'}\n\n"
            f"La Sección B (Avisos Legales) no se copia.\n\n## Fuente\n\n{ed['descarga']}\n{FIN}\n\n## Notas propias\n\n")


def enlace_mes(fecha):
    return f"[[{ruta_mes(fecha)[:-3]}|{MESES[int(fecha[5:7]) - 1]} de {fecha[:4]}]]"


def notas_indice(ediciones):
    """ediciones: lista de (fecha, numero, ruta, actos). Devuelve {ruta: contenido} con el índice general,
    una nota por año y una por mes, para que el grafo quede en árbol: índice, año, mes, edición, acto."""
    notas, anios = {}, {}
    for e in sorted(ediciones):
        anios.setdefault(e[0][:4], {}).setdefault(e[0][:7], []).append(e)
    cuerpo = ["# Índice de normativa", "", "[[00 Panel/Directorio|Directorio de Case Deck]]", "",
              "Normas publicadas en la Sección A de La Gaceta, por año.", ""]
    for anio in sorted(anios, reverse=True):
        meses = anios[anio]
        total = sum(len(v) for v in meses.values())
        cuerpo.append(f"- [[{ruta_anio(anio)[:-3]}|La Gaceta {anio}]] ({total} ediciones cargadas)")
        lin = [f"# La Gaceta {anio}", "", f"[[{CARPETA}/Índice de normativa|Índice de normativa]]", ""]
        for mes in sorted(meses, reverse=True):
            eds = sorted(meses[mes], reverse=True)
            lin.append(f"- {enlace_mes(mes + '-01')} ({len(eds)} ediciones)")
            lm = [f"# {MESES[int(mes[5:7]) - 1]} de {anio}", "", f"[[{ruta_anio(anio)[:-3]}|La Gaceta {anio}]]", "",
                  "| Fecha | Edición | Actos de la Sección A |", "| --- | --- | --- |"]
            lm += [f"| {f} | [[{r[:-3]}\\|La Gaceta {n}]] | {a} |" for f, n, r, a in eds]
            notas[ruta_mes(mes + "-01")] = ('---\ntipo: "normativa_mes"\n---\n'
                                           f"{INICIO}\n" + "\n".join(lm) + f"\n{FIN}\n")
        notas[ruta_anio(anio)] = ('---\ntipo: "normativa_anio"\n---\n'
                                  f"{INICIO}\n" + "\n".join(lin) + f"\n{FIN}\n")
    notas[f"{CARPETA}/Índice de normativa.md"] = ('---\ntipo: "normativa_indice"\n---\n' + f"{INICIO}\n"
                                                + "\n".join(cuerpo) + f"\n{FIN}\n")
    return notas
