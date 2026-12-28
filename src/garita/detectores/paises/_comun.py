#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lo que comparten los paquetes de país.

LA REGLA DE LOS DÍGITOS ÚNICOS

Un identificador con UN dígito verificador módulo 11 deja pasar cerca de 1 de
cada 10 cadenas de esa forma. Suena bien hasta que se recuerda contra qué
compite: números de teléfono, folios, marcas de tiempo, identificadores de
pedido. Sobre datos de la vida real ese 10% sigue siendo mucho ruido.

Por eso los identificadores de un solo dígito exigen, además de la
validación, **formato con separadores o contexto léxico en la línea**. Los de
doble dígito (CPF, CNPJ) y el IBAN pueden vivir sin eso: sus tasas están dos
órdenes de magnitud más abajo.

No es una precaución teórica. La diferencia entre una herramienta que se
conserva y una que se desinstala está casi siempre aquí.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from typing import Iterator

from ...nucleo import Hallazgo

SEPARADORES = re.compile(r"[.\-\s/]")

# Un identificador no vive dentro de un número. La mantisa de un doble en
# notación científica tiene dieciocho dígitos y un punto de por medio, así que
# se lee como «CLABE agrupada»; una tabla de constantes producía decenas de
# hallazgos. El punto decimal NO es un separador de identificador.
_ES_NUMERO = re.compile(r"[0-9][.,][0-9]|[eE][+-]?\d|0[xXbBo]")


_SEPARADORES = (",", ";", "\t", "|")
_SEPARA_CAMPO = frozenset(_SEPARADORES)


def _es_campo_completo(linea: str, ini: int, fin: int) -> bool:
    """¿La coincidencia ocupa una celda entera de una fila delimitada?"""
    # Se recortan sólo ESPACIOS: `rstrip()` a secas borraba el tabulador
    # antes de mirarlo, así que la rama del TSV nunca podía ser cierta y
    # un export separado por tabuladores seguía perdiendo sus CLABEs.
    antes = linea[:ini].rstrip(" ")
    despues = linea[fin:].lstrip(" ")
    izq = not antes or antes[-1] in _SEPARA_CAMPO
    der = not despues or despues[0] in _SEPARA_CAMPO
    return izq and der


_COMILLAS = "\"'"
_RELLENO_DE_CELDA = frozenset(" \t" + _COMILLAS)


def _separadores(linea: str, sep: str) -> list[int]:
    """Posiciones de `sep` FUERA de comillas dobles, como las lee un CSV.

    `"Apellido, Nombre",92988084494` son dos campos, no tres: contar la coma
    de adentro descuadraba la fila, y como una fila descuadrada cierra la
    tabla, el resto del padrón salía limpio. Sólo cuentan las comillas
    dobles: el apóstrofo vive dentro de nombres (O'Neil) y no delimita.
    """
    posiciones, dentro = [], False
    for i, c in enumerate(linea):
        if c == '"':
            dentro = not dentro
        elif c == sep and not dentro:
            posiciones.append(i)
    return posiciones


def encabezado_con_contexto(
    linea: str, contexto: re.Pattern[str], patron: re.Pattern[str],
) -> tuple[str, int, frozenset[int]] | None:
    """¿La línea es el encabezado de una tabla delimitada que nombra columnas?

    Devuelve el separador, el número de campos y las columnas cuya celda
    casa el contexto. Un padrón exportado lleva la palabra UNA vez, arriba,
    y las filas debajo no la repiten: sin esto, los detectores que exigen
    contexto en la línea no veían la forma en que de verdad viaja una lista
    de NSS o de SSN.

    Una línea que ya trae un identificador de la forma buscada no es
    encabezado: es una fila con la palabra en ella, y esa ya dispara por sí
    sola. Contarla como encabezado movería la columna a la que se le
    concede el contexto.
    """
    if patron.search(linea):
        return None
    # Orden fijo y empate descartado: `_SEPARA_CAMPO` es un frozenset, cuyo
    # orden cambia con PYTHONHASHSEED, y un `max` sobre él resolvía el
    # empate al azar — el mismo archivo daba código 0 o 1 según la corrida.
    # Con dos separadores igual de frecuentes no se sabe cuál delimita, así
    # que la línea no es encabezado.
    conteos = sorted(((len(_separadores(linea, s)), s) for s in _SEPARADORES),
                     key=lambda par: par[0], reverse=True)
    (n, sep), (n2, _) = conteos[0], conteos[1]
    if not n or n == n2:
        return None
    cortes = [-1] + _separadores(linea, sep) + [len(linea)]
    celdas = [linea[a + 1:b] for a, b in zip(cortes, cortes[1:])]
    columnas = frozenset(i for i, c in enumerate(celdas) if contexto.search(c))
    if not columnas:
        return None
    return sep, len(celdas), columnas


def avanzar_encabezado(
    linea: str, hay_contexto: bool,
    encabezado: tuple[str, int, frozenset[int]] | None,
    contexto: re.Pattern[str], patron: re.Pattern[str],
) -> tuple[tuple[str, int, frozenset[int]] | None, bool, list[int] | None]:
    """El encabezado vigente después de leer `linea`, si `linea` lo es, y
    los cortes de `linea` con el separador del encabezado vigente.

    Los cortes se devuelven para que `en_columna_con_contexto` no los
    recalcule por cada coincidencia: recorrer la fila entera por cada NSS
    hacía cuadrática una fila larga (seis segundos en 48 KB).

    Una fila con el número de campos del encabezado vigente es DATO, aunque
    nombre el contexto en otra celda y traiga vacía la del identificador
    (`Persona Cero,,IMSS` bajo `nombre,nss,institucion`): tomarla por
    encabezado movía la columna y el resto del padrón salía limpio.

    La primera línea con otro número de campos cierra la tabla: el
    encabezado deja de valer. Sin esto, la firma `def alta(nss, folio):`
    quedaba de encabezado hasta el final del archivo y cualquier
    `92988084494, 1` de más abajo heredaba el contexto. Los campos se
    cuentan fuera de comillas dobles (`_separadores`), así que una celda
    `"Apellido, Nombre"` no descuadra la fila ni cierra la tabla.
    """
    if encabezado is not None:
        cortes = _separadores(linea, encabezado[0])
        if len(cortes) + 1 == encabezado[1]:
            return encabezado, False, cortes
        encabezado = None
    if hay_contexto:
        nuevo = encabezado_con_contexto(linea, contexto, patron)
        if nuevo is not None:
            return nuevo, True, None
    return None, False, None


def en_columna_con_contexto(
    linea: str, ini: int, fin: int,
    encabezado: tuple[str, int, frozenset[int]] | None,
    cortes: list[int] | None = None,
) -> bool:
    """¿La coincidencia es la celda COMPLETA de una columna que el encabezado
    nombra, en una fila con el mismo número de campos?

    Las tres condiciones son la defensa contra el ruido que la regla de
    contexto existe para evitar: la columna de al lado (un folio) no hereda
    nada, la prosa que cae debajo del CSV no tiene la forma de la fila, y un
    número pegado a otro texto dentro de la celda no es la celda. Los
    campos y la columna se cuentan fuera de comillas dobles.

    NADA AQUÍ RECORRE LA FILA. `cortes` llega calculado una vez por línea
    (`avanzar_encabezado`), la columna sale por bisección y los bordes de
    la celda se comprueban caminando desde la coincidencia: copiar el
    prefijo o volver a contar separadores por cada coincidencia hacía
    cuadrática una fila con miles de ellas.
    """
    if encabezado is None:
        return False
    sep, campos, columnas = encabezado
    if cortes is None:
        cortes = _separadores(linea, sep)
    if len(cortes) + 1 != campos:
        return False
    columna = bisect_left(cortes, ini)
    if columna not in columnas:
        return False
    celda_ini = cortes[columna - 1] + 1 if columna else 0
    celda_fin = cortes[columna] if columna < len(cortes) else len(linea)
    # Espacio, tabulador y comillas, en cualquier orden y a los dos lados:
    # `Ana, "92988084494"` —espacio tras la coma, valor entrecomillado— es
    # la forma de muchos exportadores, y recortar espacios y LUEGO comillas
    # dejaba el espacio de afuera. No se sale de la celda, así que en un
    # TSV el tabulador que separa nunca cuenta como relleno.
    a = ini
    while a > celda_ini and linea[a - 1] in _RELLENO_DE_CELDA:
        a -= 1
    b = fin
    while b < celda_fin and linea[b] in _RELLENO_DE_CELDA:
        b += 1
    return a == celda_ini and b == celda_fin


def dentro_de_un_numero(linea: str, ini: int, fin: int) -> bool:
    """¿La coincidencia es parte de un literal numérico más largo?

    LA COMA PEGADA NO CUENTA COMO PUNTO DECIMAL. Contarla convertía la coma
    del CSV en prueba de literal numérico, y una fila
    `nombre,edad,<CLABE>,saldo` —el formato en que viaja un padrón— se
    descartaba entera antes de mirar nada más. La tabla de decimales con
    coma europea sigue cubierta por la ventana de abajo, que necesita tres
    coincidencias.

    Y la ventana se cuenta SIN la coincidencia: los separadores internos
    del propio identificador («12.345.678» aporta dos pares) la llevaban al
    umbral por sí solos, así que arreglar los bordes no bastaba.
    """
    izq = linea[max(0, ini - 3):ini]
    der = linea[fin:fin + 4]
    if re.search(r"[\d.][eE][+-]?$|[\d]\.$", izq):
        return True
    if re.match(r"[eE][+-]?\d|\.\d", der):
        return True
    # Si la coincidencia es un CAMPO COMPLETO —delimitada por separadores a
    # los dos lados, o por los bordes de la línea— no vive dentro de ningún
    # número, y la heurística de tabla no aplica. Sin esto, una fila de
    # export bancario («cuenta, monto, comisión, IVA») llegaba a las tres
    # coincidencias de la ventana con sus propios importes y la CLABE
    # VÁLIDA se descartaba antes de validar nada: el formato en que viaja
    # un padrón, otra vez.
    if _es_campo_completo(linea, ini, fin):
        return False
    # Un contexto lleno de comas y puntos entre dígitos es una tabla numérica.
    ventana = linea[max(0, ini - 24):ini] + " " + linea[fin:fin + 24]
    return len(_ES_NUMERO.findall(ventana)) >= 3


_SEPARA_TOKEN = frozenset(" \t'\"<,;|")
# Una «URL» de más de dos mil caracteres pegados no es una URL: es un
# volcado. El tope evita que una línea minificada se recorra entera.
_TOKEN_MAXIMO = 2048


def dentro_de_url(linea: str, ini: int) -> bool:
    """¿La coincidencia vive dentro de una URL?

    Los CDN y las wikis cargan tiras de dígitos que validan por azar: un
    identificador de foto de Instagram pasa el módulo de la CLABE y un
    cache-buster pasa el del CNPJ. Dentro de una URL el hallazgo BAJA A
    AVISO — no se calla, porque una CLABE en la ruta de un API sí puede
    ser una fuga real, y cegarse está prohibido. Pero tampoco grita: en
    datos raspados de internet, un error por cada foto es la clase de
    ruido que desinstala guardianes.

    La coma corta el token igual que el espacio: en `Juan,https://…,<CLABE>`
    la CLABE es una COLUMNA APARTE, no parte de la URL, y sin cortar ahí el
    error se degradaba a aviso y el veredicto salía 0 — justo en datos
    raspados, que es donde ese layout es la norma."""
    # Se camina hacia atrás desde la coincidencia hasta el primer
    # separador, con tope. Las dos versiones anteriores recorrían todo el
    # prefijo de la línea en cada coincidencia —primero copiándolo, luego
    # con siete `rfind` que, al no encontrar su carácter, lo barrían
    # entero—, así que una línea larga con muchos hallazgos seguía
    # costando O(n) por hallazgo. Ahora cuesta lo que mida el token.
    inicio = ini
    tope = max(0, ini - _TOKEN_MAXIMO)
    while inicio > tope and linea[inicio - 1] not in _SEPARA_TOKEN:
        inicio -= 1
    token = linea[inicio:ini]
    return "://" in token or token.startswith("www.")


def limpio(v: str) -> str:
    return SEPARADORES.sub("", v).upper()


def recortar(v: str) -> str:
    """Nunca el valor completo, ni siquiera en el reporte local.

    NUNCA quiere decir nunca: el `if len(v) <= 8` que había aquí devolvía
    íntegras las cédulas uruguayas y los RUT chilenos de ocho dígitos, y
    ese valor viajaba al SARIF —que la pestaña Security muestra a más
    gente que el repositorio— y a la tabla del HTML, cuyo pie jura que
    ningún valor completo aparece. El documento no puede mentir sobre sí
    mismo, y menos re-filtrando el dato que denuncia.
    """
    if len(v) <= 4:
        return "…" * len(v)
    if len(v) <= 8:
        return f"{v[:2]}…{v[-1:]}"
    return f"{v[:4]}…{v[-2:]}"


ARREGLO = (
    "Un identificador oficial señala a una persona o entidad por sí solo. "
    "Quítalo del archivo y usa una referencia interna. Si el dato es "
    "necesario, guárdalo en la base con control de acceso, no en el "
    "repositorio."
)


def hallazgo(archivo, linea, detector, valor, por_que, severidad="error"):
    return Hallazgo(archivo=archivo, linea=linea, detector=detector,
                    que=recortar(valor), por_que=por_que,
                    como_arreglar=ARREGLO, severidad=severidad)


def buscador(
    patron: re.Pattern[str],
    validar,
    detector: str,
    por_que: str,
    exentos: set[str] = frozenset(),
    contexto: re.Pattern[str] | None = None,
    exige_refuerzo: bool = False,
    exige_contexto: bool = False,
):
    """Arma un buscador de línea con la política de refuerzo.

    `exige_refuerzo` marca los identificadores de un solo dígito verificador:
    además de validar, la coincidencia tiene que traer separadores o venir
    acompañada de una palabra que la nombre.

    `exige_contexto` es el escalón de arriba, para identificadores SIN dígito
    verificador (el SSN estadounidense): la validación estructural sola deja
    pasar demasiado, así que la palabra que lo nombre es obligatoria — el
    formato no basta, porque tres-dos-cuatro con guiones también es un
    número de parte o un folio.

    El contexto también lo pone el ENCABEZADO de una tabla delimitada, pero
    sólo para la celda completa de la columna que nombra: ver
    `en_columna_con_contexto`.
    """
    def buscar(texto: str, archivo: str) -> Iterator[Hallazgo]:
        encabezado, cortes = None, None
        for i, linea in enumerate(texto.splitlines(), 1):
            hay_contexto = bool(contexto.search(linea)) if contexto else False
            if contexto is not None:
                encabezado, es_encabezado, cortes = avanzar_encabezado(
                    linea, hay_contexto, encabezado, contexto, patron)
                if es_encabezado:
                    continue
            for m in patron.finditer(linea):
                bruto = m.group(0)
                v = limpio(bruto)
                if v in exentos or not validar(v):
                    continue
                if dentro_de_un_numero(linea, m.start(), m.end()):
                    continue
                con_contexto = hay_contexto or en_columna_con_contexto(
                    linea, m.start(), m.end(), encabezado, cortes)
                if exige_contexto and not con_contexto:
                    continue
                if exige_refuerzo:
                    # Un punto decimal no cuenta como formato de identificador:
                    # sólo guiones, espacios o barras.
                    con_formato = bool(re.search(r"[-\s/]", bruto.strip()))
                    if not (con_formato or con_contexto):
                        continue
                sev = "aviso" if dentro_de_url(linea, m.start()) else "error"
                yield hallazgo(archivo, i, detector, v, por_que, severidad=sev)
    return buscar


def bases_de_relleno(largo: int) -> list[str]:
    """Los dígitos REPETIDOS de un largo dado: «000…», «111…», «999…».

    Es lo que escribe quien arma un fixture, una migración o una plantilla
    para dejar el campo vacío, y con un dígito verificador de módulo 10 u 11
    una fracción de ellos VALIDA — así que dispara como si fuera una
    persona. Cada país filtra esta lista con su propio validador: se
    generan, no se copian, para que no envejezcan si cambia el algoritmo.

    Sólo los repetidos, a propósito. La primera versión incluía también el
    ascendente («12345678») y el descendente, y eso exentaba de más: un NIT
    colombiano de cédula antigua y un CIF español legítimos usan justo esos
    cuerpos —los rompió en las propias pruebas del proyecto— y un
    identificador secuencial REAL existe. Un relleno repetido no: nadie
    tiene un documento de ocho dígitos iguales. Los secuenciales famosos
    que sí están reservados por una autoridad van en la lista de publicados
    de su país, uno por uno y con su fuente.
    """
    return [str(d) * largo for d in range(10)]
