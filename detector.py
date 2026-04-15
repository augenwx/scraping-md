"""
detector.py — Detección automática de protecciones web.

Uso:
    from detector import detectar_proteccion

    result = detectar_proteccion("https://ejemplo.com/datos")
    # result["tipo"] => "none" | "cloudflare" | "captcha"
    # result["html"] => HTML obtenido (si tipo == "none")
    # result["mensaje"] => descripción de lo encontrado
"""

import re

# ══════════════════════════════════════════════════════════════════
#  Firmas de detección
# ══════════════════════════════════════════════════════════════════

# Patrones Cloudflare en body HTML
_CF_BODY_PATTERNS = [
    "cf-browser-verification",
    "cf_chl_prog",
    "__cf_bm",
    "jschl_vc",
    "jschl-answer",
    "cf-please-wait",
    "cf-spinner",
    "cloudflare ray id",
    "checking your browser",
    "ddos protection by cloudflare",
    "attention required! | cloudflare",
    "enable cookies",                    # página de challenge CF sin JS
    "cf-challenge",
]

# Patrones CAPTCHA en body HTML — deben ser URLs/atributos, no texto libre
_CAPTCHA_BODY_PATTERNS = [
    "hcaptcha.com/1/api.js",
    "h-captcha",
    "data-sitekey",
    "g-recaptcha",
    "www.google.com/recaptcha",
    "turnstile.cloudflare.com",
    "cf-turnstile",
    "recaptcha/api.js",
    "challenges.cloudflare.com",
]

# Headers que indican Cloudflare
_CF_HEADERS = {"cf-ray", "cf-cache-status", "cf-request-id"}


# ══════════════════════════════════════════════════════════════════
#  Función principal
# ══════════════════════════════════════════════════════════════════

def detectar_proteccion(url: str, timeout: int = 15) -> dict:
    """
    Realiza un GET a la URL e identifica qué protección tiene.

    Returns:
        dict con claves:
            "tipo"        : "none" | "cloudflare" | "captcha"
            "status_code" : int
            "html"        : str  (HTML obtenido; vacío si bloqueado)
            "headers"     : dict (headers de respuesta)
            "mensaje"     : str  (descripción legible del resultado)
            "needs_js"    : bool (True si el DOM parece vacío / requiere JS)
    """
    html = ""
    status = 0
    resp_headers = {}

    # ── Intento de GET con curl_cffi (imita Chrome real) ────────────────
    try:
        from curl_cffi import requests as cr
        from config import HEADERS
        r = cr.get(url, headers=HEADERS, impersonate="chrome", timeout=timeout)
        html = r.text or ""
        status = r.status_code
        resp_headers = dict(r.headers)
    except ImportError:
        # Fallback a requests estándar
        try:
            import requests
            from config import HEADERS
            # verify=False para entornos con SSL corporativo
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            r = requests.get(url, headers=HEADERS, timeout=timeout, verify=False)
            html = r.text or ""
            status = r.status_code
            resp_headers = dict(r.headers)
        except Exception as e:
            return _resultado("none", 0, "", {}, f"Error de conexión: {e}", False)
    except Exception as e:
        # Si el request falló completamente (timeout, SSL, etc.) — intentar fallback
        try:
            import requests, urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            from config import HEADERS
            r = requests.get(url, headers=HEADERS, timeout=timeout, verify=False)
            html = r.text or ""
            status = r.status_code
            resp_headers = dict(r.headers)
        except Exception as e2:
            return _resultado("none", 0, "", {}, f"Error de conexión: {e2}", False)

    html_lower = html.lower()

    # ── 1. Detectar Cloudflare por headers ────────────────────────
    has_cf_header = any(h.lower() in _CF_HEADERS for h in resp_headers)

    # ── 2. Detectar Cloudflare por body + status ──────────────────
    cf_in_body = any(p in html_lower for p in _CF_BODY_PATTERNS)
    is_cf_status = status in (403, 503, 429)

    if (has_cf_header and is_cf_status) or (cf_in_body and is_cf_status) or \
       (cf_in_body and has_cf_header):
        motivo = []
        if has_cf_header:
            motivo.append("header cf-ray presente")
        if is_cf_status:
            motivo.append(f"status {status}")
        if cf_in_body:
            motivo.append("challenge CF en body")
        return _resultado(
            "cloudflare", status, html, resp_headers,
            "Cloudflare detectado: " + ", ".join(motivo), False
        )

    # ── 3. Detectar CAPTCHA en body ───────────────────────────────
    captcha_in_body = any(p in html_lower for p in _CAPTCHA_BODY_PATTERNS)
    if captcha_in_body:
        tipo_captcha = _identificar_captcha(html_lower)
        return _resultado(
            "captcha", status, html, resp_headers,
            f"CAPTCHA detectado: {tipo_captcha}", False
        )

    # ── 4. Sin protección — verificar si necesita JS ─────────────
    needs_js = _parece_vacio(html)
    msg = "Sin protección detectada"
    if needs_js:
        msg += " (página parece requerir JavaScript para renderizar datos)"

    return _resultado("none", status, html, resp_headers, msg, needs_js)


# ══════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════

def _resultado(tipo, status, html, headers, mensaje, needs_js):
    return {
        "tipo": tipo,
        "status_code": status,
        "html": html,
        "headers": headers,
        "mensaje": mensaje,
        "needs_js": needs_js,
    }


def _identificar_captcha(html_lower: str) -> str:
    """Intenta identificar el tipo específico de CAPTCHA."""
    if "h-captcha" in html_lower or "hcaptcha.com" in html_lower:
        return "hCaptcha"
    if "turnstile" in html_lower or "cf-turnstile" in html_lower:
        return "Cloudflare Turnstile"
    if "recaptcha" in html_lower:
        return "reCAPTCHA"
    return "CAPTCHA (tipo desconocido)"


def _parece_vacio(html: str) -> bool:
    """
    Detecta si el HTML parece vacío / SPA (React/Angular/Vue)
    que necesita JavaScript para renderizar el contenido real.
    """
    from bs4 import BeautifulSoup
    try:
        soup = BeautifulSoup(html, "html.parser")
        # Quitar scripts y estilos
        for tag in soup(["script", "style", "meta", "link", "head"]):
            tag.decompose()
        texto = soup.get_text(separator=" ", strip=True)
        # Si hay menos de 200 caracteres de texto visible, probablemente necesita JS
        return len(texto) < 200
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════
#  CLI de prueba rápida
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys
    urls_prueba = sys.argv[1:] or [
        "https://example.com",
        "https://www.senamhi.gob.pe/main.php?p=estaciones",
        "https://httpbin.org/status/403",
    ]
    for url in urls_prueba:
        print(f"\n{'='*60}")
        print(f"URL: {url}")
        r = detectar_proteccion(url)
        print(f"  Tipo       : {r['tipo']}")
        print(f"  Status     : {r['status_code']}")
        print(f"  Mensaje    : {r['mensaje']}")
        print(f"  Necesita JS: {r['needs_js']}")
        print(f"  HTML len   : {len(r['html'])} chars")
