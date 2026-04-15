"""
panel_universal.py — PanelUniversal: scraper para cualquier URL.

4 pestañas de contenido:
  📊 Datos   — tablas, JSON, listas extraídas
  📝 Texto   — artículo legible + guardar .txt
  🏷️ Info    — metadatos Open Graph / Twitter Card
  🎬 Videos  — info + descarga via yt-dlp
"""

import os
import io
import csv
import re

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QProgressBar,
    QFrame, QSplitter, QTabWidget, QTextBrowser, QScrollArea,
    QGridLayout, QSizePolicy,
)
from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QFont, QPixmap, QTextCharFormat, QColor, QTextCursor

try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
    HAS_WEBENGINE = True
except ImportError:
    QWebEngineView = None
    HAS_WEBENGINE = False

from widgets import Worker
from extractor import extraer_datos, extraer_metadata, extraer_texto, extraer_imagenes
from detector import detectar_proteccion
from descargador import detectar_video_url, is_ytdlp_available


# ══════════════════════════════════════════════════════════════════
#  Colores de estado
# ══════════════════════════════════════════════════════════════════

_COLOR = {
    "none":       ("#d4edda", "#155724"),
    "cloudflare": ("#fff3cd", "#856404"),
    "captcha":    ("#f8d7da", "#721c24"),
    "error":      ("#f8d7da", "#721c24"),
    "working":    ("#d1ecf1", "#0c5460"),
    "idle":       ("#e9ecef", "#495057"),
}

_BTN_PRIMARY = (
    "QPushButton{background:#0d6efd;color:white;border-radius:4px;padding:6px 12px;font-weight:bold}"
    "QPushButton:hover{background:#0b5ed7}"
    "QPushButton:disabled{background:#adb5bd}"
)
_BTN_SUCCESS = (
    "QPushButton{background:#198754;color:white;border-radius:4px;padding:6px 14px;font-weight:bold}"
    "QPushButton:hover{background:#157347}"
    "QPushButton:disabled{background:#adb5bd}"
)
_BTN_SECONDARY = (
    "QPushButton{background:#6c757d;color:white;border-radius:4px;padding:6px 10px}"
    "QPushButton:hover{background:#5c636a}"
)
_BTN_WARNING = (
    "QPushButton{background:#dc3545;color:white;border-radius:4px;padding:6px 14px;font-weight:bold}"
    "QPushButton:hover{background:#bb2d3b}"
    "QPushButton:disabled{background:#adb5bd}"
)


class PanelUniversal(QWidget):
    """Panel universal: scraping + metadata + texto + videos para cualquier URL."""

    def __init__(self):
        super().__init__()
        self._resultados_datos: list = []
        self._resultado_actual: dict = {}
        self._url_actual: str = ""
        self._html_actual: str = ""
        self._metadata: dict = {}
        self._bloques_texto: list = []
        self._imagenes: list = []
        self._info_video: dict = {}
        self._workers: list = []
        self._poll_n: int = 0

        self._poll_tmr = QTimer(self)
        self._poll_tmr.setInterval(1500)
        self._poll_tmr.timeout.connect(self._poll_webengine)

        self._build_ui()

    # ══════════════════════════════════════════════════════════════
    #  UI principal
    # ══════════════════════════════════════════════════════════════

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # ─ Título ────────────────────────────────────────────────
        titulo = QLabel("🌐 Scraper Universal")
        titulo.setFont(QFont("Arial", 14, QFont.Bold))
        root.addWidget(titulo)
        sub = QLabel("Extrae tablas, texto, metadatos y descarga videos de cualquier URL.")
        sub.setStyleSheet("color:#555;font-size:12px;")
        root.addWidget(sub)

        # ─ Barra de URL ──────────────────────────────────────────
        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://ejemplo.com  ·  https://youtube.com/watch?v=...")
        self.url_input.setStyleSheet(
            "padding:6px 10px;border:1px solid #adb5bd;border-radius:4px;font-size:13px;"
        )
        self.url_input.returnPressed.connect(self._analizar)
        self.btn_analizar = QPushButton("🔍 Analizar")
        self.btn_analizar.setFixedWidth(110)
        self.btn_analizar.setStyleSheet(_BTN_PRIMARY)
        self.btn_analizar.clicked.connect(self._analizar)
        self.btn_limpiar = QPushButton("✖ Limpiar")
        self.btn_limpiar.setFixedWidth(90)
        self.btn_limpiar.setStyleSheet(_BTN_SECONDARY)
        self.btn_limpiar.clicked.connect(self._limpiar)
        
        self.btn_descargar_todo = QPushButton("📦 Descargar Todo")
        self.btn_descargar_todo.setEnabled(False)
        self.btn_descargar_todo.setStyleSheet(_BTN_SUCCESS)
        self.btn_descargar_todo.clicked.connect(self._descargar_todo)

        url_row.addWidget(QLabel("URL:"))
        url_row.addWidget(self.url_input, 1)
        url_row.addWidget(self.btn_analizar)
        url_row.addWidget(self.btn_descargar_todo)
        url_row.addWidget(self.btn_limpiar)
        root.addLayout(url_row)

        # ─ Indicador de estado ───────────────────────────────────
        self.estado_frame = QFrame()
        self.estado_frame.setStyleSheet("QFrame{background:#e9ecef;border-radius:4px;padding:2px}")
        sf_lay = QHBoxLayout(self.estado_frame)
        sf_lay.setContentsMargins(8, 4, 8, 4)
        self.icono_estado = QLabel("⬤")
        self.icono_estado.setFixedWidth(20)
        self.lbl_estado = QLabel("Listo para analizar")
        self.lbl_estado.setWordWrap(True)
        sf_lay.addWidget(self.icono_estado)
        sf_lay.addWidget(self.lbl_estado, 1)
        root.addWidget(self.estado_frame)

        # ─ WebEngine (para captcha / JS) — por encima de las tabs ─
        if HAS_WEBENGINE and QWebEngineView:
            self.webview = QWebEngineView()
            self.webview.setMinimumHeight(320)
            self.webview.setVisible(False)
            root.addWidget(self.webview)
        else:
            self.webview = None

        # ─ Pestañas de contenido ─────────────────────────────────
        self.content_tabs = QTabWidget()
        self.content_tabs.setStyleSheet("""
            QTabBar::tab{padding:6px 16px;font-weight:bold}
            QTabBar::tab:selected{background:#0d6efd;color:white;border-radius:4px 4px 0 0}
            QTabBar::tab:!selected{background:#f0f0f0;color:#495057}
        """)
        root.addWidget(self.content_tabs, 1)

        self._build_tab_datos()
        self._build_tab_texto()
        self._build_tab_info()
        self._build_tab_video()

    # ══════════════════════════════════════════════════════════════
    #  Pestaña 📊 Datos
    # ══════════════════════════════════════════════════════════════

    def _build_tab_datos(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 4, 4)

        sel_row = QHBoxLayout()
        self.cb_datos = QComboBox()
        self.cb_datos.setEnabled(False)
        self.cb_datos.currentIndexChanged.connect(self._on_dato_cambiado)
        sel_row.addWidget(QLabel("Bloque:"))
        sel_row.addWidget(self.cb_datos, 1)
        lay.addLayout(sel_row)

        self.tabla = QTableWidget()
        self.tabla.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tabla.horizontalHeader().setStretchLastSection(True)
        self.tabla.verticalHeader().setVisible(False)
        lay.addWidget(self.tabla, 1)

        bot = QHBoxLayout()
        self.lbl_info_datos = QLabel("")
        self.lbl_info_datos.setStyleSheet("color:#555;font-size:12px;")
        self.btn_csv = QPushButton("⬇ Exportar CSV")
        self.btn_csv.setEnabled(False)
        self.btn_csv.setStyleSheet(_BTN_SUCCESS)
        self.btn_csv.clicked.connect(self._exportar_csv)
        bot.addWidget(self.lbl_info_datos, 1)
        bot.addWidget(self.btn_csv)
        lay.addLayout(bot)

        self.content_tabs.addTab(w, "📊 Datos")

    # ══════════════════════════════════════════════════════════════
    #  Pestaña 📝 Texto
    # ══════════════════════════════════════════════════════════════

    def _build_tab_texto(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 4, 4)

        self.txt_browser = QTextBrowser()
        self.txt_browser.setReadOnly(True)
        self.txt_browser.setStyleSheet(
            "QTextBrowser{font-size:13px;line-height:1.5;"
            "background:#fafafa;border:1px solid #dee2e6;border-radius:4px;padding:8px}"
        )
        lay.addWidget(self.txt_browser, 1)

        bot = QHBoxLayout()
        self.lbl_info_texto = QLabel("")
        self.lbl_info_texto.setStyleSheet("color:#555;font-size:12px;")
        self.btn_guardar_txt = QPushButton("💾 Guardar .txt")
        self.btn_guardar_txt.setEnabled(False)
        self.btn_guardar_txt.setStyleSheet(_BTN_SUCCESS)
        self.btn_guardar_txt.clicked.connect(self._guardar_txt)
        self.btn_copiar = QPushButton("📋 Copiar")
        self.btn_copiar.setEnabled(False)
        self.btn_copiar.setStyleSheet(_BTN_SECONDARY)
        self.btn_copiar.clicked.connect(self._copiar_texto)
        bot.addWidget(self.lbl_info_texto, 1)
        bot.addWidget(self.btn_copiar)
        bot.addWidget(self.btn_guardar_txt)
        lay.addLayout(bot)

        self.content_tabs.addTab(w, "📝 Texto")

    # ══════════════════════════════════════════════════════════════
    #  Pestaña 🏷 Info (metadatos)
    # ══════════════════════════════════════════════════════════════

    def _build_tab_info(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 4, 4)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea{border:none}")
        self.info_container = QWidget()
        self.info_lay = QVBoxLayout(self.info_container)
        self.info_lay.setSpacing(6)
        self.info_lay.addStretch()
        scroll.setWidget(self.info_container)
        lay.addWidget(scroll, 1)

        bot = QHBoxLayout()
        self.btn_export_json = QPushButton("💾 Exportar JSON")
        self.btn_export_json.setEnabled(False)
        self.btn_export_json.setStyleSheet(_BTN_SUCCESS)
        self.btn_export_json.clicked.connect(self._exportar_json)
        bot.addStretch(1)
        bot.addWidget(self.btn_export_json)
        lay.addLayout(bot)

        self.content_tabs.addTab(w, "🏷️ Info")

    # ══════════════════════════════════════════════════════════════
    #  Pestaña 🎬 Videos
    # ══════════════════════════════════════════════════════════════

    def _build_tab_video(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 12, 8, 8)
        lay.setSpacing(10)

        # Aviso si yt-dlp no disponible
        if not is_ytdlp_available():
            aviso = QLabel("⚠ yt-dlp no instalado.\nEjecuta: pip install yt-dlp")
            aviso.setAlignment(Qt.AlignCenter)
            aviso.setStyleSheet("color:#856404;font-size:13px;font-weight:bold;")
            lay.addWidget(aviso)
            lay.addStretch()
            self.content_tabs.addTab(w, "🎬 Videos")
            return

        # ── Card de información del video ──────────────────────
        card = QFrame()
        card.setStyleSheet(
            "QFrame{background:#f8f9fa;border:1px solid #dee2e6;"
            "border-radius:8px;padding:4px}"
        )
        card_lay = QHBoxLayout(card)
        card_lay.setSpacing(12)

        # Thumbnail
        self.lbl_thumb = QLabel()
        self.lbl_thumb.setFixedSize(200, 112)
        self.lbl_thumb.setAlignment(Qt.AlignCenter)
        self.lbl_thumb.setStyleSheet(
            "background:#dee2e6;border-radius:4px;color:#6c757d;font-size:11px;"
        )
        self.lbl_thumb.setText("Sin thumbnail")
        card_lay.addWidget(self.lbl_thumb)

        # Info
        info_vid_lay = QVBoxLayout()
        info_vid_lay.setSpacing(4)
        self.lbl_vid_titulo = QLabel("—")
        self.lbl_vid_titulo.setFont(QFont("Arial", 12, QFont.Bold))
        self.lbl_vid_titulo.setWordWrap(True)
        self.lbl_vid_canal = QLabel("")
        self.lbl_vid_canal.setStyleSheet("color:#555;")
        self.lbl_vid_stats = QLabel("")
        self.lbl_vid_stats.setStyleSheet("color:#555;font-size:12px;")
        self.lbl_vid_plat = QLabel("")
        self.lbl_vid_plat.setStyleSheet(
            "color:white;background:#0d6efd;border-radius:3px;"
            "padding:2px 8px;font-size:11px;font-weight:bold;"
        )
        self.lbl_vid_plat.setFixedHeight(22)
        self.lbl_vid_plat.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        info_vid_lay.addWidget(self.lbl_vid_titulo)
        info_vid_lay.addWidget(self.lbl_vid_canal)
        info_vid_lay.addWidget(self.lbl_vid_stats)
        info_vid_lay.addWidget(self.lbl_vid_plat)
        info_vid_lay.addStretch()
        card_lay.addLayout(info_vid_lay, 1)
        lay.addWidget(card)

        # ── Descripción ────────────────────────────────────────
        self.txt_vid_desc = QTextBrowser()
        self.txt_vid_desc.setMaximumHeight(100)
        self.txt_vid_desc.setStyleSheet(
            "QTextBrowser{font-size:12px;border:1px solid #dee2e6;"
            "border-radius:4px;background:#fff;padding:4px}"
        )
        self.txt_vid_desc.setPlaceholderText("Descripción del video...")
        lay.addWidget(self.txt_vid_desc)

        # ── Selector de calidad + descarga ─────────────────────
        dl_frame = QFrame()
        dl_frame.setStyleSheet(
            "QFrame{background:#fff;border:1px solid #dee2e6;border-radius:6px;padding:4px}"
        )
        dl_lay = QVBoxLayout(dl_frame)
        dl_lay.setSpacing(8)

        cal_row = QHBoxLayout()
        cal_row.addWidget(QLabel("📹 Calidad:"))
        self.cb_calidad = QComboBox()
        self.cb_calidad.setEnabled(False)
        self.cb_calidad.setMinimumWidth(260)
        cal_row.addWidget(self.cb_calidad, 1)
        dl_lay.addLayout(cal_row)

        # Barra de progreso
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        self.progress_bar.setStyleSheet(
            "QProgressBar{border:1px solid #dee2e6;border-radius:4px;height:20px;text-align:center}"
            "QProgressBar::chunk{background:#0d6efd;border-radius:4px}"
        )
        dl_lay.addWidget(self.progress_bar)

        self.lbl_dl_status = QLabel("")
        self.lbl_dl_status.setStyleSheet("color:#555;font-size:12px;")
        dl_lay.addWidget(self.lbl_dl_status)

        btn_row = QHBoxLayout()
        self.btn_descargar = QPushButton("⬇  Descargar video")
        self.btn_descargar.setEnabled(False)
        self.btn_descargar.setStyleSheet(_BTN_WARNING)
        self.btn_descargar.clicked.connect(self._iniciar_descarga)
        self.btn_carpeta = QPushButton("📁 Elegir carpeta")
        self.btn_carpeta.setEnabled(False)
        self.btn_carpeta.setStyleSheet(_BTN_SECONDARY)
        self.btn_carpeta.clicked.connect(self._elegir_carpeta_descarga)
        btn_row.addWidget(self.btn_carpeta)
        btn_row.addWidget(self.btn_descargar, 1)
        dl_lay.addLayout(btn_row)

        lay.addWidget(dl_frame)
        lay.addStretch()

        self._carpeta_descarga = os.path.expanduser("~/Downloads")
        self.content_tabs.addTab(w, "🎬 Videos")

    # ══════════════════════════════════════════════════════════════
    #  Lógica: Analizar URL
    # ══════════════════════════════════════════════════════════════

    def _analizar(self):
        url = self.url_input.text().strip()
        if not url:
            self._set_estado("idle", "⚠ Ingresa una URL primero.")
            return
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
            self.url_input.setText(url)

        self._url_actual = url
        self._limpiar_resultados()
        self.btn_analizar.setEnabled(False)
        self._set_estado("working", f"🔍 Analizando {url} …")

        # ¿Es URL de video?
        if detectar_video_url(url) and is_ytdlp_available():
            self._set_estado("working", "🎬 URL de video detectada — obteniendo información…")
            w = Worker(lambda cb: self._tarea_video(url, cb))
            w.prog.connect(lambda m: self._set_estado("working", m))
            w.ok.connect(self._on_video_ok)
            w.err.connect(self._on_analisis_err)
            self._track(w)
            w.start()
        else:
            w = Worker(lambda cb: self._tarea_analizar(url, cb))
            w.prog.connect(lambda m: self._set_estado("working", m))
            w.ok.connect(self._on_analisis_ok)
            w.err.connect(self._on_analisis_err)
            self._track(w)
            w.start()

    # ─ Tarea de scraping general ─────────────────────────────────

    def _tarea_analizar(self, url: str, cb=None) -> dict:
        def prog(m):
            if cb: cb(m)

        prog("🔍 Detectando protección de la página…")
        det = detectar_proteccion(url, timeout=15)
        tipo = det["tipo"]

        if tipo == "cloudflare":
            prog("🛡 Cloudflare detectado — intentando bypass automático…")
            try:
                from bypass import bypass_cloudflare
                html = bypass_cloudflare(url, timeout=40)
                prog("✓ Cloudflare evadido — extrayendo contenido…")
            except Exception as e:
                prog(f"⚠ Bypass falló: {e} — usando WebEngine…")
                return {"needs_webengine": True, "url": url, "tipo_prot": tipo}
            cloudflare_bypassed = True
        elif tipo == "captcha":
            prog(f"🔒 {det['mensaje']} — se abrirá ventana para resolver…")
            return {"needs_webengine": True, "url": url, "tipo_prot": tipo,
                    "mensaje": det["mensaje"]}
        else:
            prog("✓ Sin protección — extrayendo contenido…")
            html = det["html"]
            cloudflare_bypassed = False
            if not html or det["needs_js"]:
                prog("⚙ La página requiere JavaScript — usando WebEngine…")
                return {"needs_webengine": True, "url": url, "tipo_prot": tipo}

        return self._extraer_todo(html, url, cloudflare_bypassed, tipo)

    def _extraer_todo(self, html, url, cloudflare_bypassed=False, tipo_prot="none"):
        """Ejecuta todas las extracciones sobre el HTML dado."""
        datos       = extraer_datos(html, url)
        metadata    = extraer_metadata(html, url)
        bloques_txt = extraer_texto(html)
        imagenes    = extraer_imagenes(html, url)
        return {
            "needs_webengine":    False,
            "tipo_prot":          tipo_prot,
            "cloudflare_bypassed": cloudflare_bypassed,
            "datos":              datos,
            "metadata":           metadata,
            "bloques_texto":      bloques_txt,
            "imagenes":           imagenes,
            "html":               html,
        }

    # ─ Tarea de video ────────────────────────────────────────────

    def _tarea_video(self, url: str, cb=None) -> dict:
        def prog(m):
            if cb: cb(m)
        prog("🎬 Obteniendo información del video…")
        from descargador import obtener_info_video
        info = obtener_info_video(url)
        prog("✓ Información obtenida — cargando…")
        return {"tipo": "video", "info": info, "url": url}

    # ══════════════════════════════════════════════════════════════
    #  Callbacks de Workers
    # ══════════════════════════════════════════════════════════════

    def _on_analisis_ok(self, data: dict):
        self.btn_analizar.setEnabled(True)
        if data.get("needs_webengine"):
            self._activar_webengine(data["url"], data.get("tipo_prot", "captcha"),
                                    data.get("mensaje", ""))
            return
        self._poblar_todo(data)

    def _on_video_ok(self, data: dict):
        self.btn_analizar.setEnabled(True)
        if data.get("tipo") == "video":
            info = data["info"]
            self._mostrar_info_video(info)
            msg = f"🎬 Video detectado: {info.get('plataforma','')} — selecciona calidad y descarga"

            # Inyectar comentarios extraídos en la pestaña de Datos
            if info.get("comentarios"):
                bloque_comentarios = {
                    "tipo": "lista",
                    "titulo": f"📝 Comentarios de Usuarios ({len(info['comentarios'])})",
                    "headers": ["Usuario", "Comentario"],
                    "filas": info["comentarios"],
                    "n_filas": len(info["comentarios"]),
                    "fuente": "Video Extractor",
                }
                self._resultados_datos = [bloque_comentarios]
                self._poblar_datos()
                self.btn_descargar_todo.setEnabled(True)
                msg += f" | ✓ Extraídos {len(info['comentarios'])} comentarios"
            else:
                self._resultados_datos = []
                self._poblar_datos()
                self.btn_descargar_todo.setEnabled(False)

            self._set_estado("none", msg)
            self.content_tabs.setCurrentIndex(3)  # pestaña Videos

    def _on_analisis_err(self, m: str):
        self.btn_analizar.setEnabled(True)
        self._set_estado("error", f"❌ Error: {m[:200]}")

    # ══════════════════════════════════════════════════════════════
    #  WebEngine (captcha / JS-heavy)
    # ══════════════════════════════════════════════════════════════

    def _activar_webengine(self, url: str, tipo: str, mensaje: str = ""):
        if not self.webview:
            self._set_estado("error",
                "Se necesita WebEngine para esta página. Instala: pip install PySide6-WebEngine")
            self.btn_analizar.setEnabled(True)
            return
        color = "captcha" if tipo == "captcha" else "working"
        msg = (f"🔒 {mensaje or 'CAPTCHA detectado'} — resuelve el captcha en la ventana de arriba "
               "y los datos se cargarán automáticamente." if tipo == "captcha"
               else "⚙ Cargando con JavaScript habilitado…")
        self._set_estado(color, msg)
        self.webview.setVisible(True)
        self.webview.load(QUrl(url))
        self._poll_n = 0
        if not self._poll_tmr.isActive():
            self._poll_tmr.start()

    def _poll_webengine(self):
        if not self.webview or not self.webview.isVisible():
            self._poll_tmr.stop()
            return
        self._poll_n += 1
        if self._poll_n > 200:
            self._poll_tmr.stop()
            self._set_estado("error", "⏱ Tiempo agotado. Intenta de nuevo.")
            self.btn_analizar.setEnabled(True)
            return
        self.webview.page().runJavaScript(
            "document.documentElement.outerHTML", self._on_webengine_html)

    def _on_webengine_html(self, html: str):
        if not html:
            return
        datos = extraer_datos(html, self._url_actual)
        bloques = extraer_texto(html)
        if datos or (bloques and len(bloques) > 3):
            self._poll_tmr.stop()
            self.webview.setVisible(False)
            data = self._extraer_todo(html, self._url_actual)
            self._poblar_todo(data)

    # ══════════════════════════════════════════════════════════════
    #  Poblar todas las pestañas
    # ══════════════════════════════════════════════════════════════

    def _poblar_todo(self, data: dict):
        self._resultados_datos = data.get("datos", [])
        self._metadata         = data.get("metadata", {})
        self._bloques_texto    = data.get("bloques_texto", [])
        self._imagenes         = data.get("imagenes", [])
        self._html_actual      = data.get("html", "")

        self._poblar_datos()
        self._poblar_texto()
        self._poblar_info()

        bypassed = data.get("cloudflare_bypassed", False)
        tipo     = data.get("tipo_prot", "none")
        n_datos  = len(self._resultados_datos)
        n_txt    = len(self._bloques_texto)
        n_img    = len(self._imagenes)
        msg_cf   = " | ✓ Cloudflare evadido" if bypassed else ""
        self._set_estado(
            "none" if tipo in ("none",) else tipo,
            f"✓ {n_datos} bloque(s) de datos · {n_txt} párrafos · {n_img} imágenes{msg_cf}"
        )
        self.btn_descargar_todo.setEnabled(n_datos > 0 or n_txt > 0 or len(self._metadata) > 0)

    # ─ Datos ─────────────────────────────────────────────────────

    def _poblar_datos(self):
        resultados = self._resultados_datos
        self.cb_datos.blockSignals(True)
        self.cb_datos.clear()
        if resultados:
            for r in resultados:
                icono = {"tabla": "📊", "json": "📋", "lista": "📝", "kv": "🔑"}.get(r["tipo"], "•")
                self.cb_datos.addItem(f"{icono} {r['titulo']}  ({r['n_filas']} filas)")
            self.cb_datos.setEnabled(True)
            self.cb_datos.blockSignals(False)
            self.cb_datos.setCurrentIndex(0)
            self._on_dato_cambiado(0)
        else:
            self.cb_datos.setEnabled(False)
            self.cb_datos.blockSignals(False)
            self.tabla.setRowCount(0)
            self.tabla.setColumnCount(0)
            self.lbl_info_datos.setText("Sin datos estructurados en esta página.")
            self.btn_csv.setEnabled(False)

    def _on_dato_cambiado(self, idx: int):
        if idx < 0 or idx >= len(self._resultados_datos):
            return
        r = self._resultados_datos[idx]
        self._resultado_actual = r
        self._llenar_tabla(r["headers"], r["filas"])
        self.lbl_info_datos.setText(
            f"  {r['tipo'].upper()} · {r['n_filas']} filas · "
            f"{len(r['headers'])} cols · {r['fuente']}")
        self.btn_csv.setEnabled(bool(r["filas"]))

    def _llenar_tabla(self, headers, filas):
        self.tabla.setColumnCount(len(headers))
        self.tabla.setHorizontalHeaderLabels(headers)
        self.tabla.setRowCount(len(filas))
        for ri, fila in enumerate(filas):
            for ci, val in enumerate(fila):
                item = QTableWidgetItem(str(val))
                item.setTextAlignment(Qt.AlignCenter)
                self.tabla.setItem(ri, ci, item)

    # ─ Texto ─────────────────────────────────────────────────────

    def _poblar_texto(self):
        bloques = self._bloques_texto
        if not bloques:
            self.txt_browser.setPlainText("No se extrajo texto de esta página.")
            self.btn_guardar_txt.setEnabled(False)
            self.btn_copiar.setEnabled(False)
            self.lbl_info_texto.setText("")
            return

        doc = self.txt_browser.document()
        doc.clear()
        cursor = QTextCursor(doc)

        h1_fmt = QTextCharFormat()
        h1_fmt.setFontPointSize(18)
        h1_fmt.setFontWeight(QFont.Bold)
        h1_fmt.setForeground(QColor("#1a1a2e"))

        h2_fmt = QTextCharFormat()
        h2_fmt.setFontPointSize(14)
        h2_fmt.setFontWeight(QFont.Bold)
        h2_fmt.setForeground(QColor("#16213e"))

        h3_fmt = QTextCharFormat()
        h3_fmt.setFontPointSize(12)
        h3_fmt.setFontWeight(QFont.Bold)
        h3_fmt.setForeground(QColor("#0f3460"))

        p_fmt = QTextCharFormat()
        p_fmt.setFontPointSize(11)
        p_fmt.setForeground(QColor("#333333"))

        li_fmt = QTextCharFormat()
        li_fmt.setFontPointSize(11)
        li_fmt.setForeground(QColor("#555555"))

        fmts = {"h1": h1_fmt, "h2": h2_fmt, "h3": h3_fmt, "p": p_fmt, "li": li_fmt}
        prefijos = {"h1": "", "h2": "", "h3": "", "p": "", "li": "  • "}

        for bloque in bloques:
            fmt = fmts.get(bloque["tipo"], p_fmt)
            pre = prefijos.get(bloque["tipo"], "")
            cursor.insertText(pre + bloque["texto"] + "\n\n", fmt)

        n_palabras = sum(len(b["texto"].split()) for b in bloques)
        self.lbl_info_texto.setText(f"  {len(bloques)} párrafos · ~{n_palabras} palabras")
        self.btn_guardar_txt.setEnabled(True)
        self.btn_copiar.setEnabled(True)

    # ─ Info (metadatos) ──────────────────────────────────────────

    def _poblar_info(self):
        meta = self._metadata
        # Vaciar contenedor
        while self.info_lay.count() > 1:
            item = self.info_lay.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        if not meta or not any(meta.values()):
            lbl = QLabel("No se encontraron metadatos en esta página.")
            lbl.setStyleSheet("color:#888;font-size:12px;")
            self.info_lay.insertWidget(0, lbl)
            self.btn_export_json.setEnabled(False)
            return

        campos_principales = [
            ("🏷️ Título",        meta.get("titulo", "")),
            ("📝 Descripción",    meta.get("descripcion", "")),
            ("👤 Autor",          meta.get("autor", "")),
            ("🌐 Sitio",          meta.get("sitio", "")),
            ("📅 Fecha",          meta.get("fecha", "")),
            ("🔗 URL canónica",   meta.get("url_canonica", "")),
            ("📌 Tipo",           meta.get("tipo", "")),
            ("🔍 Palabras clave", meta.get("palabras_clave", "")),
        ]

        grid = QGridLayout()
        grid.setSpacing(6)
        row = 0

        # Imagen OG (thumbnail)
        img_url = meta.get("imagen", "")
        if img_url:
            thumb = self._cargar_thumbnail(img_url, 300, 160)
            if thumb:
                lbl_img = QLabel()
                lbl_img.setPixmap(thumb)
                lbl_img.setAlignment(Qt.AlignCenter)
                lbl_img.setFixedSize(300, 160)
                grid.addWidget(lbl_img, row, 0, 1, 2, Qt.AlignCenter)
                row += 1

        for campo, valor in campos_principales:
            if not valor:
                continue
            lbl_campo = QLabel(campo + ":")
            lbl_campo.setStyleSheet("font-weight:bold;color:#333;font-size:12px;")
            lbl_campo.setFixedWidth(130)
            lbl_valor = QLabel(str(valor)[:200])
            lbl_valor.setWordWrap(True)
            lbl_valor.setStyleSheet("color:#555;font-size:12px;")
            grid.addWidget(lbl_campo, row, 0, Qt.AlignTop)
            grid.addWidget(lbl_valor, row, 1, Qt.AlignTop)
            row += 1

        grid_widget = QWidget()
        grid_widget.setLayout(grid)
        self.info_lay.insertWidget(0, grid_widget)
        self.btn_export_json.setEnabled(True)

    # ─ Video ─────────────────────────────────────────────────────

    def _mostrar_info_video(self, info: dict):
        self._info_video = info
        self.lbl_vid_titulo.setText(info.get("titulo", "Sin título"))
        self.lbl_vid_canal.setText(f"📺 {info.get('canal', '')}")

        stats_parts = []
        if info.get("duracion_str"): stats_parts.append(f"⏱ {info['duracion_str']}")
        if info.get("vistas"):       stats_parts.append(f"👁 {info['vistas']} vistas")
        if info.get("likes"):        stats_parts.append(f"👍 {info['likes']}")
        if info.get("fecha"):        stats_parts.append(f"📅 {info['fecha']}")
        self.lbl_vid_stats.setText("  ·  ".join(stats_parts))

        plat = info.get("plataforma", "Video")
        self.lbl_vid_plat.setText(f"  {plat}  ")

        desc = info.get("descripcion", "")
        self.txt_vid_desc.setPlainText(desc or "(Sin descripción)")

        # Thumbnail
        thumb_url = info.get("thumbnail", "")
        if thumb_url:
            pix = self._cargar_thumbnail(thumb_url, 200, 112)
            if pix:
                self.lbl_thumb.setPixmap(pix)

        # Formatos en el combo
        self.cb_calidad.clear()
        for f in info.get("formatos", []):
            self.cb_calidad.addItem(
                f"{f['calidad']}  [{f['ext']}]  {f['tamanio']}",
                userData=f["id"]
            )
        self.cb_calidad.setEnabled(True)
        self.btn_descargar.setEnabled(True)
        self.btn_carpeta.setEnabled(True)

    def _elegir_carpeta_descarga(self):
        carpeta = QFileDialog.getExistingDirectory(self, "Elegir carpeta de destino",
                                                    self._carpeta_descarga)
        if carpeta:
            self._carpeta_descarga = carpeta
            self.lbl_dl_status.setText(f"📁 {carpeta}")

    def _iniciar_descarga(self):
        if not self._info_video:
            return
        url        = self._info_video.get("url", self._url_actual)
        formato_id = self.cb_calidad.currentData() or "bestvideo+bestaudio/best"
        carpeta    = self._carpeta_descarga

        self.btn_descargar.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.lbl_dl_status.setText("⏳ Iniciando descarga…")

        from descargador import descargar_video

        def on_prog(pct, vel, tam):
            self.progress_bar.setValue(int(pct))
            self.lbl_dl_status.setText(f"⬇ {pct:.1f}%  ·  {vel}  ·  {tam}")

        def on_fin(ruta):
            self.progress_bar.setValue(100)
            nombre = os.path.basename(ruta) if ruta else ""
            self.lbl_dl_status.setText(f"✅ Descarga completa: {nombre}")
            self.btn_descargar.setEnabled(True)
            QMessageBox.information(self, "Descarga completa",
                f"✅ Video guardado en:\n{ruta or carpeta}")

        def on_err(msg):
            self.progress_bar.setVisible(False)
            self.lbl_dl_status.setText(f"❌ Error: {msg[:150]}")
            self.btn_descargar.setEnabled(True)

        descargar_video(url, carpeta, formato_id,
                        cb_progreso=on_prog, cb_fin=on_fin, cb_err=on_err)

    # ══════════════════════════════════════════════════════════════
    #  Exportaciones
    # ══════════════════════════════════════════════════════════════

    def _exportar_csv(self):
        r = self._resultado_actual
        if not r or not r.get("filas"):
            return
        nombre_sug = re.sub(r"[^\w\-.]", "_", r.get("titulo", "datos"))[:40] + ".csv"
        ruta, _ = QFileDialog.getSaveFileName(self, "Guardar CSV", nombre_sug, "CSV (*.csv)")
        if not ruta:
            return
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["# URL", self._url_actual])
        w.writerow([])
        if r["headers"]:
            w.writerow(r["headers"])
        for fila in r["filas"]:
            w.writerow(fila)
        with open(ruta, "wb") as f:
            f.write(("\ufeff" + buf.getvalue()).encode("utf-8"))
        kb = os.path.getsize(ruta) // 1024
        QMessageBox.information(self, "CSV exportado",
            f"✓ {r['n_filas']} filas guardadas (~{kb} KB)\n\n{ruta}")

    def _guardar_txt(self):
        if not self._bloques_texto:
            return
        ruta, _ = QFileDialog.getSaveFileName(self, "Guardar texto", "contenido.txt",
                                               "Texto (*.txt)")
        if not ruta:
            return
        lineas = []
        for b in self._bloques_texto:
            if b["tipo"] in ("h1", "h2", "h3"):
                lineas.append("\n" + "=" * 60)
                lineas.append(b["texto"])
                lineas.append("=" * 60)
            elif b["tipo"] == "li":
                lineas.append("  • " + b["texto"])
            else:
                lineas.append(b["texto"])
            lineas.append("")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(f"URL: {self._url_actual}\n\n")
            f.write("\n".join(lineas))
        QMessageBox.information(self, "Guardado", f"✓ Texto guardado en:\n{ruta}")

    def _copiar_texto(self):
        from PySide6.QtWidgets import QApplication
        texto = "\n\n".join(b["texto"] for b in self._bloques_texto)
        QApplication.clipboard().setText(texto)
        self.lbl_info_texto.setText("✓ Texto copiado al portapapeles")

    def _exportar_json(self):
        import json as _json
        if not self._metadata:
            return
        ruta, _ = QFileDialog.getSaveFileName(self, "Guardar JSON", "metadata.json",
                                               "JSON (*.json)")
        if not ruta:
            return
        datos = {k: v for k, v in self._metadata.items() if k != "todos_los_meta"}
        datos["url"] = self._url_actual
        datos["todos_los_meta"] = self._metadata.get("todos_los_meta", {})
        with open(ruta, "w", encoding="utf-8") as f:
            _json.dump(datos, f, ensure_ascii=False, indent=2)
        QMessageBox.information(self, "JSON exportado", f"✓ Guardado en:\n{ruta}")

    def _descargar_todo(self):
        carpeta = QFileDialog.getExistingDirectory(self, "Elegir carpeta para descargar todo")
        if not carpeta:
            return
            
        import json as _json
        guardados = 0
        
        # 1. Guardar Texto
        if self._bloques_texto:
            ruta_txt = os.path.join(carpeta, "texto_extraido.txt")
            lineas = []
            for b in self._bloques_texto:
                if b["tipo"] in ("h1", "h2", "h3"):
                    lineas.append("\n" + "=" * 60)
                    lineas.append(b["texto"])
                    lineas.append("=" * 60)
                elif b["tipo"] == "li":
                    lineas.append("  • " + b["texto"])
                else:
                    lineas.append(b["texto"])
                lineas.append("")
            try:
                with open(ruta_txt, "w", encoding="utf-8") as f:
                    f.write(f"URL: {self._url_actual}\n\n")
                    f.write("\n".join(lineas))
                guardados += 1
            except Exception as e:
                print(f"Error guardando texto: {e}")
            
        # 2. Guardar Metadata
        if self._metadata and any(self._metadata.values()):
            ruta_json = os.path.join(carpeta, "metadatos.json")
            datos = {k: v for k, v in self._metadata.items() if k != "todos_los_meta"}
            datos["url"] = self._url_actual
            try:
                with open(ruta_json, "w", encoding="utf-8") as f:
                    _json.dump(datos, f, ensure_ascii=False, indent=2)
                guardados += 1
            except Exception as e:
                print(f"Error guardando JSON: {e}")
            
        # 3. Guardar Datos (Tablas)
        if self._resultados_datos:
            for i, r in enumerate(self._resultados_datos):
                if not r.get("filas"):
                    continue
                nombre_limpio = re.sub(r"[^\w\-]", "_", r.get("titulo", f"tabla_{i}"))[:30]
                ruta_csv = os.path.join(carpeta, f"datos_{i}_{nombre_limpio}.csv")
                try:
                    buf = io.StringIO()
                    w = csv.writer(buf, lineterminator="\n")
                    if r["headers"]:
                        w.writerow(r["headers"])
                    for fila in r["filas"]:
                        w.writerow(fila)
                    with open(ruta_csv, "wb") as f:
                        f.write(("\ufeff" + buf.getvalue()).encode("utf-8"))
                    guardados += 1
                except Exception as e:
                    print(f"Error guardando CSV: {e}")
                
        if guardados > 0:
            QMessageBox.information(self, "Descarga Completa", f"✅ Se guardaron {guardados} archivo(s) en:\n{carpeta}")
        else:
            QMessageBox.warning(self, "Aviso", "No hubo datos para guardar.")

    # ══════════════════════════════════════════════════════════════
    #  Helpers
    # ══════════════════════════════════════════════════════════════

    def _cargar_thumbnail(self, url: str, w: int, h: int) -> QPixmap:
        """Descarga una imagen y la retorna como QPixmap escalado."""
        try:
            from curl_cffi import requests as cr
            r = cr.get(url, impersonate="chrome", timeout=8)
            data = r.content
        except Exception:
            try:
                import requests
                r = requests.get(url, timeout=8, verify=False)
                data = r.content
            except Exception:
                return None
        pix = QPixmap()
        pix.loadFromData(data)
        if pix.isNull():
            return None
        return pix.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def _set_estado(self, clave: str, texto: str):
        bg, fg = _COLOR.get(clave, _COLOR["idle"])
        self.estado_frame.setStyleSheet(
            f"QFrame{{background:{bg};border-radius:4px;padding:2px}}"
        )
        self.lbl_estado.setStyleSheet(f"color:{fg};font-size:12px;")
        self.icono_estado.setStyleSheet(f"color:{fg};")
        self.lbl_estado.setText(texto)

    def _limpiar(self):
        self.url_input.clear()
        self._limpiar_resultados()
        self._set_estado("idle", "Listo para analizar")
        if self.webview:
            self.webview.setVisible(False)
            self.webview.load(QUrl("about:blank"))
        self._poll_tmr.stop()
        self.btn_analizar.setEnabled(True)
        self.btn_descargar_todo.setEnabled(False)

    def _limpiar_resultados(self):
        self._resultados_datos = []
        self._resultado_actual = {}
        self._metadata = {}
        self._bloques_texto = []
        self._imagenes = []
        self._info_video = {}
        self.cb_datos.clear()
        self.cb_datos.setEnabled(False)
        self.btn_descargar_todo.setEnabled(False)
        self.tabla.setRowCount(0)
        self.tabla.setColumnCount(0)
        self.btn_csv.setEnabled(False)
        self.txt_browser.clear()
        self.btn_guardar_txt.setEnabled(False)
        self.btn_copiar.setEnabled(False)
        self.lbl_info_datos.setText("")
        self.lbl_info_texto.setText("")
        # Limpiar video si aplica
        if is_ytdlp_available():
            self.lbl_vid_titulo.setText("—")
            self.lbl_vid_canal.setText("")
            self.lbl_vid_stats.setText("")
            self.lbl_vid_plat.setText("")
            self.txt_vid_desc.clear()
            self.cb_calidad.clear()
            self.cb_calidad.setEnabled(False)
            self.btn_descargar.setEnabled(False)
            self.btn_carpeta.setEnabled(False)
            self.progress_bar.setVisible(False)
            self.progress_bar.setValue(0)
            self.lbl_dl_status.setText("")
            self.lbl_thumb.setText("Sin thumbnail")
            self.lbl_thumb.setPixmap(QPixmap())

    def _track(self, w: Worker):
        self._workers.append(w)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        w.finished.connect(w.deleteLater)
