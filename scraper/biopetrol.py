#!/usr/bin/env python3
"""
Adaptador de la red BIOPETROL para el Monitor de Saldos de Combustible.

Fuente: la "Guia Biopetrol", https://app9.biocloud.info/saldos/main/home
La portada enlaza una pagina por producto (.../main/donde/<codigo>) y cada pagina
trae una tarjeta por estacion con stock:
  - nombre y geo                         -> data-nombre="BEREA" data-coord="lat,lng"
  - numero de la estacion                -> class="modal fade modal315"
  - "Volumen disponible"                 -> "221 Lts." / "21,403 Lts."
  - "El volumen alcanza aprox. para"     -> "6 vehiculos"
  - "Un vehiculo en cola avanza cada"    -> "2 minutos aprox."
  - direccion                            -> div .px-1.col-12
La fecha ("Ultima medicion YYYY-MM-DD HH:MM") es GLOBAL de la pagina, no por estacion.

Cambios de la fuente (cada uno dejo el monitor sin Biopetrol hasta que se corrigio):
  2026-06-20  dejo el servidor de Amazon (var_dump de PHP) y paso a app9.biocloud.info.
  2026-09-14  cambio los codigos (134 -> G, 132 -> D) al sumar dos productos importados,
              "Gasolina Ultra Clean" (GU) y "Diesel Ultra" (DI), que este monitor no
              recoge. Los codigos viejos responden 200 con la pagina VACIA: por eso el
              codigo se lee de la portada, por su rotulo, y una pagina sin fecha de
              medicion es un error y no "cero estaciones".

Devuelve records con el MISMO esquema que el adaptador Genex; deja en MEDICION la fecha de
cada pagina leida y en FALLAS los productos que no se pudieron leer. Solo libreria estandar.
"""

import html as H
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request

BASE = "https://app9.biocloud.info/saldos/main/"
BIO_PRODUCTOS = {"134": "GASOLINA ESPECIAL", "132": "DIESEL"}
# producto interno -> (rotulo en la portada, codigo si la portada no lo lista)
ROTULO = {"134": ("gasolina", "G"), "132": ("diesel", "D")}
CARGA_DEFAULT = 40.0  # L/veh de respaldo si la pagina no permite derivarla
FALLAS = {}           # producto -> motivo por el que no se pudo leer, en la ultima llamada a scrape()
MEDICION = {}         # producto -> fecha de la pagina leida, en la ultima llamada a scrape()

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(HERE, "biopetrol_stations.json")

_MEDICION = re.compile(r"ltima medici.n\s*([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{1,2}):([0-9]{2})")
_ENLACE = re.compile(r'(?s)href="[^"]*/donde/([A-Za-z0-9]+)"[^>]*>(.*?)</a>')


def fetch(ruta, retries=3, timeout=45, backoff=3):
    """Descarga una pagina con reintentos+backoff (la fuente puede dar timeouts/5xx
    transitorios; un solo intento hace parpadear todo el monitor)."""
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(
                BASE + ruta, headers={"User-Agent": "Mozilla/5.0 (combustibles-monitor)"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries - 1:
                time.sleep(backoff * (i + 1))
    raise last


def _texto(s):
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _llano(s):
    return "".join(c for c in unicodedata.normalize("NFD", _texto(s).lower())
                   if unicodedata.category(c) != "Mn")


def _int(raw):
    """'21,403 Lts.' -> 21403 ; '6 vehiculos' -> 6 ; None si no hay digitos."""
    digits = re.sub(r"[^\d]", "", raw or "")
    return int(digits) if digits else None


def codigos():
    """Codigo de cada producto segun la portada, por su rotulo exacto ("Gasolina" no es
    "Gasolina Ultra Clean"). La portada solo lista los que tienen existencia: si falta
    alguno, o no responde, se usa el ultimo codigo conocido."""
    vistos = {}
    try:
        vistos = {_llano(t): c for c, t in _ENLACE.findall(fetch("home"))}
    except Exception as e:  # noqa: BLE001
        print(f"ADVERTENCIA biopetrol: la portada no responde ({e}); "
              f"se usan los codigos conocidos.", file=sys.stderr)
    return {pid: vistos.get(rot, cod) for pid, (rot, cod) in ROTULO.items()}


def _val_after(card, etiqueta):
    """Devuelve el texto del primer div .text-right que sigue a la etiqueta dada."""
    m = re.search(re.escape(etiqueta) + r".*?text-right[^>]*>([^<]+)</div>", card, re.S)
    return _texto(m.group(1)) if m else None


def _geo(card):
    m = re.search(r'data-coord="\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)', card)
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def parse(html, pid, registry):
    """Trocea el HTML en tarjetas por estacion. Devuelve (fecha de la pagina, records crudos)."""
    mm = _MEDICION.search(html)
    if not mm:
        raise ValueError("la pagina no trae fecha de medicion (cambio el codigo o el formato?)")
    fecha = f"{mm.group(1)} {int(mm.group(2)):02d}:{mm.group(3)}:00"

    out = []
    for card in re.split(r"(?=<div[^>]*\bsucursal-card\b)", html)[1:]:
        nombre = _texto(re.search(r'data-nombre="([^"]*)"', card).group(1))
        saldo = _int(_val_after(card, "Volumen disponible"))
        if saldo is None:
            raise ValueError(f"la tarjeta de {nombre} no trae volumen (cambio el formato?)")
        veh = _int(_val_after(card, "alcanza aprox"))
        m_dir = re.search(r'class="px-1 col-12">([^<]+)</div>', card)
        m_un = re.search(r"\bmodal fade modal(\d+)", card)
        lat, lng = _geo(card)

        reg = registry.get(nombre)
        if reg is None:
            # Estacion nueva: entra con el numero que trae la pagina, que es el mismo del registro.
            if not m_un:
                print(f"::warning::BIOPETROL: estacion nueva '{nombre}' sin numero; agregarla a "
                      f"biopetrol_stations.json", flush=True)
                continue
            print(f"::warning::BIOPETROL: estacion nueva '{nombre}' (un={m_un.group(1)}); "
                  f"agregarla a biopetrol_stations.json con su ciudad", flush=True)
            reg = {"un": int(m_un.group(1))}
        if lat is None:
            lat, lng = reg.get("lat"), reg.get("lng")

        carga = round(saldo / veh, 1) if veh else CARGA_DEFAULT
        out.append({
            "un": reg["un"], "producto_id": int(pid),
            "producto": BIO_PRODUCTOS[pid], "marca": "biopetrol",
            "nombre": nombre, "direccion": _texto(m_dir.group(1)) if m_dir else "",
            "ciudad": reg.get("ciudad") or "Santa Cruz",
            "lat": lat, "lng": lng, "fecha": fecha,
            "saldo": saldo, "mangueras": None, "carga_promedio": carga,
            "vehiculos": veh if veh is not None else round(saldo / carga, 1),
            "tiempo_carga": _int(_val_after(card, "avanza cada")),
            "cola": None, "cola_nivel": None,
            "disp": 1 if saldo > 0 else 0,
        })
    return fecha, out


def registro():
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def scrape():
    """Devuelve la lista de records (1 por estacion x producto) de BIOPETROL."""
    FALLAS.clear()
    MEDICION.clear()
    registry, records = registro(), []
    for pid, cod in codigos().items():
        nombre = BIO_PRODUCTOS[pid]
        try:
            fecha, recs = parse(fetch("donde/" + cod), pid, registry)
        except Exception as e:  # noqa: BLE001
            FALLAS[pid] = f"{nombre} ({cod}): {e}"
            print(f"ERROR biopetrol {FALLAS[pid]}", file=sys.stderr)
            continue
        # Guard centinela: cuando la fuente falla suele publicar un saldo identico
        # para todas las estaciones (visto: '1 Lts.' en todas). Un inventario real
        # nunca es identico en varias estaciones -> se descarta el lote.
        if len(recs) > 1 and len({r["saldo"] for r in recs}) == 1:
            FALLAS[pid] = f"{nombre} ({cod}): {len(recs)} estaciones con el mismo saldo ({recs[0]['saldo']})"
            print(f"ADVERTENCIA: biopetrol {FALLAS[pid]}; se descarta.", file=sys.stderr)
            continue
        MEDICION[pid] = fecha
        print(f"biopetrol {nombre} ({cod}): {len(recs)} estaciones con stock")
        records.extend(recs)
    return records


if __name__ == "__main__":
    recs = scrape()
    print(f"BIOPETROL: {len(recs)} records de {len(set(r['un'] for r in recs))} estaciones")
    for r in recs:
        print(f'  {r["un"]:4} {r["nombre"]:14} {r["producto"]:18} {r["saldo"]:>8} L  '
              f'{r["vehiculos"]} veh  geo={r["lat"] is not None}  {r["ciudad"]}')
