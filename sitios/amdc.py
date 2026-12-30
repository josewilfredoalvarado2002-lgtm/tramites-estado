"""
Lector del sitio de la Alcaldía Municipal del Distrito Central (AMDC) y de la UMAPS.

Cada dependencia publica muchos trámites en una sola página, así que aquí se separan: un trámite = una ficha.
El texto se copia literal; solo se cambia el armado (viñetas, números de lista y saltos de línea).
Cuatro tipos de página ("modo"):
- acordeon: paneles desplegables, uno por trámite (amdc.hn)
- tarjetas: una tarjeta con la definición del trámite y, debajo, sus paneles de requisitos (gcc.amdc.hn)
- umaps: paneles desplegables del sitio de la UMAPS
- pagina: una página por trámite (gac.amdc.hn)
"""
import hashlib
import re
from urllib.parse import urljoin, urlparse

from bs4 import NavigableString
from bs4.element import PreformattedString

from adaptadores import _es_documento, _leer_doc, norm_id
from estructura import analizar_documento
from nucleo import Ficha, base, limpiar, log

BLOQUES = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "table", "tr", "section", "ul", "ol", "article", "blockquote"}
SIN_TEXTO = {"script", "style", "svg", "noscript", "iframe", "title", "meta", "link", "head"}
_DESCARGA = re.compile(r"^\W*(descargar|decargar|llenar)\b", re.I)
_ENCABEZADO = re.compile(r"^(requisitos|procedimiento|pasos|notas?|observaci[oó]n(es)?)\b[^.]{0,70}:?$", re.I)
_FORMULARIO = re.compile(r"formulario|formato|\bF GER\b", re.I)
GENERAL = "Información general de la página"


def _es_boton(nodo):
    """Enlace que solo sirve para bajar un documento: va en «Documentos», no en el texto."""
    return nodo.name == "a" and nodo.get("href") and _es_documento(nodo["href"]) and \
        bool(_DESCARGA.match(limpiar(nodo.get_text(" "))))


def _render(nodo, en_linea=False, nivel=0):
    if isinstance(nodo, PreformattedString):
        return ""
    if isinstance(nodo, NavigableString):
        t = str(nodo).replace("\xa0", " ").replace("\r", "")
        if en_linea:
            return re.sub(r"\s*\n\s*", " ", re.sub(r"\n[ \t]*\n\s*", "\x00", t)).replace("\x00", "\n")
        # el código corta frases largas en varias líneas: se unen si la siguiente empieza en minúscula
        return re.sub(r"[ \t]*\n\s*(?=[a-záéíóúñ])", " ", re.sub(r"[ \t]*\n\s*", "\n", t))
    if nodo.name in SIN_TEXTO or _es_boton(nodo):
        return ""
    if nodo.name == "br":
        return "\n"
    if nodo.name in ("ul", "ol"):
        numerada = nodo.name == "ol" or "uk-list-decimal" in (nodo.get("class") or [])
        n = int(nodo.get("start") or 1) if str(nodo.get("start") or "1").isdigit() else 1
        letras = nodo.get("type") == "a" or "lower-alpha" in (nodo.get("style") or "")
        lineas = []
        for h in nodo.children:
            if getattr(h, "name", None) != "li":
                t = _render(h, True, nivel).strip()
                if t:
                    lineas.append(t)
                continue
            t = re.sub(r"\n{2,}", "\n", _render(h, True, nivel + 1).strip())
            if not t:
                continue
            if "list-style-type: none" in (h.get("style") or ""):
                marca = ""
            elif numerada:
                marca = f"{chr(96 + n)}) " if letras and n <= 26 else f"{n}. "
                n += 1
            else:
                marca = "- "
            if numerada and t.startswith(marca):
                marca = ""   # el sitio ya escribió el número
            cuerpo = t.split("\n")
            sangria = "    " if marca or numerada else ""
            lineas.append(marca + cuerpo[0] + "".join("\n" + sangria + l for l in cuerpo[1:]))
        return "\n" + "\n".join(lineas) + "\n"
    if nodo.name == "tr":
        celdas = [re.sub(r"\s*\n\s*", " / ", _render(c, True, nivel).strip()) for c in nodo.find_all(["td", "th"], recursive=False)]
        return "\n" + " | ".join(c for c in celdas if c) + "\n"
    hijos = [h for h in nodo.children if getattr(h, "name", None)]
    if nodo.name == "div" and len(hijos) == 2 and all(h.name == "span" for h in hijos):
        # renglón de una tarifa: concepto y monto
        return "\n" + ": ".join(_render(h, True, nivel).strip() for h in hijos) + "\n"
    linea = en_linea or nodo.name in ("p", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6")
    t = "".join(_render(h, linea, nivel) for h in nodo.children)
    return f"\n{t}\n" if nodo.name in BLOQUES else t


def texto_fiel(nodo):
    lineas = []
    for l in _render(nodo).split("\n"):
        sangria = " " * (len(re.match(r" *", l).group(0)) // 4 * 4)
        l = re.sub(r"[ \t]+", " ", l).strip()
        if l and l not in ("-", "•"):
            lineas.append(sangria + l)
    return "\n".join(lineas)


def _secciones(texto, inicial):
    """Parte el texto donde el sitio pone un encabezado (Requisitos:, Procedimiento:, Nota:...)."""
    res, actual, buf = {}, inicial, []

    def cerrar():
        t = "\n".join(buf).strip("\n")
        if t:
            k, n = actual, 2
            while k in res:
                k, n = f"{actual} ({n})", n + 1
            res[k] = t
    for l in texto.split("\n"):
        if _ENCABEZADO.match(l) and not l.startswith((" ", "- ")) and len(l) <= 90:
            cerrar()
            actual, buf = l.rstrip(": "), []
        else:
            buf.append(l)
    cerrar()
    return res


def _enlaces(nodo, url):
    docs, vistos = [], set()
    for a in nodo.find_all("a", href=True):
        u = urljoin(url, a["href"].strip())
        if not _es_documento(u) or u in vistos:
            continue
        vistos.add(u)
        docs.append((limpiar(re.sub(r"\s+", " ", a.get_text(" "))) or u.rsplit("/", 1)[-1], u))
    return docs


def _palabras(t):
    return re.findall(r"\w+", (t or "").lower())


def _agregar_documentos(cli, f, enlaces, leidos):
    """Lee cada documento enlazado. Su texto entra a la ficha solo si trae requisitos que la página no dice
    con las mismas palabras; un formulario para llenar queda enlazado, sin copiar sus casillas."""
    pagina = set(_palabras("\n".join(f.secciones.values())))
    en_pagina = f.tiene_requisitos() or f._lista_en_pagina()
    for nombre, u in enlaces:
        if u not in leidos:
            leidos[u] = _leer_doc(cli, nombre, u)
        d = dict(leidos[u], nombre=nombre)
        f.documentos.append(d)
        if d.get("aviso"):
            f.avisos.append(f"{nombre}: {d['aviso']}")
        if not d["texto"]:
            continue
        a = analizar_documento(d["texto"], f.titulo, nombre)
        d["formulario"] = a["formulario"] and not a["requisitos"]
        if not a["requisitos"]:
            continue
        nuevas = [p for p in _palabras(d["texto"]) if p not in pagina]
        if pagina and len(nuevas) <= 0.03 * max(1, len(_palabras(d["texto"]))):
            continue
        if en_pagina and _FORMULARIO.search(nombre):
            # los requisitos ya están en la página: las casillas del formulario no son requisitos
            d["formulario"] = True
            f.avisos.append(f"{nombre}: el formulario trae texto que no está en la página y no se copió aquí; abrilo antes de presentar")
            continue
        if en_pagina:
            f.avisos.append(f"{nombre}: el documento no dice exactamente lo mismo que la página; compará los dos textos")
        m = re.search(r"(?<!\d)(\d\d)[.-](\d\d)[.-](\d\d)(?!\d)", u.rsplit("/", 1)[-1])
        if m:
            f.avisos.append(f"{nombre}: el nombre del archivo lleva la fecha {'/'.join(m.groups())}; los requisitos pueden haber cambiado, confirmalos")
        for k, v in a["secciones"].items():
            if k.startswith("Para qué"):
                continue   # en estos formularios es la suma de la solicitud, no la finalidad del trámite
            f.secciones[f"{k} — {nombre}"] = v


def _ficha(siglas, url, categoria, titulo, secciones, general="", fecha=""):
    titulo = limpiar(re.sub(r"^[IVX]+\.\s+", "", titulo))
    f = Ficha(siglas=siglas, id_local=hashlib.sha1(norm_id(f"{categoria}|{titulo}").encode()).hexdigest()[:8],
              titulo=titulo, url_ficha=url, categoria=categoria, actualizado_fuente=fecha, secciones=dict(secciones))
    f.elegida = True
    if general:
        f.secciones[GENERAL] = general
    return f


def _titulo_inicial(titulo):
    return "Requisitos" if re.match(r"(I|V|X)*\.?\s*requisitos", titulo, re.I) else "Contenido"


def _acordeon(sopa, url, omitir, partir):
    """[(título, secciones, enlaces)], texto común de la página."""
    items = []
    cont = sopa.select_one(".entry-content")
    for p in cont.select(".wpsm_panel"):
        titulo, cuerpo = limpiar(p.select_one(".ac_title_class").get_text(" ")), p.select_one(".wpsm_panel-body")
        titulo = re.sub(r"\s+", " ", titulo)
        if omitir and re.search(omitir, titulo, re.I):
            continue
        texto, enlaces = texto_fiel(cuerpo), _enlaces(cuerpo, url)
        items.append((titulo, _secciones(texto, _titulo_inicial(titulo)), enlaces))
        for desde, nombre in partir.items():
            # otro trámite dentro del mismo panel: desde la línea «desde» también lleva ficha propia
            lineas = texto.split("\n")
            i = next((i for i, l in enumerate(lineas) if _palabras(l) == _palabras(desde)), None)
            if i is not None:
                items.append((nombre, _secciones("\n".join(lineas[i:]), _titulo_inicial(nombre)), enlaces))
    for g in cont.select(".wpsm_panel-group"):
        g.decompose()
    h1 = cont.find("h1")
    if h1:
        h1.decompose()
    return items, texto_fiel(cont), _enlaces(cont, url)


def _tarjetas(sopa, url):
    items = []
    for w in sopa.select("[data-widget_type]"):
        tipo = w["data-widget_type"]
        if tipo.startswith("html") and w.select_one(".card-header h5"):
            h = w.select_one(".card-header h5")
            titulo = re.sub(r"\s+", " ", limpiar(h.get_text(" ")))
            h.decompose()
            desc = texto_fiel(w)
            items.append((titulo, {"Descripción": desc} if desc else {}, []))
        elif items and tipo.startswith("shortcode"):
            for p in w.select(".wpsm_panel"):
                k = base = re.sub(r"\s+", " ", limpiar(p.select_one(".ac_title_class").get_text(" ")))
                n, sec = 2, items[-1][1]
                while k in sec:
                    k, n = f"{base} ({n})", n + 1
                sec[k] = texto_fiel(p.select_one(".wpsm_panel-body"))
                items[-1][2].extend(_enlaces(p, url))
        elif items and tipo.startswith("button"):
            items[-1][2].extend(_enlaces(w, url))
    return items, "", []


def _umaps(sopa, url):
    items = []
    for c in sopa.select("#accordion .card"):
        cuerpo = c.select_one(".collapse")
        items.append((re.sub(r"\s+", " ", limpiar(c.select_one(".card-header").get_text(" "))),
                      {"Requisitos": texto_fiel(cuerpo)}, _enlaces(cuerpo, url)))
    t = sopa.select_one("[data-widget_type^=witr_section_title]")
    return items, texto_fiel(t) if t else "", []


def _pagina(sopa, url):
    cont = sopa.select_one(".pageContent")
    col = cont.select_one('[class*="uk-width-2-3"]') or cont
    enlaces = _enlaces(cont, url)
    secciones, actual, buf = {}, "Contenido", []
    for h in col.find_all(["h2", "h3"]):
        h.insert(0, "\x01")
    for l in texto_fiel(col).split("\n") + ["\x01"]:
        if l.startswith("\x01"):
            if buf:
                secciones[actual] = "\n".join(buf)
            actual, buf = l[1:].strip().rstrip(":"), []
        else:
            buf.append(l)
    titulo = re.sub(r"\s+", " ", limpiar(sopa.select_one(".breadTitle").get_text(" ")))
    return [(titulo, secciones, enlaces)], "", []


def amdc(cli, siglas, paginas):
    fichas, errores, leidos, ids = [], [], {}, set()
    cli.reintentar_404 = False   # el sitio enlaza varios PDF que ya no existen
    for p in paginas:
        try:
            sopa, final = cli.sopa(p["url"])
            mod = sopa.find("meta", property="article:modified_time")
            fecha = mod.get("content", "")[:10] if mod else ""
            if p["modo"] == "acordeon":
                items, general, comunes = _acordeon(sopa, final, p.get("omitir"), p.get("partir", {}))
            else:
                items, general, comunes = {"tarjetas": _tarjetas, "umaps": _umaps, "pagina": _pagina}[p["modo"]](sopa, final)
            if not items:
                raise RuntimeError("la página ya no tiene el armado que se espera: no se encontró ningún trámite")
            if not p.get("general", True):
                general = ""
            for titulo, secciones, enlaces in items:
                f = _ficha(siglas, final, p["categoria"], titulo, secciones, general, fecha)
                f.dominio = base(urlparse(final).hostname)
                f.avisos += [a for patron, a in p.get("avisos", {}).items() if re.search(patron, titulo, re.I)]
                if f.id_local in ids:
                    raise RuntimeError(f"dos trámites con el mismo nombre en {p['categoria']}: {titulo}")
                ids.add(f.id_local)
                _agregar_documentos(cli, f, enlaces + comunes, leidos)
                fichas.append(f)
            log(f"  {siglas} {p['categoria']}: {len(items)} trámites en {final}")
        except Exception as e:
            errores.append(f"{p['url']}: {type(e).__name__}: {e}")
            log(f"  ERROR {p['url']}: {type(e).__name__}: {e}")
    return fichas, errores
