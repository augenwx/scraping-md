"""
bypass.py — Evasión automática de Cloudflare usando DrissionPage.

Estrategia:
  1. Usa DrissionPage (Chrome real en modo stealth) para resolver el challenge CF.
  2. Si DrissionPage no está instalado, cae a Selenium headless (más lento, menos efectivo).
  3. Retorna el HTML de la página ya desbloqueada.

Instalación DrissionPage:
  pip install DrissionPage
"""

import time

# ══════════════════════════════════════════════════════════════════
#  Excepciones propias
# ══════════════════════════════════════════════════════════════════

class CloudflareBypassError(Exception):
    """Se lanza cuando no se pudo resolver el challenge de Cloudflare."""
    pass


# ══════════════════════════════════════════════════════════════════
#  Función principal
# ══════════════════════════════════════════════════════════════════

def bypass_cloudflare(url: str, timeout: int = 40) -> str:
    """
    Navega a la URL usando un browser stealth y espera a que Cloudflare
    resuelva el challenge automáticamente.

    Args:
        url:     URL a visitar.
        timeout: Segundos máximos esperando la resolución del challenge.

    Returns:
        HTML de la página tras pasar el challenge.

    Raises:
        CloudflareBypassError: Si no se pudo resolver en el tiempo dado.
    """
    try:
        return _bypass_drission(url, timeout)
    except ImportError:
        # DrissionPage no instalado — usar selenium como fallback
        return _bypass_selenium(url, timeout)


# ══════════════════════════════════════════════════════════════════
#  Método 1: DrissionPage (preferido)
# ══════════════════════════════════════════════════════════════════

def _bypass_drission(url: str, timeout: int) -> str:
    """
    Usa DrissionPage con ChromiumPage para bypassear Cloudflare.
    DrissionPage maneja automáticamente los challenges de Cloudflare 5.
    """
    from DrissionPage import ChromiumPage, ChromiumOptions

    opts = ChromiumOptions()
    # Configuraciones anti-detección
    opts.set_argument("--no-sandbox")
    opts.set_argument("--disable-dev-shm-usage")
    opts.set_argument("--disable-blink-features=AutomationControlled")
    opts.set_argument("--disable-infobars")
    opts.set_argument("--window-size=1280,800")
    # No usar headless porque Cloudflare lo detecta
    # opts.headless()  # ← NO activar para Cloudflare

    page = ChromiumPage(addr_or_opts=opts)
    try:
        page.get(url)

        # Esperar hasta que desaparezca el challenge de CF
        deadline = time.time() + timeout
        while time.time() < deadline:
            page_src = page.html or ""
            if not _tiene_cf_challenge(page_src):
                # ¡Challenge resuelto! Retornar el HTML de la página real
                return page.html

            time.sleep(0.8)

        # Tiempo agotado
        raise CloudflareBypassError(
            f"No se pudo resolver el challenge de Cloudflare en {timeout}s para {url}"
        )
    finally:
        try:
            page.quit()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════
#  Método 2: Selenium headless (fallback)
# ══════════════════════════════════════════════════════════════════

def _bypass_selenium(url: str, timeout: int) -> str:
    """
    Fallback usando Selenium con Chrome. Menos efectivo que DrissionPage
    pero funciona si DrissionPage no está instalado.
    Aplica varios trucos anti-detección vía CDP.
    """
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service

    try:
        from webdriver_manager.chrome import ChromeDriverManager
        service = Service(ChromeDriverManager().install())
    except Exception:
        service = Service()  # Usa chromedriver del PATH

    opts = Options()
    # NO usar headless para Cloudflare
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1280,800")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    drv = webdriver.Chrome(service=service, options=opts)
    try:
        # Eliminar señales de automatización
        drv.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                window.chrome = { runtime: {} };
                Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3]});
                Object.defineProperty(navigator, 'languages', {get: () => ['es-PE','es','en']});
            """
        })

        drv.get(url)

        # Esperar resolución del challenge
        deadline = time.time() + timeout
        while time.time() < deadline:
            src = drv.page_source or ""
            if not _tiene_cf_challenge(src):
                return drv.page_source
            time.sleep(1.0)

        raise CloudflareBypassError(
            f"Cloudflare no resuelto en {timeout}s (modo Selenium fallback) para {url}"
        )
    finally:
        try:
            drv.quit()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════

_CF_CHALLENGE_SIGNALS = [
    "cf-browser-verification",
    "cf_chl_prog",
    "jschl_vc",
    "checking your browser",
    "cf-please-wait",
    "cf-spinner",
    "ddos protection by cloudflare",
    "cf-challenge",
    "why do i have to complete a captcha",
    "one more step",
    "attention required",
]


def _tiene_cf_challenge(html: str) -> bool:
    """Devuelve True si el HTML todavía muestra un challenge de Cloudflare."""
    hl = html.lower()
    return any(s in hl for s in _CF_CHALLENGE_SIGNALS)


def is_drissionpage_available() -> bool:
    """Comprueba si DrissionPage está instalado."""
    try:
        import DrissionPage  # noqa: F401
        return True
    except ImportError:
        return False


# ══════════════════════════════════════════════════════════════════
#  CLI de prueba rápida
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
    print(f"DrissionPage disponible: {is_drissionpage_available()}")
    print(f"Intentando bypass en: {url}")
    try:
        html = bypass_cloudflare(url, timeout=30)
        print(f"✓ Éxito! HTML obtenido: {len(html)} caracteres")
        print(html[:500])
    except CloudflareBypassError as e:
        print(f"✗ {e}")
