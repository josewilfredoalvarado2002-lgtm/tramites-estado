"""Cotejo de ediciones ya cargadas contra su PDF. Vuelve a leer cada PDF, compara con las notas del repositorio y las
corrige solo donde el PDF lo confirma. No descarga nada: los PDF se dan en una carpeta, con el número del portal por nombre.

Uso:  python3 -m gaceta.cotejar --pdf CARPETA [--ocr CARPETA] [--enlaces enlaces.json] [--escribir] [--informe informe.json]
Sin --escribir solo informa. La carpeta de OCR trae N_i.json: [[bloque, [x0, y0, x1, y1], texto], ...] de la página i.
--enlaces trae {número: {"url", "fecha"}} de las ediciones cuyo PDF se bajó con un enlace del portal distinto del anotado.

Reglas:
  - Una nota cuyo texto solo cambiaría en espacios o guiones de corte se deja como está.
  - Si una edición perdería texto respecto de lo que ya tenía, no se toca y queda «pendiente».
  - estado/portadas.json trae el número y la fecha de las portadas que hubo que mirar a ojo, con lo que se vio.
  - Lo que cambia de nombre se anota en estado/movidas.json para que el puente mueva la nota de la bóveda.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
from collections import Counter
from multiprocessing import Pool
from zoneinfo import ZoneInfo

from . import extraer as E
from . import nombres as N
from . import portada as P
from . import reparar as R
from . import texto as T

MOVIDAS = "estado/movidas.json"
AVISO_OCR = ("El PDF de estas páginas es una imagen. El texto se obtuvo con reconocimiento óptico y puede tener errores de "
             "lectura: cotejalo con el PDF antes de citarlo.")
PORTADAS = "estado/portadas.json"
_voc = frozenset()
_hechas = {}
_enlaces = {}
_portadas = {}


def leer(rel):
    with open(os.path.join(E.RAIZ, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


def propiedad(nota, clave):
    m = re.search(rf'^{clave}: (".*"|.*)$', nota.split("\n---\n", 1)[0], re.M)
    if not m:
        return ""
    return json.loads(m.group(1), strict=False) if m.group(1).startswith('"') else m.group(1)


def edicion(numero, reg):
    """Datos de la edición tal como los dio el portal, tomados de su nota."""
    nota = leer(reg["ruta"])
    s = nota.split("## Sumario según el portal de la ENAG\n\n")[1].split("\n\n## ")[0]
    sumario = [re.sub(rf"^([{T.MAYUS} ,.\-()]+?): (?=[{T.MAYUS}][a-záéíóúñ])", r"\1", x[2:]) for x in s.split("\n") if x.startswith("- ")]
    url, nuevo = propiedad(nota, "url_pdf"), _enlaces.get(str(numero)) or {}
    return {"numero": numero, "fecha": nuevo.get("fecha") or reg["fecha"], "descarga": nuevo.get("url") or url, "url_previa": url,
            "detalle": nuevo.get("detalle") or propiedad(nota, "url_detalle"), "sumario": sumario}


def palabras(t):
    return Counter(re.findall(r"\w{3,}", t))


def cuerpo(nota):
    return nota.split("\n## Texto\n\n", 1)[1].rsplit("\n\n## Fuente", 1)[0] if "\n## Texto\n\n" in nota else ""


def _solo_letras(t):
    return re.sub(r"[\W_]+", "", t)


def _sin_fecha(nota):
    return re.sub(r'^(?:extraido|huella): .*\n', "", nota, flags=re.M)


def numeracion(doc):
    """Revisa la numeración impresa «A. n». Devuelve avisos: páginas que faltan o que vienen en desorden."""
    nums = []
    for p in doc:
        lin = [x.strip() for x in p.get_text().split("\n") if x.strip()]
        ks = [k for k, x in enumerate(lin) if x == "A."]
        if len(ks) == 1:
            v = [lin[j] for j in (ks[0] - 1, ks[0] + 1) if 0 <= j < len(lin) and re.fullmatch(r"\d{1,4}", lin[j])]
            if len(v) == 1:
                nums.append(int(v[0]))
    avisos = []
    if len(nums) >= 2:
        faltan = sorted(set(range(2, max(nums) + 1)) - set(nums))
        if faltan and len(faltan) <= max(2, len(nums) // 4):
            avisos.append("la numeración impresa salta la página " + ", ".join(f"A. {n}" for n in faltan))
        if any(b < a for a, b in zip(nums, nums[1:])):
            avisos.append("las páginas del PDF no vienen en orden")
    return avisos


def omitido(doc, paginas, ocr):
    """Palabras del PDF que no quedaron en el texto leído. No cuenta el recuadro del sumario de la primera página."""
    n = 0
    for i, p in enumerate(doc):
        if i in ocr:
            continue
        bruto = palabras(p.get_text())
        if i == 0:
            r = P.recuadro(P.lineas_pagina(p), p.rect.width)
            if r:
                bruto -= palabras("\n".join(t for _, b, t in P.lineas_pagina(p)
                                            if r[0] <= (b[0] + b[2]) / 2 <= r[2] and r[1] <= (b[1] + b[3]) / 2 <= r[3]))
        n += sum((bruto - palabras(paginas[i])).values())
    return n


def cotejar(arg):
    ruta_pdf, dir_ocr, hoy = arg
    import pymupdf
    numero = int(os.path.basename(ruta_pdf)[:-4])
    reg = _hechas[str(numero)]
    ed = edicion(numero, reg)
    doc = pymupdf.open(ruta_pdf)
    ocr = {}
    for i, p in enumerate(doc):
        f = os.path.join(dir_ocr or "", f"{numero}_{i}.json")
        if len(p.get_text().strip()) < 50 and dir_ocr and os.path.exists(f):
            with open(f, encoding="utf-8") as fh:
                lineas = [(b, tuple(c), t) for b, c, t in json.load(fh)]
            if sum(len(t) for _, _, t in lineas) >= 50:
                ocr[i] = lineas
    ocr = P.ordenar(doc, ocr)
    paginas = P.paginas_documento(doc, ocr)
    vista = _portadas.get(str(numero))
    impresa = {k: vista[k] for k in ("numero", "fecha")} if vista else \
        P.identidad_impresa(["\n".join(t for _, _, t in ocr[i]) if i in ocr else p.get_text() for i, p in enumerate(doc)])
    sin_texto = sum(1 for x in paginas if len(x.strip()) < 50)
    viejas = {r: leer(r) for r in reg.get("notas") or []}
    antes = sum((palabras(cuerpo(x)) for x in viejas.values()), Counter())
    ed2, nuevo, confirmada = E.identificar(ed, impresa, _hechas)
    renglones, resumen = T.limpiar_paginas(paginas, P.solo_encabezado(doc, ocr))
    actos = [] if "pdf_de_otra" in nuevo else T.separar_actos(renglones, ed["sumario"])
    if ocr:
        for a in actos:
            a["aviso"] = AVISO_OCR
    avisos = T.alertas(ed, actos, sin_texto, confirmada) + numeracion(doc)
    frase = T.avisar_imagenes(actos, resumen.get("en_imagen"))
    if frase:
        avisos.append(frase)
    if ocr:
        avisos.append(f"{len(ocr)} páginas del PDF son imagen y su texto viene de reconocimiento óptico")
    if not confirmada and impresa["numero"] and impresa["numero"] != numero:
        avisos.append(f"la portada imprime el número {impresa['numero']}")
    if vista and vista.get("detalle"):
        ed2 = {**ed2, "cotejo_detalle": " ".join(x for x in (ed2.get("cotejo_detalle"), vista["detalle"]) if x)}
    if "pdf_de_otra" in nuevo:
        avisos = [f"el enlace del portal abre el PDF de la edición {impresa['numero']} del {impresa['fecha']}"]
    notas, usadas, rutas = {}, set(), []
    for a in actos:
        ruta = T.ruta_acto(ed2, a, usadas)
        notas[ruta] = R.reparar_nota(T.nota_acto(ed2, a, hoy), _voc)
        rutas.append(ruta)
    despues = sum((palabras(cuerpo(x)) for x in notas.values()), Counter())
    letras = [sum(len(_solo_letras(cuerpo(x))) for x in g.values()) for g in (viejas, notas)]
    fuera = omitido(doc, paginas, ocr)
    leido = " ".join(T.sin_membrete([x for _, x in renglones]))
    en_notas = _solo_letras(" ".join(f"{a['emisor']} {a['titulo']} {cuerpo(notas[r])}" for a, r in zip(actos, rutas)))
    resto = {w: n for w, n in (palabras(leido) - despues).items() if w.strip("_") and w not in en_notas}
    res = {"numero": numero, "impresa": impresa, "reg": nuevo, "avisos": avisos, "paginas": len(doc), "resumen": resumen,
           "sin_texto": sin_texto, "ocr": len(ocr), "ganadas": sum((despues - antes).values()),
           "perdidas": sum((antes - despues).values()), "letras": letras, "letras_leidas": [len(_solo_letras(leido)), len(en_notas)],
           "omitidas_lector": fuera,
           "omitidas_actos": sum(resto.values()), "muestra_perdidas": " ".join(list(antes - despues)[:15]),
           "muestra_omitidas": " ".join(list(resto)[:15])}
    return res, ed, ed2, actos, rutas, notas, viejas


def emparejar(viejas, notas):
    """{ruta vieja: ruta nueva} de cada nota que cambia de nombre: la nota nueva que contiene su texto."""
    pares = {}
    for r, t in viejas.items():
        if r in notas:
            continue
        v = palabras(cuerpo(t))
        total = sum(v.values()) or 1
        mejor = max(notas, key=lambda q: sum((v & palabras(cuerpo(notas[q]))).values()), default=None)
        if mejor and sum((v & palabras(cuerpo(notas[mejor]))).values()) >= 0.6 * total and mejor not in pares.values():
            pares[r] = mejor
    return pares


def anotar_movidas(lista, pares):
    """pares: [(de, fecha, a, url)]. Encadena con lo ya anotado: si A pasó a B y ahora B pasa a C, A también pasa a C."""
    for de, fecha, a, url in pares:
        for x in lista:
            if x["a"] == de and x["url"] == url:
                x["a"] = a
        lista[:] = [x for x in lista if not (x["de"] == de and x["url"] == url)]
        lista.append({"de": de, "fecha": fecha, "a": a, "url": url})
    lista.sort(key=lambda x: (x["de"], x["url"]))
    return lista


def identidad(arg):
    """(número del portal, identidad impresa) de un PDF."""
    ruta_pdf, dir_ocr = arg
    import pymupdf
    numero, textos = os.path.basename(ruta_pdf)[:-4], []
    doc = pymupdf.open(ruta_pdf)
    for i in P.orden_paginas([P.numero_pagina(p) for p in doc]):
        p = doc[i]
        t, f = p.get_text(), os.path.join(dir_ocr or "", f"{numero}_{i}.json")
        if len(t.strip()) < 50 and dir_ocr and os.path.exists(f):
            with open(f, encoding="utf-8") as fh:
                t = "\n".join(x[2] for x in json.load(fh))
        textos.append(t)
    return numero, P.identidad_impresa(textos)


def cambio_real(vieja, nueva):
    """La nota nueva dice algo distinto; espacios, guiones de corte y fecha de extracción no cuentan."""
    v, n = _sin_fecha(vieja.split(T.FIN, 1)[0]), _sin_fecha(nueva.split(T.FIN, 1)[0])
    if _solo_letras(v) == _solo_letras(n):
        return False
    # las mismas palabras en otro orden (tablas y firmas): no hay nada que el PDF corrija
    return _solo_letras(v.replace(cuerpo(v), "")) != _solo_letras(n.replace(cuerpo(n), "")) \
        or sorted(_solo_letras(cuerpo(v))) != sorted(_solo_letras(cuerpo(n)))


def dictamen(res):
    """(estado, detalle) de la edición según el cotejo. Pendiente es solo lo que el PDF no permite confirmar."""
    pend, notas = [], []
    completo = not res["sin_texto"] and res["omitidas_actos"] + res["omitidas_lector"] <= 5
    for a in res["avisos"]:
        if a.startswith("el sumario anuncia") and completo:
            notas.append(a[0].upper() + a[1:] + " en la Sección A del PDF")
        elif a.startswith("hay texto sin encabezado") and completo:
            notas.append("Hay texto cuyo encabezado de acto no se reconoció; está completo en «Otros actos»")
        elif a.endswith(("no está copiado en las notas", "viene de reconocimiento óptico")):      # cada nota lo advierte en su texto
            notas.append(a)
        elif a.startswith("sin actos") and completo and res["letras_leidas"][0] < 100:
            notas.append("La Sección A del PDF no trae texto de actos")
        else:
            pend.append(a)
    if "pdf_de_otra" not in res["reg"]:
        n = res["omitidas_actos"] + res["omitidas_lector"]
        if n > 5:
            pend.append(f"{n} palabras del PDF no quedaron asignadas a ningún acto")
        if res["conservada"]:
            pend.append("la lectura nueva daría menos texto que la nota actual, así que se dejó la nota como estaba")
    if res["identidad"]:
        notas.insert(0, res["identidad"].rstrip("."))
    if res["cambiadas"] and not res["conservada"]:
        notas.append(f"Texto corregido según el PDF: {res['cambiadas']} notas de acto, {res['ganadas']} palabras recuperadas")
    if pend:
        notas.append("Pendiente: " + "; ".join(pend))
    estado = "pendiente" if pend else "corregida" if res["identidad"] or res["cambiadas"] else "cotejada"
    return estado, ". ".join(notas) + ("." if notas else "")


def con_cotejo(nota, datos):
    """La misma nota de edición, con las propiedades del cotejo puestas al día."""
    cabeza, resto = nota.split("\n---\n", 1)
    cabeza = "\n".join(x for x in cabeza.split("\n") if x.split(":")[0] not in T.PROPS_COTEJO)
    props = "".join(f"\n{k}: {T._yaml(datos[k])}" for k in T.PROPS_COTEJO if datos.get(k))
    return cabeza + props + "\n---\n" + resto


def marcar_pendientes(motivos, hoy):
    """motivos: {número del portal: por qué no se pudo cotejar}. Solo agrega las propiedades del cotejo."""
    estado = E.cargar(E.ESTADO, {})
    for clave, motivo in motivos.items():
        reg = estado["ediciones"][str(clave)]
        E.escribir(reg["ruta"], con_cotejo(leer(reg["ruta"]), {"cotejo": "pendiente", "cotejo_detalle": motivo, "cotejo_fecha": hoy}))
        reg["cotejo"] = "pendiente"
    E.escribir("estado/gaceta.json", json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))


def aplicar(resultados, hoy):
    """Escribe en el repositorio lo que salió de cotejar(). Devuelve el informe, un registro por edición."""
    global _hechas
    estado = E.cargar(E.ESTADO, {})
    hechas = estado["ediciones"]
    movidas = E.cargar(os.path.join(E.RAIZ, MOVIDAS), [])
    borrar, escribir, pares, informe, de_otra = set(), {}, [], [], []
    for res, ed, ed2, actos, rutas, notas, viejas in sorted(resultados, key=lambda x: x[0]["numero"]):
        clave = str(res["numero"])
        reg = hechas[clave]
        res["identidad"], url = ed2.get("cotejo_detalle", ""), ed["url_previa"]
        otra = "pdf_de_otra" in res["reg"]
        # si todas las palabras del PDF quedaron en las notas, lo que falta respecto de antes eran encabezados repetidos
        fuera = res["omitidas_actos"] + res["omitidas_lector"]
        res["conservada"] = not otra and fuera > 5 and res["perdidas"] > 10 and res["letras"][1] < res["letras"][0]
        if res["conservada"]:
            if res["identidad"]:
                raise ValueError(f"{clave}: identidad corregida y texto conservado; hay que revisarla a mano")
            rutas, notas = list(viejas), dict(viejas)
        cambiadas = 0
        for r in rutas:
            if r in viejas and not cambio_real(viejas[r], notas[r]):
                notas[r] = viejas[r]
            elif not (r not in viejas and res["identidad"] and res["ganadas"] + res["perdidas"] == 0):
                cambiadas += 1
        res["cambiadas"] = cambiadas
        res["estado"], res["detalle"] = dictamen(res)
        ed2 = {**ed2, "cotejo": res["estado"], "cotejo_detalle": res["detalle"], "cotejo_fecha": hoy}
        if res["conservada"]:
            nueva_ruta = reg["ruta"]
            nota_ed = con_cotejo(leer(nueva_ruta), ed2)
        else:
            nueva_ruta = T.ruta_edicion(ed2, otra)
            nota_ed = R.reparar_nota(T.nota_edicion(ed2, actos, rutas, res["resumen"], hoy), frozenset())
        borrar |= set(viejas) | {reg["ruta"]}
        for r, x in {**notas, nueva_ruta: nota_ed}.items():
            if r in escribir:
                raise ValueError(f"dos notas con la misma ruta: {r}")
            escribir[r] = x
        if nueva_ruta != reg["ruta"]:
            pares.append((reg["ruta"], reg["fecha"], nueva_ruta, url))
        mapa = emparejar(viejas, notas)
        if ed2["fecha"][:7] != reg["fecha"][:7]:      # en la bóveda los actos van por mes: cambian de carpeta sin cambiar de nombre
            pares += [(x, reg["fecha"], x, url) for x in viejas if x in notas]
        pares += [(de, reg["fecha"], a, url) for de, a in mapa.items()]
        if otra:
            de_otra.append((res, reg["fecha"], url, viejas))
        informe.append({k: v for k, v in res.items() if k not in ("reg", "resumen", "letras")} | {
            "fecha": reg["fecha"], "url": ed["descarga"], "ruta_antes": reg["ruta"], "ruta": nueva_ruta,
            "actos_antes": list(viejas), "actos": rutas, "nombres": mapa})
        antes = {k: v for k, v in reg.items() if k not in ("impresa", "pdf_de_otra")}
        nuevo = {**antes, **res["reg"], "fecha": ed["fecha"], "ruta": nueva_ruta, "notas": rutas, "actos": len(rutas), "cotejo": res["estado"]}
        if not res["conservada"]:
            nuevo.update({"paginas": res["paginas"], "paginas_a": res["resumen"]["paginas_a"], "paginas_sin_texto": res["sin_texto"]})
        if res["ocr"]:
            nuevo["ocr"] = res["ocr"]
        if ed["descarga"] != url:
            nuevo["url_previa"] = url       # la nota de la bóveda todavía trae ese enlace: lo usa nombres.py y lo quita
        hechas[clave] = nuevo
    # las notas de una edición cuyo enlace abría el PDF de otra pasan a las de esa otra edición
    for res, fecha, url, viejas in de_otra:
        n = res["reg"]["pdf_de_otra"]["numero"]
        for clave, r in hechas.items():
            if (r.get("impresa") or {"numero": int(clave)})["numero"] == n and clave != str(res["numero"]) and r.get("notas"):
                otras = {x: escribir.get(x) or leer(x) for x in r["notas"]}
                faltan = {x: y for x, y in viejas.items()}
                pares += [(de, fecha, a, url) for de, a in emparejar(faltan, otras).items()]
    ajenas = {r for k, v in hechas.items() for r in [v.get("ruta"), *(v.get("notas") or [])] if r}
    choque = [r for r in escribir if r not in borrar and os.path.exists(os.path.join(E.RAIZ, *r.split("/")))]
    if choque:
        raise ValueError(f"las notas nuevas pisarían otras que no se cotejaron: {choque[:5]}")
    for r in borrar - set(escribir):
        if r not in ajenas:
            os.remove(os.path.join(E.RAIZ, *r.split("/")))
    for r, x in escribir.items():
        E.escribir(r, x)
    E.escribir(MOVIDAS, json.dumps(anotar_movidas(movidas, pares), ensure_ascii=False, indent=1) + "\n")
    N.nombrar(hechas)
    E.escribir("estado/gaceta.json", json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))
    indices(hechas)
    return informe


def indices(hechas):
    nuevos = T.notas_indice(E.lista_ediciones(hechas))
    for r, x in nuevos.items():
        E.escribir(r, x)
    base = f"{T.CARPETA}/La Gaceta"
    for ruta in glob.glob(os.path.join(E.RAIZ, base, "*", "????-?? *.md")):
        rel = os.path.relpath(ruta, E.RAIZ).replace(os.sep, "/")
        if rel not in nuevos:           # un mes que quedó sin ediciones al corregir su fecha
            os.remove(ruta)


def preparar(identidades=()):
    """identidades: lo que devuelve identidad() de cada PDF. Hace falta conocerlas todas antes de cotejar, porque varias
    ediciones seguidas pueden tener el número corrido."""
    global _voc, _hechas, _portadas
    _portadas = E.cargar(os.path.join(E.RAIZ, PORTADAS), {})
    _hechas = E.cargar(E.ESTADO, {})["ediciones"]
    for numero, i in identidades:
        r = _hechas[numero]
        if i["numero"] and i["fecha"] and (i["numero"], i["fecha"]) != (int(numero), r["fecha"]):
            r["impresa"] = i
    _voc = R.vocabulario_repo(E.RAIZ)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--ocr", default="")
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--informe", default="")
    ap.add_argument("--enlaces", default="")
    args = ap.parse_args()
    _enlaces.update(E.cargar(args.enlaces, {}) if args.enlaces else {})
    hoy = dt.datetime.now(ZoneInfo("America/Tegucigalpa")).date().isoformat()
    pdfs = sorted(glob.glob(os.path.join(args.pdf, "*.pdf")))
    with Pool() as p:
        ids = p.map(identidad, [(x, args.ocr) for x in pdfs], chunksize=4)
    preparar(ids)
    with Pool() as p:
        resultados = p.map(cotejar, [(x, args.ocr, hoy) for x in pdfs], chunksize=4)
    informe = aplicar(resultados, hoy) if args.escribir else [r[0] for r in resultados]
    if args.informe:
        with open(args.informe, "w", encoding="utf-8") as f:
            json.dump(informe, f, ensure_ascii=False, indent=1)
    print(f"{len(informe)} ediciones cotejadas. ", dict(Counter(x.get("estado", "sin aplicar") for x in informe)))


if __name__ == "__main__":
    main()
