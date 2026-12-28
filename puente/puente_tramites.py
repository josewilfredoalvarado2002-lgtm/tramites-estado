#!/usr/bin/env python3
"""Puente entre el repositorio tramites-estado y la bóveda de Case Deck.

Lo ejecuta la app CaseDeck Motor al final de cada corrida del motor (una línea agregada en
~/Library/Application Support/CaseDeck/ejecutar.sh), así que usa el permiso de Acceso total al disco
que ya tiene esa app. No hace falta darle ese permiso a Python ni a Terminal.

Qué hace:
  1. Baja las novedades del repositorio (git pull, con tiempo límite).
  2. Copia a la bóveda solo las notas de "10 Trámites del Estado" y "11 Normativa" que cambiaron.
     En las notas de trámite y de institución reemplaza las propiedades del portal y el bloque entre
     <!-- portal:inicio --> y <!-- portal:fin -->. Conserva "Notas propias" y cualquier propiedad que agregués.
  3. Genera _Sistema/Equivalencias de instituciones.md para que confirmés la relación con tu catálogo.

Disposición de la normativa: el repositorio guarda los actos en "11 Normativa/<Tipo>/<Año>" y las ediciones en
"11 Normativa/La Gaceta". En la bóveda quedan ordenados así, y el puente traduce rutas y enlaces al copiar:
  11 Normativa/01 Fuente oficial/La Gaceta/<Año>/...
  11 Normativa/02 Instrumentos normativos/<Año>/<NN Tipo>/<AAAA-MM Mes>/<acto>.md
Además regenera los índices de esa sección (Índice de normativa, Normativa <Año>, <Tipo> <Año> y los meses).
"00 Mapa ejecutivo", "03 Por área" y "99 Sistema" son tuyas: el puente no las toca.

Normas reemplazadas: cuando el crawler vuelve a leer una edición y un acto cambia de nombre (por ejemplo, un «Otros actos»
que se separa en sus acuerdos), la nota vieja de la bóveda se MUEVE a "99 Archivo/Normativa reemplazada" con su misma
ruta. No se borra nada, y si tenía «Notas propias» queda constancia en el registro.

Notas que cambian de nombre: cuando se corrige el número de una edición o se agrega su tema al nombre, el repositorio lo
anota en estado/movidas.json. Antes de copiar, el puente mueve la nota de la bóveda al nombre nuevo (con sus Notas propias y
sus propiedades) y cambia los enlaces que la mencionan en el resto de la bóveda.

Revisión de textos (corrector, capa 2): GitHub deja en revision/hallazgos.json los posibles errores de ortografía de las
fichas. El puente los muestra en "00 Panel/Revisión de textos.md" con dos casillas por error: «Corregir» y «Dejar como
está». Lo que marcás se guarda en .casedeck/corrector.json; las correcciones se aplican al copiar la ficha (y se vuelven a
aplicar cada vez que la fuente la cambia), con una nota al pie del bloque que dice qué se corrigió.

Reglas: solo escribe dentro de "10 Trámites del Estado", "11 Normativa", "99 Archivo/Normativa reemplazada",
"00 Panel/Revisión de textos.md" y ".casedeck/corrector.json", nunca borra, no toca una nota que editaste hace
menos de 10 minutos y deja constancia en ~/Library/Application Support/CaseDeck/logs/puente_tramites.log.
Solo usa la biblioteca estándar de Python.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

SOPORTE = os.path.expanduser("~/Library/Application Support/CaseDeck")
CONFIG = os.path.join(SOPORTE, "puente_tramites.json")
ESTADO = os.path.join(SOPORTE, "puente_tramites_estado.json")
CARPETA = "10 Trámites del Estado"
CARPETAS = [CARPETA, "11 Normativa"]
INICIO = "<!-- portal:inicio -->"
FIN = "<!-- portal:fin -->"
EXTENSIONES = (".md", ".base")

# Disposición de "11 Normativa" en la bóveda
NORMATIVA = "11 Normativa"
FUENTE = "01 Fuente oficial"
INSTRUMENTOS = "02 Instrumentos normativos"
TIPOS_NORMA = {"Acuerdos": "01 Acuerdos", "Decretos": "02 Decretos", "Resoluciones": "03 Resoluciones",
               "Certificaciones": "04 Certificaciones", "Otros actos": "05 Otros actos"}
MESES = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]
INDICE_NORMATIVA = "Índice de normativa.md"

# Propiedades que administra el crawler (mismas listas que crawler/notas.py; una prueba lo verifica)
PROPIEDADES_TRAMITE = [
    "tipo", "id_portal", "titulo", "aliases", "institucion", "responsable", "modalidad", "dirigido_a",
    "costo", "tiempo_respuesta", "comparador_tiempo_dias", "comparador_complejidad", "url_ficha", "url_inicio", "actualizado_portal", "extraido", "huella",
    "estado_portal", "no_aparece_desde",
]
PROPIEDADES_INSTITUCION = ["tipo", "nombre", "siglas_comparador", "id_portal_institucion", "url_listado", "tramites_en_portal"]
# Propiedades que administra el crawler de La Gaceta (gaceta/texto.py)
PROPIEDADES_NORMA = [
    "tipo", "tipo_acto", "numero", "titulo", "emisor", "gaceta_numero", "gaceta_fecha", "gaceta", "paginas", "sumario",
    "url_pdf", "url_detalle", "extraido", "huella", "paginas_seccion_a", "paginas_seccion_b", "actos",
    "cotejo", "cotejo_detalle", "cotejo_fecha", "aviso_texto",
]
GESTIONADAS = set(PROPIEDADES_TRAMITE) | set(PROPIEDADES_INSTITUCION) | set(PROPIEDADES_NORMA)

CONFIG_POR_DEFECTO = {
    "repositorio": "~/tramites-estado",
    "boveda": "~/Library/CloudStorage/OneDrive-Personal/Case Deck/Case Deck",
    "actualizar_repositorio": True,
    "minutos_de_gracia": 10,
    "segundos_git": 60,
}


def log(msg):
    print(f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def sha_texto(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return f.read()


def escribir_atomico(ruta, contenido):
    tmp = os.path.join(os.path.dirname(ruta), f".{os.path.basename(ruta)}.puente.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(contenido)
    os.replace(tmp, ruta)


# ---------------------------------------------------------------------------
# Fusión de notas
# ---------------------------------------------------------------------------
def separar(texto):
    """Devuelve (lineas_del_frontmatter, cuerpo). Sin frontmatter: ([], texto)."""
    if not texto.startswith("---\n"):
        return [], texto
    fin = texto.find("\n---", 4)
    while fin != -1:
        cierre = texto.find("\n", fin + 1)
        linea = texto[fin + 1: cierre if cierre != -1 else len(texto)]
        if linea.strip() == "---":
            return texto[4:fin].split("\n"), (texto[cierre + 1:] if cierre != -1 else "")
        fin = texto.find("\n---", fin + 1)
    return [], texto


def bloques(lineas_fm):
    """Agrupa el frontmatter por propiedad de primer nivel, conservando el texto original."""
    salida, actual = [], None
    for ln in lineas_fm:
        m = re.match(r"^([^\s#-][^:]*):(\s|$)", ln)
        if m:
            actual = [m.group(1).strip(), [ln]]
            salida.append(actual)
        elif actual is not None:
            actual[1].append(ln)
    return salida


def fusionar(repo, boveda):
    """Nota nueva = propiedades del portal (del repositorio) + propiedades propias (de la bóveda)
    + cuerpo de la bóveda con el bloque del portal reemplazado. Devuelve None si la nota de la
    bóveda perdió los marcadores (no se toca y se avisa)."""
    fm_r, cuerpo_r = separar(repo)
    fm_b, cuerpo_b = separar(boveda)
    i_r, j_r = cuerpo_r.find(INICIO), cuerpo_r.find(FIN)
    i_b, j_b = cuerpo_b.find(INICIO), cuerpo_b.find(FIN)
    if i_r == -1 or j_r == -1 or i_b == -1 or j_b == -1 or j_b < i_b:
        return None
    bloque = cuerpo_r[i_r:j_r + len(FIN)]
    cuerpo = cuerpo_b[:i_b] + bloque + cuerpo_b[j_b + len(FIN):]
    lineas = []
    for _, ls in bloques(fm_r):
        lineas += ls
    claves_repo = {clave for clave, _ in bloques(fm_r)}
    for clave, ls in bloques(fm_b):
        # se conservan las propiedades propias de la bóveda; las que trae el repositorio las reemplazan
        if clave not in GESTIONADAS and clave not in claves_repo:
            lineas += ls
    return "---\n" + "\n".join(lineas) + "\n---\n" + cuerpo


# ---------------------------------------------------------------------------
# Disposición de la normativa en la bóveda
# ---------------------------------------------------------------------------
def _nfc(s):
    return unicodedata.normalize("NFC", s)


def destino_normativa(rel, contenido):
    """Ruta dentro de "11 Normativa" de la bóveda para una nota del repositorio (rel con "/").
    Devuelve None para las notas que el puente genera por su cuenta (el índice general)."""
    rel = _nfc(rel)
    partes = rel.split("/")
    if rel == INDICE_NORMATIVA:
        return None
    if partes[0] == "La Gaceta":
        return FUENTE + "/" + rel
    if partes[0] in TIPOS_NORMA and len(partes) == 3:
        m = re.search(r'^gaceta_fecha:\s*"?(\d{4})-(\d{2})', contenido, re.M)
        if m and 1 <= int(m.group(2)) <= 12:
            anio, mes = m.group(1), f"{m.group(1)}-{m.group(2)} {MESES[int(m.group(2))]}"
        else:
            anio, mes = partes[1], "Sin fecha"
        return f"{INSTRUMENTOS}/{anio}/{TIPOS_NORMA[partes[0]]}/{mes}/{partes[2]}"
    return rel


_ENLACE_NORMATIVA = re.compile(
    r"11 Normativa/((?:La Gaceta|" + "|".join(TIPOS_NORMA) + r")/[^\]\[|\\#\n]+)")


def mapa_normativa(origen):
    """Para cada nota del repositorio: ruta sin extensión -> ruta sin extensión en la bóveda."""
    mapa = {}
    for raiz, dirs, archivos in os.walk(origen):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for a in archivos:
            if not a.endswith(".md") or a.startswith("."):
                continue
            rel = _nfc(os.path.relpath(os.path.join(raiz, a), origen).replace(os.sep, "/"))
            if rel.split("/")[0] in TIPOS_NORMA:
                try:
                    with open(os.path.join(raiz, a), encoding="utf-8") as f:
                        cabeza = f.read(2500)
                except OSError:
                    continue
            else:
                cabeza = ""
            d = destino_normativa(rel, cabeza)
            if d:
                mapa[rel[:-3]] = d[:-3]
    return mapa


ARCHIVO_REEMPLAZADAS = "99 Archivo/Normativa reemplazada"
MOVIDAS = os.path.join("estado", "movidas.json")


class Espera(OSError):
    """Hay que dejar los cambios de nombre para la próxima corrida."""


def _libre(ruta):
    """La misma ruta, o con un número al final si ya hay un archivo con ese nombre."""
    base, n = ruta[:-3], 2
    while os.path.exists(ruta):
        ruta, n = f"{base} {n}.md", n + 1
    return ruta


def _url_pdf(ruta):
    with open(ruta, encoding="utf-8") as f:
        m = re.search(r'^url_pdf: "?(.*?)"?$', f.read(6000), re.M)
    return m.group(1) if m else None


def mover_renombradas(repo, boveda, estado, gracia_min=10, ahora=None):
    """Aplica estado/movidas.json: [{"de", "fecha", "a", "url"}], con rutas del repositorio. Mueve la nota de la bóveda
    solo si sigue siendo la misma (su url_pdf es la anotada), así que repetirlo no cambia nada. Devuelve
    {ruta vieja: ruta nueva} en la bóveda, sin extensión, de lo que movió en esta corrida. Si una nota no se puede leer o
    la estás editando, no mueve ninguna y lanza Espera: mover solo una parte podría dejar dos notas con el mismo nombre."""
    ahora = ahora or time.time()
    try:
        lista = json.loads(leer(os.path.join(repo, MOVIDAS)))
    except FileNotFoundError:
        return {}
    base = os.path.join(boveda, NORMATIVA)
    mapa = mapa_normativa(os.path.join(repo, NORMATIVA))
    pares = []
    for x in lista:
        de = _nfc(x["de"]).split("/", 1)[1]
        a = mapa.get(_nfc(x["a"]).split("/", 1)[1][:-3])
        vieja = destino_normativa(de, f'gaceta_fecha: "{x["fecha"]}"')
        if not a or not vieja or vieja == a + ".md":
            continue
        ruta, nueva = os.path.join(base, *vieja.split("/")), os.path.join(base, *(a + ".md").split("/"))
        if not (os.path.normpath(ruta).startswith(os.path.normpath(base) + os.sep)
                and os.path.normpath(nueva).startswith(os.path.normpath(base) + os.sep)):
            continue
        try:
            if not os.path.isfile(ruta) or _url_pdf(ruta) != x["url"]:
                continue
            previo = estado.get(_nfc(x["de"])) or {}
            mtime = os.path.getmtime(ruta)
            if mtime != previo.get("mtime") and ahora - mtime < gracia_min * 60:
                raise Espera(f"{vieja} se editó hace poco")
        except Espera:
            raise
        except OSError as e:
            raise Espera(f"no se pudo leer {vieja} ({type(e).__name__})") from e
        pares.append((x, ruta, nueva, vieja[:-3], a))
    # en dos pasos, porque el nombre nuevo de una nota puede ser el viejo de otra que también se mueve
    for n, (_, ruta, _, _, _) in enumerate(pares):
        os.rename(ruta, ruta + f".mover{n}")
    hechas = {}
    for n, (x, ruta, nueva, vieja, a) in enumerate(pares):
        if os.path.exists(nueva):
            nueva = _libre(os.path.join(boveda, *ARCHIVO_REEMPLAZADAS.split("/"), *(vieja + ".md").split("/")))
            log(f"AVISO {a} ya existe: la nota anterior {vieja} quedó en {ARCHIVO_REEMPLAZADAS}.")
        os.makedirs(os.path.dirname(nueva), exist_ok=True)
        os.rename(ruta + f".mover{n}", nueva)
        hechas[vieja] = a
        for clave in (_nfc(x["de"]), _nfc(x["a"])):
            estado.pop(clave, None)   # se vuelve a copiar el contenido con el nombre nuevo
    return hechas


_ENLACE_BOVEDA = re.compile(r"\[\[((?:11 Normativa/)?)([^\]\[|\\#\n]+)")


def cambiar_enlaces(contenido, movidas):
    """Cambia los enlaces de Obsidian a notas movidas: con ruta completa o solo con el nombre. Un nombre que
    correspondía a varias notas no se toca."""
    nombres = {}
    for vieja, nueva in movidas.items():
        nombres.setdefault(vieja.rsplit("/", 1)[-1], set()).add(nueva.rsplit("/", 1)[-1])

    def cambio(m):
        destino = _nfc(m.group(2)).rstrip()
        ext = ".md" if destino.endswith(".md") else ""
        destino = destino[:-3] if ext else destino
        if m.group(1):
            nuevo = movidas.get(destino)
        else:
            nuevo = next(iter(nombres[destino])) if len(nombres.get(destino, ())) == 1 else None
        return f"[[{m.group(1)}{nuevo}{ext}" if nuevo else m.group(0)
    return _ENLACE_BOVEDA.sub(cambio, contenido)


def actualizar_enlaces(boveda, movidas, archivos=None):
    """Cambia en toda la bóveda los enlaces a las notas movidas, menos en lo que el puente copia del repositorio.
    Devuelve (notas cambiadas, notas que no se pudieron leer)."""
    if archivos is None:
        archivos = []
        propias = tuple(f"{NORMATIVA}/{x}/" for x in (FUENTE, INSTRUMENTOS))
        for raiz, dirs, nombres in os.walk(boveda):
            dirs[:] = [d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(raiz, d))]
            for a in nombres:
                rel = _nfc(os.path.relpath(os.path.join(raiz, a), boveda).replace(os.sep, "/"))
                if a.endswith(".md") and not a.startswith(".") and not rel.startswith(propias):
                    archivos.append(os.path.relpath(os.path.join(raiz, a), boveda))
    cambiadas, fallidas = 0, []
    for rel in archivos:
        ruta = os.path.join(boveda, rel)
        try:
            actual = leer(ruta)
            nuevo = cambiar_enlaces(actual, movidas)
            if nuevo != actual:
                escribir_atomico(ruta, nuevo)
                cambiadas += 1
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError):
            fallidas.append(rel)
    return cambiadas, fallidas


def archivar_reemplazadas(repo, boveda, gracia_min=10, minimo_repo=500, ahora=None, movidas=None):
    """Mueve al archivo las notas de acto de la bóveda que ya no tienen origen en el repositorio.
    movidas: lo que cambió de nombre en esta corrida, para que la nota archivada no quede con enlaces viejos.
    Devuelve (cantidad, con_notas_propias). Si el repositorio parece incompleto no hace nada."""
    ahora = ahora or time.time()
    esperadas = set(mapa_normativa(os.path.join(repo, NORMATIVA)).values())
    actos_repo = sum(1 for d in esperadas if d.startswith(INSTRUMENTOS + "/"))
    base = os.path.join(boveda, NORMATIVA, INSTRUMENTOS)
    if actos_repo < minimo_repo or not os.path.isdir(base):
        return 0, []
    candidatas, total = [], 0
    for raiz, dirs, archivos in os.walk(base):
        for a in archivos:
            if not a.endswith(".md"):
                continue
            ruta = os.path.join(raiz, a)
            try:
                with open(ruta, encoding="utf-8") as f:
                    cabeza = f.read(300)
            except OSError:
                continue
            if not re.search(r'^tipo: "?norma"?$', cabeza, re.M):
                continue      # índices de año, tipo y mes: los regenera el puente
            total += 1
            rel = _nfc(os.path.relpath(ruta, os.path.join(boveda, NORMATIVA)).replace(os.sep, "/"))[:-3]
            if rel not in esperadas and ahora - os.path.getmtime(ruta) > gracia_min * 60:
                candidatas.append((ruta, rel))
    if total >= 100 and len(candidatas) > total * 0.15:
        log(f"AVISO {len(candidatas)} de {total} normas de la bóveda no están en el repositorio: parece un problema "
            "del repositorio, no se archiva nada.")
        return 0, []
    con_notas = []
    for ruta, rel in candidatas:
        destino = os.path.join(boveda, ARCHIVO_REEMPLAZADAS, rel + ".md")
        n = 2
        while os.path.exists(destino):
            destino = os.path.join(boveda, ARCHIVO_REEMPLAZADAS, f"{rel} {n}.md")
            n += 1
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        texto = leer(ruta)
        propias = texto.split(FIN, 1)[1] if FIN in texto else ""
        if re.sub(r"\s|## Notas propias", "", propias):
            con_notas.append(rel)
        os.rename(ruta, destino)
        nuevo = cambiar_enlaces(texto, movidas or {})
        if nuevo != texto:
            escribir_atomico(destino, nuevo)
    return len(candidatas), con_notas


def reescribir_enlaces(contenido, mapa):
    """Cambia los enlaces con la ruta del repositorio por la ruta de la bóveda."""
    def cambio(m):
        viejo = _nfc(m.group(1)).rstrip()
        nuevo = mapa.get(viejo)
        if nuevo is None and viejo.startswith("La Gaceta/"):
            nuevo = FUENTE + "/" + viejo
        return "11 Normativa/" + (nuevo if nuevo else m.group(1))
    return _ENLACE_NORMATIVA.sub(cambio, contenido)


def _escribir_si_cambia(ruta, texto):
    try:
        if leer(ruta) == texto:
            return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    escribir_atomico(ruta, texto)
    return True


def _titulo_de(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            m = re.search(r'^titulo:\s*"?(.*?)"?\s*$', f.read(2500), re.M)
    except OSError:
        m = None
    t = (m.group(1) if m else "") or os.path.basename(ruta)[:-3]
    return t.replace("|", "/").replace("[", "(").replace("]", ")")


def indices_normativa(boveda):
    """Regenera los índices de 11 Normativa a partir de lo que hay en la bóveda. Devuelve cuántos cambió."""
    base = os.path.join(boveda, NORMATIVA)
    inst = os.path.join(base, INSTRUMENTOS)
    cab = '---\ntipo: "normativa_indice"\n---\n\n'
    cambios, anios = 0, []
    if os.path.isdir(inst):
        anios = sorted(_nfc(d) for d in os.listdir(inst) if d.isdigit() and os.path.isdir(os.path.join(inst, d)))
    for anio in anios:
        tipos = []
        for carpeta_tipo in sorted(_nfc(d) for d in os.listdir(os.path.join(inst, anio))):
            dir_tipo = os.path.join(inst, anio, carpeta_tipo)
            if not os.path.isdir(dir_tipo) or carpeta_tipo.startswith("."):
                continue
            nombre = carpeta_tipo[3:] if re.match(r"\d\d ", carpeta_tipo) else carpeta_tipo
            ruta_tipo = f"{NORMATIVA}/{INSTRUMENTOS}/{anio}/{carpeta_tipo}"
            meses = []
            for mes in sorted(_nfc(d) for d in os.listdir(dir_tipo)):
                dir_mes = os.path.join(dir_tipo, mes)
                if not os.path.isdir(dir_mes) or mes.startswith("."):
                    continue
                notas = sorted(_nfc(a) for a in os.listdir(dir_mes) if a.endswith(".md") and not a.startswith("."))
                if not notas:
                    if os.path.exists(os.path.join(dir_tipo, mes + ".md")):     # se quedó sin notas al corregir una fecha
                        cambios += _escribir_si_cambia(os.path.join(dir_tipo, mes + ".md"), cab + f"# {nombre} · {mes}\n\n"
                                                       "No hay instrumentos con esta fecha de publicación.\n")
                    continue
                meses.append(mes)
                n = len(notas)
                L = [f"# {nombre} · {mes}", "",
                     f"{n} instrumento{'s' if n != 1 else ''} publicado{'s' if n != 1 else ''} durante este mes.", "",
                     "## Documentos"]
                L += [f"- [[{ruta_tipo}/{mes}/{a[:-3]}|{_titulo_de(os.path.join(dir_mes, a))}]]" for a in notas]
                cambios += _escribir_si_cambia(os.path.join(dir_tipo, mes + ".md"), cab + "\n".join(L) + "\n")
            if not meses:
                continue
            tipos.append((carpeta_tipo, nombre))
            L = [f"# {nombre} {anio}", "", f"Índice cronológico de {nombre.lower()} publicados durante {anio}.", "", "## Meses"]
            L += [f"- [[{ruta_tipo}/{m}|{m}]]" for m in meses]
            cambios += _escribir_si_cambia(os.path.join(dir_tipo, f"{nombre} {anio}.md"), cab + "\n".join(L) + "\n")
        L = [f"# Normativa {anio}", "", f"Puerta de entrada a los instrumentos normativos publicados durante {anio}.", "",
             "## Fuente oficial", f"- [[{NORMATIVA}/{FUENTE}/La Gaceta/La Gaceta {anio}|La Gaceta {anio}]]", "",
             "## Por tipo de instrumento"]
        L += [f"- [[{NORMATIVA}/{INSTRUMENTOS}/{anio}/{c}/{n} {anio}|{n} {anio}]]" for c, n in tipos]
        cambios += _escribir_si_cambia(os.path.join(inst, anio, f"Normativa {anio}.md"), cab + "\n".join(L) + "\n")
    gacetas = os.path.join(base, FUENTE, "La Gaceta")
    fuentes = []
    if os.path.isdir(gacetas):
        fuentes = sorted(_nfc(a)[:-3] for a in os.listdir(gacetas) if re.match(r"La Gaceta \d{4}\.md$", _nfc(a)))
    L = ["# Índice de normativa", "", "Biblioteca normativa organizada por año, tipo de instrumento y mes de publicación.", ""]
    if os.path.exists(os.path.join(base, "00 Mapa ejecutivo", "Mapa jurídico.md")):
        L += ["## Explorar por área", f"- [[{NORMATIVA}/00 Mapa ejecutivo/Mapa jurídico|Mapa jurídico]]", ""]
    L += ["## Explorar por año"] + [f"- [[{NORMATIVA}/{INSTRUMENTOS}/{a}/Normativa {a}]]" for a in anios]
    L += ["", "## Fuente oficial"] + [f"- [[{NORMATIVA}/{FUENTE}/La Gaceta/{f}]]" for f in fuentes]
    L += ["", "## Conexión con el resto de la bóveda",
          f"[[{CARPETA}/Índice de trámites|Índice de trámites]]. Es el único enlace de la normativa hacia fuera, para que en la "
          "vista de grafo se vean tres redes en cadena: Normativa, Trámites y Directorio."]
    cambios += _escribir_si_cambia(os.path.join(base, INDICE_NORMATIVA), cab + "\n".join(L) + "\n")
    return cambios


# ---------------------------------------------------------------------------
# Equivalencias con 20 Despacho/Catálogos/Instituciones (solo lectura de esa carpeta)
# ---------------------------------------------------------------------------
def _norm(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    return " ".join(s.casefold().split())


def _propiedad(fm_lineas, clave):
    for c, ls in bloques(fm_lineas):
        if c == clave:
            v = ls[0].split(":", 1)[1].strip()
            if v:
                return [v.strip('"')]
            return [x.strip()[1:].strip().strip('"') for x in ls[1:] if x.strip().startswith("-")]
    return []


def equivalencias(boveda):
    destino = os.path.join(boveda, CARPETA)
    catalogo = os.path.join(boveda, "20 Despacho/Catálogos", "Instituciones")
    candidatos = {}
    if os.path.isdir(catalogo):
        for a in sorted(os.listdir(catalogo)):
            if not a.endswith(".md") or a.startswith("."):
                continue
            nombre = a[:-3]
            try:
                fm, _ = separar(leer(os.path.join(catalogo, a)))
            except OSError:
                continue
            for n in [nombre] + _propiedad(fm, "aliases") + _propiedad(fm, "nombre") + _propiedad(fm, "siglas"):
                if n:
                    candidatos.setdefault(_norm(n), set()).add(nombre)
    filas = []
    for raiz, dirs, archivos in os.walk(destino):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "_Sistema"]
        for a in archivos:
            if not a.endswith(".md"):
                continue
            try:
                fm, _ = separar(leer(os.path.join(raiz, a)))
            except OSError:
                continue
            if _propiedad(fm, "tipo") != ["institucion_portal"]:
                continue
            nombre = (_propiedad(fm, "nombre") or [a[:-3]])[0]
            siglas = (_propiedad(fm, "siglas_comparador") or [""])[0]
            conf = (_propiedad(fm, "catalogo_case_deck") or [""])[0]
            cand = sorted(candidatos.get(_norm(nombre), set()) | (candidatos.get(_norm(siglas), set()) if siglas else set()))
            ruta = os.path.relpath(os.path.join(raiz, a[:-3]), boveda).replace(os.sep, "/")
            filas.append((nombre, ruta, a[:-3], cand, conf))
    L = ["---", "tipo: sistema", "---", "", "# Equivalencias de instituciones", "",
         "Relación entre las instituciones del portal y tus notas de `20 Despacho/Catálogos/Instituciones`. "
         "La columna de candidatas solo muestra notas cuyo nombre, alias o siglas coinciden exactamente (sin tildes ni mayúsculas). "
         "Nada se da por equivalente: para confirmar una, abrí la nota de la institución del portal y escribí en la propiedad "
         "`catalogo_case_deck` el enlace a la nota de tu catálogo. El puente regenera esta tabla y nunca escribe en 20 Despacho/Catálogos.", "",
         "Cuando una nota de tu catálogo se llama igual que la del portal, Obsidian tiene dos notas con el mismo nombre y un enlace "
         "sin ruta puede abrir la que no es. Esos casos aparecen marcados con «mismo nombre».", "",
         f"Notas en 20 Despacho/Catálogos/Instituciones: {len({n for s in candidatos.values() for n in s})}.", "",
         "| Institución en el portal | Nota del portal | Candidata en tu catálogo (por confirmar) | Confirmada en la nota |",
         "| --- | --- | --- | --- |"]
    for nombre, ruta, nota, cand, conf in sorted(filas, key=lambda x: _norm(x[0])):
        c = ", ".join(f"[[20 Despacho/Catálogos/Instituciones/{x}\\|{x}]]" + (" (mismo nombre)" if x == nota else "") for x in cand) or "Sin candidata"
        L.append(f"| {nombre.replace('|', '/')} | [[{ruta}\\|{nota}]] | {c} | {conf.replace('|', '/') or 'Pendiente'} |")
    if not filas:
        L.append("| Sin instituciones todavía | | | |")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# Corrida
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Revisión de textos (corrector, capa 2)
# ---------------------------------------------------------------------------
HALLAZGOS = os.path.join("revision", "hallazgos.json")
NOTA_REVISION = os.path.join("00 Panel", "Revisión de textos.md")
DECISIONES = os.path.join(".casedeck", "corrector.json")
MAX_EN_NOTA = 300
_MARCA = re.compile(r"^\s*- \[([ xX])\].*%%(corregir|dejar):([0-9a-f]{12})%%\s*$", re.M)
_TITULO_CORRECCIONES = "> [!note]- Correcciones hechas en Case Deck"


def solo_tilde(palabra, sugerencia):
    """Mismas letras y mayúsculas; solo cambia alguna tilde. Es lo único que se propone corregir."""
    def sin(t):
        return "".join(c for c in unicodedata.normalize("NFD", t) if c != "\u0301")
    return palabra != sugerencia and sin(palabra) == sin(sugerencia)


def leer_marcas(texto):
    """{'corregir': {ids marcados}, 'dejar': {ids marcados}} de la nota de revisión."""
    marcas = {"corregir": set(), "dejar": set()}
    for casilla, accion, hid in _MARCA.findall(texto):
        if casilla.lower() == "x":
            marcas[accion].add(hid)
    return marcas


def aplicar_correcciones(contenido, correcciones):
    """Aplica [[antes, despues, palabra, sugerencia]] solo dentro del bloque del portal y deja constancia al pie."""
    i, j = contenido.find(INICIO), contenido.find(FIN)
    if i == -1 or j < i or not correcciones:
        return contenido
    bloque, hechas = contenido[i:j], []
    for antes, despues, palabra, sugerencia in correcciones:
        if antes and antes in bloque:
            bloque = bloque.replace(antes, despues)
            linea = f"> - «{palabra}» → «{sugerencia}»"
            if linea not in hechas:
                hechas.append(linea)
    if not hechas:
        return contenido
    pie = ("\n" + _TITULO_CORRECCIONES + "\n> El texto de arriba es copia de la fuente oficial, salvo estas correcciones "
           "de ortografía que marcaste en [[00 Panel/Revisión de textos|Revisión de textos]]:\n" + "\n".join(hechas) + "\n")
    return contenido[:i] + bloque.rstrip("\n") + "\n" + pie + contenido[j:]


def huella_correcciones(lista):
    return sha_texto(json.dumps(lista, ensure_ascii=False))[:16] if lista else None


def _cita(h):
    antes = re.sub(r"\]\([^)]*\)?", "]", h["antes"].replace("\n", " "))
    antes = re.sub(r"https?://\S+", "(enlace)", antes)
    k = antes.find(h["palabra"])
    if k != -1:
        antes = antes[:k] + "**" + h["palabra"] + "**" + antes[k + len(h["palabra"]):]
    return "…" + antes.strip() + "…"


def nota_revision(pendientes, total_fichas, n_corregidas, n_dejadas, fecha):
    fichas = {n for h in pendientes for n in h["notas"]}
    lineas = ["> [!info] Cómo se usa",
              "> LanguageTool leyó las fichas de trámites y encontró estas **tildes** que posiblemente faltan o sobran. "
              "Solo se proponen tildes: nunca se agregan ni se cambian palabras de la fuente.",
              "> - Marcá **Corregir** y la ficha queda corregida en la próxima hora. Al pie de la ficha queda dicho qué se corrigió.",
              "> - Marcá **Dejar como está** si el texto está bien: un nombre, una sigla, un término técnico.",
              "> - Si el mismo texto aparece en varias fichas, una sola marca sirve para todas.",
              "> - Lo que marqués sale de esta lista. Lo que no marqués sigue pendiente.", "",
              f"**Pendientes:** {len(pendientes)} en {len(fichas)} fichas · "
              f"**Corregidos:** {n_corregidas} · **Dejados como están:** {n_dejadas} · "
              f"**Fichas revisadas:** {total_fichas} · **Última revisión:** {fecha}", ""]
    if len(pendientes) > MAX_EN_NOTA:
        lineas += [f"> [!note] Se muestran los primeros {MAX_EN_NOTA}. A medida que los marqués, aparecen los siguientes.", ""]
    # primero lo que se repite en varias fichas (una marca corrige todas), después cada institución
    orden = sorted(pendientes, key=lambda h: (len(h["notas"]) == 1, h["institucion"] if len(h["notas"]) == 1 else "",
                                              -len(h["notas"]), h["titulos"][0], h["id"]))
    inst = None
    for h in orden[:MAX_EN_NOTA]:
        grupo = "En varias fichas" if len(h["notas"]) > 1 else h["institucion"]
        if grupo != inst:
            inst = grupo
            lineas += [f"## {inst}", ""]
        def corto(t, n=70):
            return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"
        enlaces = [f"[[{n[:-3]}|{corto(t)}]]" for n, t in zip(h["notas"], h["titulos"])]
        if len(enlaces) == 1:
            donde = f"**{enlaces[0]}** · *{h['seccion'] or 'Texto'}*"
        else:
            donde = (f"**En {len(enlaces)} fichas de {h['institucion']}**, por ejemplo " + ", ".join(enlaces[:3]) +
                     f" · *{h['seccion'] or 'Texto'}*")
        lineas += [donde, f"> {_cita(h)}", f"> *{h['mensaje']}*",
                   f"- [ ] Corregir: «{h['palabra']}» → «{h['sugerencia']}» %%corregir:{h['id']}%%",
                   f"- [ ] Dejar como está %%dejar:{h['id']}%%", ""]
    if not pendientes:
        lineas += ["No hay nada pendiente.", ""]
    return "\n".join(lineas)


def corrector(repo, boveda, gracia_seg=120, ahora=None):
    """Lee las marcas de la nota de revisión, guarda las decisiones y regenera la nota.
    Devuelve {ruta_de_nota: [[antes, despues, palabra, sugerencia], ...]} con las correcciones aprobadas."""
    ahora = ahora or time.time()
    ruta_dec = os.path.join(boveda, DECISIONES)
    try:
        with open(ruta_dec, encoding="utf-8") as f:
            dec = json.load(f)
    except (OSError, ValueError):
        dec = {}
    dec.setdefault("corregir", {})
    dec.setdefault("dejar", [])
    try:
        with open(os.path.join(repo, HALLAZGOS), encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        datos = None
    ruta_nota = os.path.join(boveda, NOTA_REVISION)
    if datos is not None:
        hallazgos = datos.get("hallazgos", [])
        por_id = {h["id"]: h for h in hallazgos}
        # una edición tuya reciente se respeta; lo que escribió el propio puente no cuenta como edición
        editando = (os.path.exists(ruta_nota) and os.path.getmtime(ruta_nota) != dec.get("mtime_nota")
                    and ahora - os.path.getmtime(ruta_nota) < gracia_seg)
        if not editando:
            marcas = leer_marcas(leer(ruta_nota)) if os.path.exists(ruta_nota) else {"corregir": set(), "dejar": set()}
            dudosas = marcas["corregir"] & marcas["dejar"]          # las dos casillas: no se hace nada
            cambio = False
            for hid in sorted(marcas["corregir"] - dudosas):
                h = por_id.get(hid)
                if h and hid not in dec["corregir"]:
                    dec["corregir"][hid] = {k: h[k] for k in ("notas", "antes", "despues", "palabra", "sugerencia")}
                    cambio = True
            for hid in sorted(marcas["dejar"] - dudosas):
                if hid in por_id and hid not in dec["dejar"]:
                    dec["dejar"].append(hid)
                    cambio = True
            # una ficha nueva con un texto ya aprobado recibe la misma corrección
            for hid, c in dec["corregir"].items():
                nuevas = [n for n in (por_id.get(hid) or {}).get("notas", []) if n not in c["notas"]]
                if nuevas:
                    c["notas"] += nuevas
                    cambio = True
            if cambio:
                os.makedirs(os.path.dirname(ruta_dec), exist_ok=True)
                escribir_atomico(ruta_dec, json.dumps(dec, ensure_ascii=False, indent=1))
                log(f"Revisión de textos: {len(dec['corregir'])} correcciones aprobadas, "
                    f"{len(dec['dejar'])} dejadas como están.")
            decididas = set(dec["corregir"]) | set(dec["dejar"])
            pendientes = [h for h in hallazgos if h["id"] not in decididas and solo_tilde(h["palabra"], h["sugerencia"])]
            texto = nota_revision(pendientes, datos.get("fichas_revisadas", 0), len(dec["corregir"]),
                                  len(dec["dejar"]), datos.get("fecha", ""))
            if _escribir_si_cambia(ruta_nota, texto) or dec.get("mtime_nota") != os.path.getmtime(ruta_nota):
                dec["mtime_nota"] = os.path.getmtime(ruta_nota)
                os.makedirs(os.path.dirname(ruta_dec), exist_ok=True)
                escribir_atomico(ruta_dec, json.dumps(dec, ensure_ascii=False, indent=1))
    por_nota = {}
    for hid, c in sorted(dec["corregir"].items()):
        for n in c["notas"]:
            por_nota.setdefault(n, []).append([c["antes"], c["despues"], c["palabra"], c["sugerencia"]])
    return por_nota


def cargar_config():
    cfg = dict(CONFIG_POR_DEFECTO)
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    cfg["repositorio"] = os.path.expanduser(cfg["repositorio"])
    cfg["boveda"] = os.path.expanduser(cfg["boveda"])
    return cfg


def actualizar_repo(repo, segundos):
    try:
        r = subprocess.run(["git", "-C", repo, "pull", "--ff-only", "--quiet"], capture_output=True, text=True,
                           timeout=segundos, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if r.returncode != 0:
            log(f"AVISO git pull terminó con código {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}. Se usa la copia local.")
    except subprocess.TimeoutExpired:
        log(f"AVISO git pull tardó más de {segundos} s. Se usa la copia local.")
    except FileNotFoundError:
        log("AVISO no se encontró git. Se usa la copia local.")


def dentro_de(base, ruta):
    base = os.path.realpath(base)
    ruta = os.path.realpath(ruta)
    return ruta == base or ruta.startswith(base + os.sep)


def sincronizar(repo, boveda, estado, gracia_min=10, ahora=None, carpeta=CARPETA, correcciones=None):
    """Copia las notas que cambiaron. Devuelve un resumen."""
    ahora = ahora or time.time()
    origen = os.path.join(repo, carpeta)
    destino = os.path.join(boveda, carpeta)
    res = {"nuevas": 0, "actualizadas": 0, "iguales": 0, "en_edicion": 0, "sin_marcadores": [], "rechazadas": [],
           "pendientes": []}
    if not os.path.isdir(origen):
        log(f"AVISO no existe {origen}; nada que copiar.")
        return res
    os.makedirs(destino, exist_ok=True)
    normativa = _nfc(carpeta) == NORMATIVA
    mapa = mapa_normativa(origen) if normativa else {}
    for raiz, dirs, archivos in os.walk(origen):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(raiz, d)))
        for a in sorted(archivos):
            try:
                src = os.path.join(raiz, a)
                if a.startswith(".") or not a.endswith(EXTENSIONES) or os.path.islink(src):
                    continue
                rel = os.path.relpath(src, origen)
                if any(p in ("..", "") for p in rel.split(os.sep)):
                    res["rechazadas"].append(rel)
                    continue
                contenido = leer(src)
                h = sha_texto(contenido)
                rel_destino = rel
                if normativa:
                    # la huella es la del repositorio; la ruta y los enlaces se traducen a la disposición de la bóveda
                    rel_destino = destino_normativa(rel.replace(os.sep, "/"), contenido)
                    if rel_destino is None:
                        continue
                    rel_destino = rel_destino.replace("/", os.sep)
                    contenido = reescribir_enlaces(contenido, mapa)
                dst = os.path.normpath(os.path.join(destino, rel_destino))
                if not dst.startswith(os.path.normpath(destino) + os.sep):
                    res["rechazadas"].append(rel)
                    continue
                clave = carpeta + "/" + rel.replace(os.sep, "/")
                lista = (correcciones or {}).get(_nfc(clave))
                hc = huella_correcciones(lista)
                if lista:
                    contenido = aplicar_correcciones(contenido, lista)
                existe = os.path.exists(dst)
                previo = estado.get(clave) or {}
                if previo.get("huella") == h and previo.get("correcciones") == hc and existe:
                    res["iguales"] += 1
                    continue
                # antes de crear carpetas se comprueba que la parte que ya existe no salga de la carpeta 10
                existente = os.path.dirname(dst)
                while not os.path.exists(existente):
                    existente = os.path.dirname(existente)
                if not dentro_de(destino, existente) or os.path.islink(dst):
                    res["rechazadas"].append(rel)
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not existe:
                    escribir_atomico(dst, contenido)
                    estado[clave] = {"huella": h, "mtime": os.path.getmtime(dst)}
                    if hc:
                        estado[clave]["correcciones"] = hc
                    res["nuevas"] += 1
                    continue
                mtime = os.path.getmtime(dst)
                # una nota que vos modificaste hace poco se deja para la siguiente corrida;
                # lo que escribió el propio puente no cuenta como edición
                if mtime != previo.get("mtime") and ahora - mtime < gracia_min * 60:
                    res["en_edicion"] += 1
                    continue
                actual = leer(dst)
                if INICIO in contenido:
                    nuevo = fusionar(contenido, actual)
                    if nuevo is None:
                        res["sin_marcadores"].append(clave)
                        continue
                else:
                    nuevo = contenido
                if nuevo != actual:
                    escribir_atomico(dst, nuevo)
                    res["actualizadas"] += 1
                else:
                    res["iguales"] += 1
                estado[clave] = {"huella": h, "mtime": os.path.getmtime(dst)}
                if hc:
                    estado[clave]["correcciones"] = hc
            except OSError as e:
                # típico de OneDrive con archivos solo en la nube (TimeoutError): se reintenta la próxima vez
                res["pendientes"].append(f"{carpeta}/{a}: {type(e).__name__}")
    return res


def renombrar(repo, boveda, estado, gracia_min=10):
    """Mueve las notas que cambiaron de nombre y corrige los enlaces. Lo que no se pudo leer queda anotado en el estado."""
    pendientes = []
    for p in estado.get("enlaces_pendientes") or []:
        _, fallidas = actualizar_enlaces(boveda, p["movidas"], p["archivos"])
        if fallidas:
            pendientes.append({"movidas": p["movidas"], "archivos": fallidas})
    movidas = mover_renombradas(repo, boveda, estado.setdefault("aplicadas", {}), gracia_min)
    if movidas:
        n, fallidas = actualizar_enlaces(boveda, movidas)
        log(f"Normativa: {len(movidas)} notas cambiaron de nombre; enlaces corregidos en {n} notas.")
        if fallidas:
            pendientes.append({"movidas": movidas, "archivos": fallidas})
            log(f"AVISO {len(fallidas)} notas no se pudieron leer para corregir enlaces; se reintentan.")
    if pendientes:
        estado["enlaces_pendientes"] = pendientes
    else:
        estado.pop("enlaces_pendientes", None)
    return movidas


def main():
    cfg = cargar_config()
    repo, boveda = cfg["repositorio"], cfg["boveda"]
    if not os.path.isdir(os.path.join(boveda, ".casedeck")):
        log(f"ERROR no encuentro la bóveda de Case Deck en {boveda}. Revisá {CONFIG}.")
        return 1
    if dentro_de(boveda, repo) or os.path.exists(os.path.join(boveda, ".git")):
        log("ERROR el repositorio no puede estar dentro de la bóveda (ni puede haber una carpeta .git en ella).")
        return 1
    if not os.path.isdir(os.path.join(repo, ".git")):
        log(f"ERROR no encuentro el repositorio en {repo}. Revisá {CONFIG}.")
        return 1
    if cfg.get("actualizar_repositorio", True):
        actualizar_repo(repo, int(cfg.get("segundos_git", 60)))
    try:
        with open(ESTADO, encoding="utf-8") as f:
            estado = json.load(f)
    except (OSError, ValueError):
        estado = {}
    try:
        correcciones = {_nfc(k): v for k, v in corrector(repo, boveda).items()}
    except (OSError, ValueError, KeyError, TypeError) as e:
        log(f"AVISO no se pudo actualizar la Revisión de textos ({type(e).__name__}); se reintenta la próxima vez.")
        correcciones = {}
    res = None
    renombradas = {}
    for carpeta in CARPETAS:
        if _nfc(carpeta) == NORMATIVA:
            try:
                renombradas = renombrar(repo, boveda, estado, int(cfg.get("minutos_de_gracia", 10)))
            except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
                log(f"AVISO no se pudieron aplicar los cambios de nombre ({type(e).__name__}: {e}); la normativa se deja "
                    "como está hasta la próxima corrida.")
                continue
        r = sincronizar(repo, boveda, estado.setdefault("aplicadas", {}), int(cfg.get("minutos_de_gracia", 10)),
                        carpeta=carpeta, correcciones=correcciones)
        if _nfc(carpeta) == NORMATIVA and os.path.isdir(os.path.join(boveda, NORMATIVA)):
            falta = not os.path.exists(os.path.join(boveda, NORMATIVA, INDICE_NORMATIVA))
            movidas, con_notas = archivar_reemplazadas(repo, boveda, int(cfg.get("minutos_de_gracia", 10)),
                                                         movidas=renombradas)
            if movidas:
                log(f"Normativa: {movidas} notas reemplazadas movidas a {ARCHIVO_REEMPLAZADAS}.")
            for c in con_notas:
                log(f"AVISO {c} tenía Notas propias: quedó en {ARCHIVO_REEMPLAZADAS}; pasalas a la nota nueva.")
            if r["nuevas"] or falta or movidas or r["actualizadas"]:
                log(f"Normativa: {indices_normativa(boveda)} índices regenerados.")
        if res is None:
            res = r
        else:
            for k, v in r.items():
                res[k] += v
    hoy = dt.date.today().isoformat()
    if res["nuevas"] or res["actualizadas"] or estado.get("equivalencias") != hoy:
        ruta = os.path.join(boveda, CARPETA, "_Sistema", "Equivalencias de instituciones.md")
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        try:
            texto = equivalencias(boveda)
            try:
                igual = leer(ruta) == texto
            except OSError:
                igual = False
            if not igual:
                escribir_atomico(ruta, texto)
            estado["equivalencias"] = hoy
        except OSError as e:
            log(f"AVISO no se regeneró Equivalencias de instituciones ({type(e).__name__}); se reintenta la próxima vez.")
    escribir_atomico(ESTADO, json.dumps(estado, ensure_ascii=False, indent=1))
    log(f"Puente: {res['nuevas']} nuevas, {res['actualizadas']} actualizadas, {res['iguales']} sin cambios, "
        f"{res['en_edicion']} en edición (se reintentan en la próxima corrida).")
    if res.get("pendientes"):
        log(f"AVISO {len(res['pendientes'])} notas no se pudieron leer a tiempo (OneDrive las tiene solo en la nube); "
            f"se reintentan en la próxima corrida. Primera: {res['pendientes'][0]}")
    for c in res["sin_marcadores"]:
        log(f"AVISO {c}: la nota de la bóveda perdió los marcadores portal:inicio/portal:fin; no se tocó.")
    for c in res["rechazadas"]:
        log(f"AVISO ruta rechazada por seguridad: {c}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        log(f"ERROR inesperado en el puente: {type(e).__name__}: {e}")
        sys.exit(1)
