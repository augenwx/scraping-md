"""
extractor.py — Extracción inteligente de datos desde HTML arbitrario.

Detecta y extrae automáticamente:
  - Tablas HTML (<table>)
  - JSON embebido en <script>
  - Listas estructuradas (<ul>/<ol>)
  - Pares clave:valor (<dl>)
  - Metadatos (Open Graph, Twitter Cards, meta tags)
  - Texto de artículo legible (headings + párrafos)
  - Imágenes con URL absoluta y alt text

Uso:
    from extractor import extraer_datos, extraer_metadata, extraer_texto, extraer_imagenes
"""

import json
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup


# ══════════════════════════════════════════════════════════════════
#  Función principal
# ══════════════════════════════════════════════════════════════════

def extraer_datos(html: str, url: str = "") -> list:
    """
    Analiza el HTML y retorna una lista de bloques de datos encontrados.

    Cada bloque es un dict:
        {
          "tipo"    : "tabla" | "json" | "lista" | "kv",
          "titulo"  : str,
          "headers" : list[str],
          "filas"   : list[list[str]],
          "n_filas" : int,
          "fuente"  : str   # xpath / descripción de dónde se extrajo
        }

    Los resultados se ordenan por relevancia (tablas primero, más filas = más arriba).
    """
    if not html or not html.strip():
        return []

    soup = BeautifulSoup(html, "html.parser")
    resultados = []

    # Orden de extracción por prioridad
    resultados += _extraer_tablas(soup)
    resultados += _extraer_resenas(soup)
    resultados += _extraer_json_embebido(soup)
    resultados += _extraer_listas(soup)
    resultados += _extraer_kv(soup)

    # Quitar bloques vacíos o triviales
    resultados = [r for r in resultados if r["n_filas"] > 0]

    # Ordenar: tablas primero, luego por nro de filas descendente
    prioridad = {"tabla": 0, "lista": 1, "json": 2, "kv": 3}
    resultados.sort(key=lambda r: (prioridad.get(r["tipo"], 9), -r["n_filas"]))

    return resultados


# ══════════════════════════════════════════════════════════════════
#  Extractor de tablas HTML
# ══════════════════════════════════════════════════════════════════

def _extraer_tablas(soup: BeautifulSoup) -> list:
    out = []
    for i, tabla in enumerate(soup.find_all("table"), 1):
        headers, filas = _parsear_tabla(tabla)
        if not filas:
            continue
        titulo = _titulo_de_elemento(tabla, soup, f"Tabla {i}")
        out.append({
            "tipo": "tabla",
            "titulo": titulo,
            "headers": headers,
            "filas": filas,
            "n_filas": len(filas),
            "fuente": f"<table> #{i}",
        })
    return out


def _parsear_tabla(tabla) -> tuple:
    """Extrae headers y filas de un elemento <table>."""
    headers = []
    filas = []

    # Buscar headers en <thead> o primera fila con <th>
    thead = tabla.find("thead")
    if thead:
        ths = thead.find_all(["th", "td"])
        headers = [_texto(th) for th in ths if _texto(th)]

    if not headers:
        primera = tabla.find("tr")
        if primera:
            ths = primera.find_all("th")
            if ths:
                headers = [_texto(th) for th in ths]

    # Extraer filas del <tbody> o todas las <tr>
    tbody = tabla.find("tbody")
    rows_container = tbody if tbody else tabla
    for tr in rows_container.find_all("tr"):
        # Saltar filas de encabezado que ya procesamos
        if tr.find("th") and not tbody:
            continue
        celdas = tr.find_all(["td", "th"])
        fila = [_texto(c) for c in celdas]
        if any(f for f in fila):  # al menos una celda con contenido
            filas.append(fila)

    # Normalizar longitud de filas
    if headers and filas:
        n = len(headers)
        filas = [(f + [""] * n)[:n] for f in filas]

    return headers, filas


# ══════════════════════════════════════════════════════════════════
#  Extractor de Reseñas / Comentarios
# ══════════════════════════════════════════════════════════════════

def _extraer_resenas(soup: BeautifulSoup) -> list:
    out = []
    
    # 1. Buscar en JSON-LD (schema.org/Review)
    resenas_json = []
    for script in soup.find_all("script", type=["application/ld+json", "application/json"]):
        src = script.string or ""
        if not src.strip(): continue
        try:
            data = json.loads(src)
            bloques = data if isinstance(data, list) else [data]
            for block in bloques:
                items = block.get("@graph", [block])
                for m in items:
                    res = m.get("review")
                    if not res and m.get("@type") == "Review":
                        res = [m]
                    if isinstance(res, dict): res = [res]
                    if isinstance(res, list):
                        for r in res:
                            if isinstance(r, dict) and r.get("@type") in ("Review", "UserComments"):
                                author = r.get("author", {})
                                if isinstance(author, dict): author = author.get("name", "Anónimo")
                                elif not isinstance(author, str): author = "Anónimo"
                                
                                rating = r.get("reviewRating", {})
                                val = ""
                                if isinstance(rating, dict): val = f"{rating.get('ratingValue', '')}/{rating.get('bestRating', '5')}"
                                elif isinstance(rating, str): val = str(rating)
                                
                                body = r.get("reviewBody", "") or r.get("description", "")
                                if author or body:
                                    resenas_json.append([str(author), str(val), str(body)])
        except:
            pass
            
    if resenas_json:
        out.append({
            "tipo": "lista",
            "titulo": f"⭐ Reseñas de Usuarios (Schema)",
            "headers": ["Usuario", "Calificación", "Comentario"],
            "filas": resenas_json,
            "n_filas": len(resenas_json),
            "fuente": "JSON-LD schema.org/Review",
        })
        
    # 2. Buscar en HTML por clases comunes
    resenas_html = []
    cajas = soup.find_all(class_=re.compile(r"review|comment|cr-review", re.I))
    vistos = set()
    for caja in cajas:
        # No procesar la hoja entera si el body tiene la clase review
        if caja.name in ("body", "html"): continue
        
        autor_tag = caja.find(class_=re.compile(r"author|user|name|profile", re.I))
        autor = _texto(autor_tag) if autor_tag else ""
        
        rating_tag = caja.find(class_=re.compile(r"rating|stars|score", re.I))
        rating = _texto(rating_tag) if rating_tag else ""
        
        body_tag = caja.find(class_=re.compile(r"text|body|content", re.I))
        if not body_tag: body_tag = caja.find("p")
        cuerpo = _texto(body_tag) if body_tag else ""
        
        if not cuerpo and not autor: continue
        
        hash_str = f"{autor}-{cuerpo}"
        if hash_str not in vistos and len(cuerpo) > 10:
            vistos.add(hash_str)
            resenas_html.append([autor[:50] or "Anónimo", rating[:20], cuerpo[:1000]])
            
    if resenas_html and len(resenas_html) > 1:
        out.append({
            "tipo": "lista",
            "titulo": f"📝 Comentarios detectados",
            "headers": ["Usuario", "Calificación", "Comentario"],
            "filas": resenas_html,
            "n_filas": len(resenas_html),
            "fuente": "HTML classes",
        })
        
    return out


# ══════════════════════════════════════════════════════════════════
#  Extractor de JSON embebido
# ══════════════════════════════════════════════════════════════════

def _extraer_json_embebido(soup: BeautifulSoup) -> list:
    out = []
    idx = 0

    for script in soup.find_all("script"):
        src = script.string or ""
        if not src.strip():
            continue

        # Buscar arrays de objetos JSON en el script
        matches = re.findall(r'\[(\{[^[\]]{50,}\}(?:\s*,\s*\{[^[\]]+\})*)\]', src)
        for m in matches:
            try:
                data = json.loads(f"[{m}]")
                if not isinstance(data, list) or not data:
                    continue
                if not isinstance(data[0], dict):
                    continue

                headers = list(data[0].keys())
                filas = [[str(row.get(h, "")) for h in headers] for row in data]
                idx += 1
                out.append({
                    "tipo": "json",
                    "titulo": f"Datos JSON #{idx}",
                    "headers": headers,
                    "filas": filas,
                    "n_filas": len(filas),
                    "fuente": f"<script> JSON array #{idx}",
                })
            except Exception:
                continue

        # También buscar application/json scripts
        if script.get("type") in ("application/json", "application/ld+json"):
            try:
                data = json.loads(src)
                rows, hdrs = _json_a_tabla(data)
                if rows:
                    idx += 1
                    out.append({
                        "tipo": "json",
                        "titulo": f"JSON embebido #{idx}",
                        "headers": hdrs,
                        "filas": rows,
                        "n_filas": len(rows),
                        "fuente": f"<script type=json> #{idx}",
                    })
            except Exception:
                continue

    return out


def _json_a_tabla(data) -> tuple:
    """Convierte JSON arbitrario a headers + filas."""
    if isinstance(data, list) and data and isinstance(data[0], dict):
        hdrs = list(data[0].keys())
        filas = [[str(row.get(h, "")) for h in hdrs] for row in data]
        return filas, hdrs
    if isinstance(data, dict):
        # Intentar encontrar una lista dentro del dict
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                hdrs = list(v[0].keys())
                filas = [[str(row.get(h, "")) for h in hdrs] for row in v]
                return filas, hdrs
    return [], []


# ══════════════════════════════════════════════════════════════════
#  Extractor de listas estructuradas
# ══════════════════════════════════════════════════════════════════

def _extraer_listas(soup: BeautifulSoup) -> list:
    out = []
    for i, lista in enumerate(soup.find_all(["ul", "ol"]), 1):
        items = [_texto(li) for li in lista.find_all("li", recursive=False)]
        items = [it for it in items if it]
        if len(items) < 4:
            continue

        # Solo listas que parecen datos estructurados (patrón clave: valor)
        kv_count = sum(1 for it in items if ":" in it)
        if kv_count >= len(items) * 0.5:
            # Lista de pares clave: valor
            filas = []
            for it in items:
                partes = it.split(":", 1)
                filas.append([partes[0].strip(), partes[1].strip() if len(partes) > 1 else ""])
            titulo = _titulo_de_elemento(lista, soup, f"Lista {i}")
            out.append({
                "tipo": "lista",
                "titulo": titulo,
                "headers": ["Campo", "Valor"],
                "filas": filas,
                "n_filas": len(filas),
                "fuente": f"<{lista.name}> #{i}",
            })
        elif len(items) >= 5:
            # Lista simple, una columna
            titulo = _titulo_de_elemento(lista, soup, f"Lista {i}")
            out.append({
                "tipo": "lista",
                "titulo": titulo,
                "headers": ["Item"],
                "filas": [[it] for it in items],
                "n_filas": len(items),
                "fuente": f"<{lista.name}> #{i}",
            })
    return out


# ══════════════════════════════════════════════════════════════════
#  Extractor de pares clave-valor (<dl>, secciones de "info")
# ══════════════════════════════════════════════════════════════════

def _extraer_kv(soup: BeautifulSoup) -> list:
    out = []

    # <dl> definition lists
    for i, dl in enumerate(soup.find_all("dl"), 1):
        filas = []
        for dt, dd in zip(dl.find_all("dt"), dl.find_all("dd")):
            k, v = _texto(dt), _texto(dd)
            if k:
                filas.append([k, v])
        if len(filas) >= 2:
            titulo = _titulo_de_elemento(dl, soup, f"Información {i}")
            out.append({
                "tipo": "kv",
                "titulo": titulo,
                "headers": ["Campo", "Valor"],
                "filas": filas,
                "n_filas": len(filas),
                "fuente": f"<dl> #{i}",
            })

    return out


# ══════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════

def _texto(tag) -> str:
    """Extrae texto limpio de un tag BeautifulSoup."""
    if tag is None:
        return ""
    t = tag.get_text(separator=" ", strip=True)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _titulo_de_elemento(elem, soup: BeautifulSoup, fallback: str) -> str:
    """
    Intenta encontrar un título para el elemento buscando:
    1. Atributo id o aria-label en el propio elemento
    2. El heading (h1-h6) más cercano antes del elemento
    3. El caption de la tabla (solo para <table>)
    4. Fallback
    """
    # caption dentro de tabla
    if elem.name == "table":
        cap = elem.find("caption")
        if cap and _texto(cap):
            return _texto(cap)

    # aria-label o id del elemento
    if elem.get("aria-label"):
        return elem["aria-label"]
    if elem.get("id"):
        return elem["id"].replace("-", " ").replace("_", " ").title()

    # Heading previo más cercano
    for prev in elem.find_all_previous(["h1", "h2", "h3", "h4", "h5", "h6"]):
        t = _texto(prev)
        if t:
            return t[:80]
        break

    return fallback


# ══════════════════════════════════════════════════════════════════
#  Extracción de Metadatos (Open Graph, Twitter Card, meta tags)
# ══════════════════════════════════════════════════════════════════

def extraer_metadata(html: str, url: str = "") -> dict:
    """
    Extrae metadatos de cualquier página web.

    Prioridad: Open Graph → Twitter Card → meta estándar → inferido del DOM.

    Returns dict con:
        titulo, descripcion, imagen, autor, sitio, tipo,
        url_canonica, fecha, palabras_clave, todos_los_meta
    """
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")

    def og(prop):
        t = soup.find("meta", property=f"og:{prop}") or \
            soup.find("meta", attrs={"name": f"og:{prop}"})
        return (t.get("content") or "").strip() if t else ""

    def tw(name):
        t = soup.find("meta", attrs={"name": f"twitter:{name}"})
        return (t.get("content") or "").strip() if t else ""

    def meta(name):
        t = soup.find("meta", attrs={"name": name})
        return (t.get("content") or "").strip() if t else ""

    # Título
    titulo = (og("title") or tw("title") or
              (soup.title.get_text(strip=True) if soup.title else "") or
              _texto(soup.find("h1")))

    # Descripción
    descripcion = (og("description") or tw("description") or
                   meta("description") or meta("Description"))

    # Imagen
    imagen = og("image") or tw("image")
    if imagen and not imagen.startswith("http"):
        imagen = urljoin(url, imagen)

    # Autor
    autor = (og("article:author") or meta("author") or
             meta("Author") or meta("dc.creator") or "")

    # Sitio
    sitio = og("site_name") or urlparse(url).netloc if url else ""

    # URL canónica
    canon = soup.find("link", rel="canonical")
    url_canon = (canon.get("href") or "").strip() if canon else og("url") or url

    # Fecha
    fecha = (meta("article:published_time") or og("article:published_time") or
             meta("date") or meta("Date") or meta("dc.date") or "")

    # Palabras clave
    keywords = meta("keywords") or meta("Keywords") or ""

    # Tipo de contenido
    tipo = og("type") or "website"

    # Todos los metas como dict
    todos = {}
    for m in soup.find_all("meta"):
        k = m.get("name") or m.get("property") or m.get("http-equiv") or ""
        v = m.get("content") or ""
        if k and v:
            todos[k] = v

    return {
        "titulo": titulo,
        "descripcion": descripcion,
        "imagen": imagen,
        "autor": autor,
        "sitio": sitio,
        "url_canonica": url_canon,
        "fecha": fecha,
        "palabras_clave": keywords,
        "tipo": tipo,
        "todos_los_meta": todos,
    }


# ══════════════════════════════════════════════════════════════════
#  Extracción de Texto de Artículo (modo legible)
# ══════════════════════════════════════════════════════════════════

def extraer_texto(html: str) -> list:
    """
    Extrae el contenido textual principal de una página.

    Usa heurística de legibilidad: detecta el bloque con mayor densidad
    de texto y lo retorna como lista de bloques {tipo, texto}.

    Returns:
        Lista de dicts:
            {"tipo": "h1"|"h2"|"h3"|"p"|"li", "texto": str}
    """
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")

    # Quitar ruido: nav, footer, aside, scripts, anuncios
    for tag in soup(["script", "style", "nav", "footer", "aside",
                     "header", "form", "button", "noscript",
                     "[class*='ad']", "[id*='comment']"]):
        try:
            tag.decompose()
        except Exception:
            pass

    # Encontrar el bloque de contenido principal
    candidatos = []
    for tag in soup.find_all(["article", "main", "div", "section"]):
        texto = tag.get_text(separator=" ", strip=True)
        n_words = len(texto.split())
        n_p = len(tag.find_all("p"))
        score = n_words + n_p * 20
        candidatos.append((score, tag))

    candidatos.sort(key=lambda x: -x[0])
    contenedor = candidatos[0][1] if candidatos else soup.body or soup

    # Extraer bloques en orden
    bloques = []
    seen = set()
    for elem in contenedor.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote"],
                                     recursive=True):
        txt = _texto(elem)
        if not txt or txt in seen or len(txt) < 20:
            continue
        seen.add(txt)
        tipo_map = {"h1": "h1", "h2": "h2", "h3": "h3", "h4": "h3",
                    "p": "p", "li": "li", "blockquote": "p"}
        bloques.append({"tipo": tipo_map.get(elem.name, "p"), "texto": txt})

    return bloques


# ══════════════════════════════════════════════════════════════════
#  Extracción de Imágenes
# ══════════════════════════════════════════════════════════════════

def extraer_imagenes(html: str, base_url: str = "") -> list:
    """
    Extrae todas las imágenes relevantes de la página.

    Filtra: píxeles de rastreo (<10px), data URIs largas, duplicadas.

    Returns:
        Lista de dicts: {"url", "alt", "titulo", "ancho", "alto"}
    """
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    imagenes = []
    vistas = set()

    for img in soup.find_all("img"):
        src = (img.get("src") or img.get("data-src") or
               img.get("data-lazy-src") or "").strip()
        if not src or src.startswith("data:"):
            continue

        # Resolver URL relativa
        if base_url and not src.startswith("http"):
            src = urljoin(base_url, src)

        if src in vistas:
            continue
        vistas.add(src)

        # Filtrar imágenes muy pequeñas (píxeles de rastreo)
        try:
            w = int(img.get("width") or 0)
            h = int(img.get("height") or 0)
            if (w > 0 and w < 10) or (h > 0 and h < 10):
                continue
        except (ValueError, TypeError):
            w, h = 0, 0

        alt = (img.get("alt") or "").strip()
        titulo = (img.get("title") or "").strip()

        imagenes.append({
            "url": src,
            "alt": alt or titulo or "(sin descripción)",
            "titulo": titulo,
            "ancho": str(w) if w else "?",
            "alto": str(h) if h else "?",
        })

    return imagenes


# ══════════════════════════════════════════════════════════════════
#  CLI de prueba rápida
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        url = sys.argv[1]
        try:
            from curl_cffi import requests as cr
            r = cr.get(url, impersonate="chrome", timeout=15)
            html_test = r.text
        except Exception:
            import requests
            html_test = requests.get(url, timeout=15).text
    else:
        # HTML de prueba simple
        html_test = """
        <html><body>
        <h2>Precios</h2>
        <table>
          <thead><tr><th>Producto</th><th>Precio</th><th>Stock</th></tr></thead>
          <tbody>
            <tr><td>Manzana</td><td>S/ 2.50</td><td>100</td></tr>
            <tr><td>Naranja</td><td>S/ 1.80</td><td>250</td></tr>
            <tr><td>Plátano</td><td>S/ 0.90</td><td>500</td></tr>
          </tbody>
        </table>
        </body></html>
        """
        url = "(prueba local)"

    print(f"URL: {url}")
    resultados = extraer_datos(html_test, url)
    print(f"Se encontraron {len(resultados)} bloque(s) de datos:\n")
    for r in resultados:
        print(f"  [{r['tipo'].upper()}] {r['titulo']}  —  {r['n_filas']} filas")
        if r["headers"]:
            print(f"    Columnas: {r['headers']}")
        if r["filas"]:
            print(f"    Primera fila: {r['filas'][0]}")
        print()
