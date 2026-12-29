#!/usr/bin/env python3
"""
Baja los dos estilos del mapa base (claro y oscuro) y los guarda en docs/mapa_base.json.
Uso puntual, no corre en el Action:  python scraper/bajar_mapa_base.py

Son de OpenFreeMap (https://openfreemap.org): teselas vectoriales de OpenStreetMap, sin
clave ni cuota. Antes se usaba CARTO, que desde agosto de 2026 exige una clave y, sin
ella, responde 200 con «API KEY REQUIRED» estampado sobre el mapa.

Ajustes sobre los estilos originales: nombres en castellano, sin escudos de carreteras ni
flechas de sentido único, sin rellenos que piden un icono que el estilo no trae y, en el
oscuro, rótulos claros (venían gris sobre gris).
"""
import json
import os
import urllib.request

SALIDA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "mapa_base.json")
ESTILOS = {"light": "https://tiles.openfreemap.org/styles/positron",
           "dark": "https://tiles.openfreemap.org/styles/dark"}
CREDITO = ('<a href="https://openfreemap.org">OpenFreeMap</a> © '
           '<a href="https://www.openmaptiles.org/">OpenMapTiles</a> · datos © '
           '<a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>')
NOMBRE = ["coalesce", ["get", "name:es"], ["get", "name:latin"], ["get", "name"]]

out = {}
for tema, url in ESTILOS.items():
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (mapa base)"})
    with urllib.request.urlopen(req, timeout=45) as r:
        st = json.load(r)
    for i, s in enumerate(st["sources"].values()):
        s["attribution"] = CREDITO if i == 0 else ""      # una sola vez: el mapa suma el de cada fuente
    capas = []
    for c in st["layers"]:
        if any(x in c["id"] for x in ("shield", "oneway")) or "fill-pattern" in json.dumps(c.get("paint", {})):
            continue
        c.pop("metadata", None)
        lay = c.get("layout", {})
        if "name" in json.dumps(lay.get("text-field", "")):
            lay["text-field"] = NOMBRE
            if tema == "dark":
                c["paint"] = {**c.get("paint", {}), "text-color": "#c3ccd4",
                              "text-halo-color": "#11161c", "text-halo-width": 1.2}
        capas.append(c)
    out[tema] = {k: st[k] for k in ("version", "sources", "sprite", "glyphs") if k in st} | {"layers": capas}
    print(f"{tema}: {len(capas)} capas de {len(st['layers'])}")
with open(SALIDA, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
print(os.path.getsize(SALIDA) // 1024, "KB")
