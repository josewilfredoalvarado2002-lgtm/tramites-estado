"""Nombre de cada edición de La Gaceta: «La Gaceta NÚMERO (FECHA) - Tema +N».

El tema se escribe en estado/temas.json, con el número del portal como clave, después de leer el texto del acto de mayor
peso. Este programa nunca lo redacta ni lo deduce: una edición que no está en la lista se llama «Tema por revisar», y una
sin actos, «Sin texto extraído». Un tema que empieza con «*» indica que todos los actos son del mismo tipo: «Tipo (n)».

Uso:  python3 -m gaceta.nombres      (aplica los cambios hechos en estado/temas.json y anota cada uno en estado/movidas.json)
"""
import json
import os
import re
import sys

from . import texto as T

TEMAS = "estado/temas.json"
MOVIDAS = "estado/movidas.json"
SIN_TEXTO, SIN_TEMA = "Sin texto extraído", "Tema por revisar"
MAXIMO = 45
# el enlace de un acto a su edición, en las propiedades (|) y en la tabla (\\|)
_ENLACE_EDICION = re.compile(rf"\[\[{T.CARPETA}/La Gaceta/\d{{4}}/La Gaceta \d+ \([^\]\[|\\]*(\\?\|)")


def cargar_temas():
    from . import extraer as E
    temas = E.cargar(os.path.join(E.RAIZ, *TEMAS.split("/")), {})
    malos = [k for k, t in temas.items() if not t.strip("* ") or len(t.lstrip("*")) > MAXIMO or t.lstrip("*") != T._archivo(t.lstrip("*"))]
    if malos:
        raise ValueError(f"{TEMAS}: temas vacíos, de más de {MAXIMO} caracteres o con signos no permitidos: {malos[:10]}")
    return temas


def cuantos(notas):
    """Actos de la edición. Las partes de un mismo acto (mismo tipo y número) cuentan una vez."""
    sin_numero = ("Certificaci", "Otros actos")
    nombres = [r.rsplit("/", 1)[-1] for r in notas]
    return len({x if x.startswith(sin_numero) else x.split(" (Gaceta")[0] for x in nombres})


def nombre(tema, notas):
    """Lo que va después de la fecha."""
    n = cuantos(notas)
    if not n:
        return SIN_TEXTO
    if not tema:
        return SIN_TEMA
    if tema.startswith("*"):
        return f"{tema[1:]} ({n})" if n > 1 else tema[1:]
    return f"{tema} +{n - 1}" if n > 1 else tema


def nombrar(hechas):
    """Pone a cada edición su nombre: mueve la nota, corrige el enlace de sus actos y anota el cambio para el puente.
    Repetirlo no cambia nada. Devuelve cuántas cambiaron."""
    from . import cotejar as C
    from . import extraer as E
    en_disco = lambda rel: os.path.join(E.RAIZ, *rel.split("/"))

    def leer(rel):      # tal cual, sin convertir los retornos de carro que traen algunas fórmulas
        with open(en_disco(rel), encoding="utf-8", newline="") as f:
            return f.read()
    if not os.path.exists(en_disco(TEMAS)):
        return 0
    temas, pares, actos, notas, viejas = cargar_temas(), [], {}, {}, []
    for clave, r in hechas.items():
        if r.get("resultado") != "ok":
            continue
        previa, url_previa = r.pop("ruta_previa", None), r.pop("url_previa", None)
        i = r.get("impresa") or {"numero": int(clave), "fecha": r["fecha"]}
        propio = "" if "pdf_de_otra" in r else nombre(temas.get(clave), r.get("notas") or [])
        nueva = T.ruta_edicion({**i, "nombre": propio}, "pdf_de_otra" in r)
        for rel in r.get("notas") or []:
            nota = leer(rel)
            bien = _ENLACE_EDICION.sub(lambda m: f"[[{nueva[:-3]}{m.group(1)}", nota)
            if bien != nota:
                actos[rel] = bien
        if nueva == r["ruta"] and previa in (None, nueva):
            continue
        if nueva in notas:
            raise ValueError(f"dos ediciones con el mismo nombre: {nueva}")
        notas[nueva] = leer(r["ruta"])
        url = url_previa or C.propiedad(notas[nueva], "url_pdf")
        for de in {r["ruta"], previa} - {None, nueva}:
            pares.append((de, i["fecha"], nueva, url))
            viejas.append(de)
        r["ruta"] = nueva
    ocupadas = {r.get("ruta") for r in hechas.values()} | set(notas)
    for rel in viejas:
        if rel not in ocupadas and os.path.exists(en_disco(rel)):
            os.remove(en_disco(rel))
    for rel, texto in {**actos, **notas}.items():
        E.escribir(rel, texto)
    if pares:
        lista = C.anotar_movidas(E.cargar(en_disco(MOVIDAS), []), sorted(pares))
        E.escribir(MOVIDAS, json.dumps(lista, ensure_ascii=False, indent=1) + "\n")
    return len(notas)


def main():
    from . import cotejar as C
    from . import extraer as E
    estado = E.cargar(E.ESTADO, None)
    if not estado:
        print("No se pudo leer estado/gaceta.json; no se cambió nada.")
        return 1
    n = nombrar(estado["ediciones"])
    E.escribir("estado/gaceta.json", json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))
    C.indices(estado["ediciones"])
    faltan = [r["ruta"].rsplit("/", 1)[-1][:-3] for r in estado["ediciones"].values() if r.get("ruta", "").endswith(f" - {SIN_TEMA}.md")]
    print(f"{n} ediciones cambiaron de nombre. Sin tema: {len(faltan)}.")
    for x in sorted(faltan):
        print("  " + x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
