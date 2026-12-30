"""Crawler de La Gaceta digital (ENAG): baja ediciones, separa los actos de la Sección A y escribe
las notas en "11 Normativa". Va de la edición más reciente hacia atrás, por tandas.

Uso:  python3 -m gaceta.extraer --modo tanda [--max 40]
      python3 -m gaceta.extraer --modo piloto        (ediciones 37261 y 37262 de octubre de 2026)
      python3 -m gaceta.extraer --modo releer --max 400   (vuelve a leer las ediciones que tienen «Otros actos»)
Los PDF no se guardan. El avance queda en estado/gaceta.json. Requiere el paquete pymupdf.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
from zoneinfo import ZoneInfo

from . import nombres as N
from . import reparar as R
from . import texto as T
from .listado import MESES, parsear_ediciones, tamano_mb, url_mes
from .portada import identidad_documento, ordenar, paginas_documento, solo_encabezado
from .sonda import pedir

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESTADO = os.path.join(RAIZ, "estado", "gaceta.json")
CONFIG = os.path.join(RAIZ, "gaceta", "config.json")
VERSION = 2  # al subirla, las ediciones cargadas con una versión anterior se vuelven a leer
POR_DEFECTO = {"anio_minimo": 2020, "max_mb": 200, "max_por_tanda": 40, "minutos_maximos": 100, "intentos": 3}


def cargar(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def escribir(rel, contenido):
    ruta = os.path.join(RAIZ, *rel.split("/"))
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        f.write(contenido)


def borrar_anteriores(previo, nuevas):
    """Al releer una edición quita del repositorio las notas de acto que ya no se generan."""
    viejas = set(previo.get("notas") or [])
    if not viejas and previo.get("ruta"):
        try:
            with open(os.path.join(RAIZ, *previo["ruta"].split("/")), encoding="utf-8") as f:
                viejas = {m + ".md" for m in re.findall(r"\[\[(11 Normativa/[^\]|\\]+)", f.read()) if "/La Gaceta/" not in m and "Índice" not in m}
        except OSError:
            pass
    for rel in viejas - set(nuevas):
        ruta = os.path.join(RAIZ, *rel.split("/"))
        if rel.startswith(T.CARPETA + "/") and ".." not in rel and os.path.isfile(ruta):
            os.remove(ruta)


def enlace_anotado(previo):
    """El url_pdf que trae la nota ya escrita de la edición: el puente reconoce por él la nota de la bóveda."""
    try:
        with open(os.path.join(RAIZ, *previo["ruta"].split("/")), encoding="utf-8") as f:
            m = re.search(r'^url_pdf: "(.*)"$', f.read(), re.M)
        return m.group(1) if m else None
    except (TypeError, KeyError, OSError):
        return None


def numerar(ed, limite_mb):
    """La misma edición con el número que imprime su portada: a veces el portal la titula solo con la fecha."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    try:
        doc = fitz.open(stream=bajar(ed, limite_mb)[1], filetype="pdf")
        ordenar(doc)
        impresa = identidad_documento(doc)
    except Exception as e:  # noqa: BLE001
        impresa = {"numero": None, "fecha": f"{type(e).__name__}: {e}"}
    if impresa["numero"] and impresa["fecha"] == ed["fecha"]:
        return {**ed, "numero": impresa["numero"]}
    print(f"AVISO edición sin número en el portal: {ed['titulo']} (la portada dice {impresa['numero']}, {impresa['fecha']})", flush=True)
    return ed


def reunir(eds, hechas, limite_mb):
    """Una entrada por edición: numera las que el portal dejó sin número y junta los tomos de una misma edición."""
    fechas = {(r.get("impresa") or r).get("fecha") for r in hechas.values()}
    eds = [numerar(e, limite_mb) if not e["numero"] and e["fecha"] and e["descarga"] and e["fecha"] not in fechas else e for e in eds]
    unicas, orden = {}, ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")
    for e in eds:
        if not (e["numero"] and e["descarga"] and e["fecha"]):
            continue
        otra = unicas.get(e["numero"])
        if otra and e.get("tomo") in orden and otra.get("tomo") in orden:
            tomos = sorted((otra.get("tomos") or [otra]) + [e], key=lambda x: orden.index(x["tomo"]))
            e = {**tomos[0], "tomos": tomos}
        unicas[e["numero"]] = e
    return sorted(unicas.values(), key=lambda e: (e["fecha"], e["numero"]), reverse=True)


def ediciones_del_mes(anio, mes, hechas=None, limite_mb=200):
    """Todas las ediciones del mes (todas las páginas del listado). None si el mes no existe."""
    try:
        datos = parsear_ediciones(pedir(url_mes(anio, mes)))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    eds, vistos = list(datos["ediciones"]), {0}
    pendientes = list(datos["siguientes"])
    while pendientes:
        ini = pendientes.pop(0)
        if ini in vistos:
            continue
        vistos.add(ini)
        d = parsear_ediciones(pedir(url_mes(anio, mes, ini)))
        eds += d["ediciones"]
        pendientes += [x for x in d["siguientes"] if x not in vistos]
    return reunir(eds, hechas or {}, limite_mb)


def identificar(ed, impresa, hechas):
    """Compara la identidad del portal con la que imprime el PDF. Devuelve (edición, registro, confirmada).
    Manda la portada impresa, salvo que esa edición ya esté cargada: entonces el portal enlazó el PDF de otra."""
    if not impresa["numero"] or not impresa["fecha"]:
        return ed, {}, False
    if (impresa["numero"], impresa["fecha"]) == (ed["numero"], ed["fecha"]):
        return ed, {}, True
    for clave, r in hechas.items():
        otra = r.get("impresa") or {"numero": int(clave), "fecha": r.get("fecha")}
        if r.get("resultado") == "ok" and clave != str(ed["numero"]) and otra["numero"] == impresa["numero"]:
            return ed, {"pdf_de_otra": impresa}, False
    nueva = {**ed, **impresa, "cotejo_detalle": f"El portal de la ENAG la identifica como {ed['numero']} del {ed['fecha']}; "
             f"la portada impresa dice {impresa['numero']} del {impresa['fecha']}."}
    return nueva, {"impresa": impresa}, True


def armar(ed, paginas, impresa, sin_texto, cfg, hoy, hechas, imagenes=()):
    """Notas de una edición: ({ruta: contenido}, ruta de la edición, registro)."""
    ed, reg, confirmada = identificar(ed, impresa, hechas)
    renglones, resumen = T.limpiar_paginas(paginas, imagenes)
    actos = [] if "pdf_de_otra" in reg else T.separar_actos(renglones, ed.get("sumario"))
    avisos = T.alertas(ed, actos, sin_texto, confirmada)
    if "pdf_de_otra" in reg:
        avisos = [f"el enlace del portal abre el PDF de la edición {impresa['numero']} del {impresa['fecha']}"]
    detalle = [ed["cotejo_detalle"]] if ed.get("cotejo_detalle") else []
    frase = T.avisar_imagenes(actos, resumen.get("en_imagen"))
    if frase:
        detalle.append(frase + ".")
    if avisos:
        detalle.append("Pendiente: " + "; ".join(avisos) + ".")
    ed = {**ed, "cotejo": "pendiente" if avisos else ed.get("cotejo") or "sin alertas", "cotejo_detalle": " ".join(detalle)}
    usadas, rutas, notas = set(), [], {}
    for a in actos:
        ruta = T.ruta_acto(ed, a, usadas)
        notas[ruta] = R.reparar_nota(T.nota_acto(ed, a, hoy), cfg.get("_voc", frozenset()))
        rutas.append(ruta)
    ruta_ed = T.ruta_edicion(ed, "pdf_de_otra" in reg)
    notas[ruta_ed] = R.reparar_nota(T.nota_edicion(ed, actos, rutas, resumen, hoy), frozenset())
    reg.update({"resultado": "ok", "version": VERSION, "notas": rutas, "ruta": ruta_ed, "actos": len(actos),
                "paginas": len(paginas), "paginas_a": resumen["paginas_a"], "paginas_sin_texto": sin_texto, "extraido": hoy})
    if sin_texto > len(paginas) / 2:
        reg["aviso"] = "la mayoría de las páginas no trae texto (haría falta OCR)"
    return notas, ruta_ed, reg


def bajar(ed, limite_mb):
    """(edición, PDF). En algunas ediciones el botón «Descarga» pide iniciar sesión y responde con esa página en vez del
    PDF, pero el botón «Ver», abierto a cualquier visitante, sí lo entrega: entonces la nota enlaza ese."""
    for enlace in (ed["descarga"], ed.get("ver")):
        if enlace:
            pdf = pedir(enlace, binario=True, limite_mb=limite_mb)
            if pdf[:1024].lstrip().startswith(b"%PDF"):
                return {**ed, "descarga": enlace}, pdf
    raise ValueError("el portal no entregó un PDF")


def procesar(ed, cfg, hoy, previo=None, hechas=None):
    """Devuelve el registro de la edición para el estado."""
    reg = {"fecha": ed["fecha"], "tamano": ed["tamano"]}
    mb = tamano_mb(ed["tamano"]) or 0
    if mb > cfg["max_mb"]:
        return {**reg, "resultado": "omitida", "motivo": f"pesa {ed['tamano']} (límite {cfg['max_mb']} MB)"}
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    ed, pdf = bajar(ed, cfg["max_mb"] + 10)
    doc = fitz.open(stream=pdf, filetype="pdf")
    for tomo in (ed.get("tomos") or [])[1:]:
        doc.insert_pdf(fitz.open(stream=bajar(tomo, cfg["max_mb"] + 10)[1], filetype="pdf"))
    if ed.get("tomos"):
        ed = {**ed, "cotejo_detalle": f"El portal la publica en {len(ed['tomos'])} tomos; esta nota los reúne y enlaza el primero."}
    ordenar(doc)
    paginas = paginas_documento(doc)
    sin_texto = sum(1 for x in paginas if len(x.strip()) < 50)
    notas, _, datos = armar(ed, paginas, identidad_documento(doc), sin_texto, cfg, hoy, hechas or {}, solo_encabezado(doc))
    url = enlace_anotado(previo)
    for ruta, contenido in notas.items():
        escribir(ruta, contenido)
    borrar_anteriores(previo or {}, datos["notas"])
    if (previo or {}).get("ruta") not in (None, datos["ruta"]):
        datos["ruta_previa"] = previo["ruta"]   # la quita nombres.py, que le pone el tema a la nueva
        if url and url != ed["descarga"]:
            datos["url_previa"] = url
    return {**reg, **datos}


def lista_ediciones(hechas):
    """(fecha, número, ruta, actos) de cada edición cargada, con la identidad impresa cuando difiere de la del portal."""
    res = []
    for num, r in hechas.items():
        if r.get("resultado") == "ok":
            i = r.get("impresa") or {"numero": int(num), "fecha": r["fecha"]}
            res.append((i["fecha"], i["numero"], r["ruta"], r.get("actos", 0)))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", choices=["tanda", "piloto", "releer"], default="tanda")
    ap.add_argument("--max", type=int, default=0)
    args = ap.parse_args()
    cfg = {**POR_DEFECTO, **cargar(CONFIG, {})}
    cfg["_voc"] = R.vocabulario_repo(RAIZ)  # palabras ya escritas en la colección, para unir guiones
    estado = cargar(ESTADO, {"version": 1, "ediciones": {}, "meses_completos": []})
    hechas, completos = estado["ediciones"], set(estado["meses_completos"])
    ahora = dt.datetime.now(ZoneInfo("America/Tegucigalpa"))
    hoy, inicio = ahora.date().isoformat(), time.time()
    tope = args.max or cfg["max_por_tanda"]
    for r in hechas.values():  # ediciones leídas con una versión anterior: se repiten
        if r.get("resultado") == "ok" and r.get("version", 1) < VERSION:
            completos.discard(r["fecha"][:7])
    if args.modo == "piloto":
        meses, solo = [(2026, 10)], {37261, 37262}
    elif args.modo == "releer":
        # ediciones con un «Otros actos»: el lector no reconoció el encabezado de algún acto; se vuelven a leer
        solo = {int(k) for k, r in hechas.items() if any("/Otros actos/" in x for x in r.get("notas") or [])}
        meses = sorted({(int(hechas[str(k)]["fecha"][:4]), int(hechas[str(k)]["fecha"][5:7])) for k in solo}, reverse=True)
        print(f"Releer: {len(solo)} ediciones en {len(meses)} meses.", flush=True)
    else:
        meses, solo = [], None
        a, m = ahora.year, ahora.month
        while a >= cfg["anio_minimo"]:
            meses.append((a, m))
            a, m = (a, m - 1) if m > 1 else (a - 1, 12)
    n = errores = 0
    for anio, mes in meses:
        clave = f"{anio}-{mes:02d}"
        if n >= tope or time.time() - inicio > cfg["minutos_maximos"] * 60:
            break
        if clave in completos and not solo:
            continue
        try:
            eds = ediciones_del_mes(anio, MESES[mes - 1], hechas, cfg["max_mb"] + 10)
        except Exception as e:  # noqa: BLE001
            print(f"AVISO no se pudo leer el listado de {clave}: {type(e).__name__}: {e}", flush=True)
            errores += 1
            continue
        if eds is None:
            print(f"{clave}: el mes no existe en el portal", flush=True)
            eds = []
        falta = False
        for ed in eds:
            previo = hechas.get(str(ed["numero"])) or {}
            if solo is not None and ed["numero"] not in solo:
                continue
            if previo.get("ocr"):       # texto obtenido por reconocimiento óptico: releer el PDF lo perdería
                continue
            if solo is None and ((previo.get("resultado") == "ok" and previo.get("version", 1) >= VERSION) or previo.get("resultado") == "omitida" or previo.get("intentos", 0) >= cfg["intentos"]):
                continue
            if n >= tope or time.time() - inicio > cfg["minutos_maximos"] * 60:
                falta = True
                break
            n += 1
            try:
                reg = procesar(ed, cfg, hoy, previo, hechas)
            except Exception as e:  # noqa: BLE001
                reg = {"fecha": ed["fecha"], "resultado": "error", "motivo": f"{type(e).__name__}: {e}"[:300],
                       "intentos": previo.get("intentos", 0) + 1,
                       **{k: previo[k] for k in ("ruta", "notas") if k in previo}}
                errores += 1
                falta = True
            hechas[str(ed["numero"])] = reg
            print(json.dumps({"edicion": ed["titulo"], **{k: v for k, v in reg.items() if k != "ruta"}}, ensure_ascii=False), flush=True)
        anterior = (ahora.year, ahora.month - 1) if ahora.month > 1 else (ahora.year - 1, 12)
        if eds and not falta and solo is None and (anio, mes) < anterior:
            completos.add(clave)
    N.nombrar(hechas)
    estado["meses_completos"] = sorted(completos)
    estado["ultima_corrida"] = ahora.strftime("%Y-%m-%d %H:%M")
    escribir("estado/gaceta.json", json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))
    listas = lista_ediciones(hechas)
    for ruta, contenido in T.notas_indice(listas).items():
        escribir(ruta, contenido)
    ok = sum(1 for r in hechas.values() if r.get("resultado") == "ok")
    print(f"Resultado: {n} ediciones procesadas en esta corrida ({errores} con error). En total van {ok} ediciones cargadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
