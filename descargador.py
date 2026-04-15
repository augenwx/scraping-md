"""
descargador.py — Descarga de videos usando yt-dlp.

Soporta 1000+ sitios: YouTube, Vimeo, TikTok, Twitter/X,
Instagram, Facebook, Twitch, Dailymotion, y más.

Instalación:
    pip install yt-dlp

Uso básico:
    from descargador import detectar_video_url, obtener_info_video, descargar_video
"""

import os
import re
import threading

# ══════════════════════════════════════════════════════════════════
#  Plataformas de video conocidas (detección rápida sin yt-dlp)
# ══════════════════════════════════════════════════════════════════

_VIDEO_HOSTS = [
    "youtube.com", "youtu.be",
    "vimeo.com",
    "tiktok.com",
    "twitter.com", "x.com", "t.co",
    "instagram.com",
    "facebook.com", "fb.watch",
    "twitch.tv",
    "dailymotion.com",
    "reddit.com",
    "bilibili.com",
    "rumble.com",
    "odysee.com",
    "bitchute.com",
    "streamable.com",
    "ted.com",
    "vk.com",
]


def detectar_video_url(url: str) -> bool:
    """
    Retorna True si la URL es de una plataforma de video conocida.
    Detección rápida por hostname, sin llamar a yt-dlp.
    """
    try:
        from urllib.parse import urlparse
        host = urlparse(url).netloc.lower().replace("www.", "")
        return any(h in host for h in _VIDEO_HOSTS)
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════
#  Obtener información del video (sin descargar)
# ══════════════════════════════════════════════════════════════════

def obtener_info_video(url: str) -> dict:
    """
    Extrae metadata del video usando yt-dlp sin descargarlo.

    Returns dict con:
        titulo, canal, duracion_str, vistas, likes,
        fecha, descripcion, thumbnail, plataforma,
        formatos (lista de calidades disponibles)

    Raises:
        ImportError  si yt-dlp no está instalado
        Exception    si la URL no es reconocida
    """
    import yt_dlp

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "noplaylist": True,
        "getcomments": True,
    }

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise ValueError("No se pudo obtener información del video.")

    # Formatos disponibles (filtrar y ordenar)
    formatos_raw = info.get("formats") or []
    formatos = _procesar_formatos(formatos_raw)

    # Duración legible
    dur = info.get("duration") or 0
    duracion_str = _segundos_a_tiempo(dur)

    # Vistas y likes con formato
    vistas  = _fmt_numero(info.get("view_count"))
    likes   = _fmt_numero(info.get("like_count"))

    # Fecha
    fecha = info.get("upload_date") or ""
    if fecha and len(fecha) == 8:
        fecha = f"{fecha[6:8]}/{fecha[4:6]}/{fecha[:4]}"

    # Descripción (truncada)
    desc = (info.get("description") or "").strip()
    if len(desc) > 1500:
        desc = desc[:1500] + "…"

    # Extraer comentarios si están disponibles
    comentarios = []
    if "comments" in info and info["comments"]:
        for c in info["comments"][:50]:
            autor = c.get("author") or "Usuario"
            texto = c.get("text") or ""
            # Limitar longitud del texto y evitar strings vacíos
            if texto:
                comentarios.append([autor, texto.strip()[:1000]])

    return {
        "titulo":       info.get("title") or "",
        "canal":        info.get("uploader") or info.get("channel") or "",
        "duracion_str": duracion_str,
        "duracion_seg": dur,
        "vistas":       vistas,
        "likes":        likes,
        "fecha":        fecha,
        "descripcion":  desc,
        "thumbnail":    info.get("thumbnail") or "",
        "plataforma":   info.get("extractor_key") or "",
        "url":          url,
        "formatos":     formatos,
        "comentarios":  comentarios,
        "id":           info.get("id") or "",
    }


def _procesar_formatos(formatos_raw: list) -> list:
    """Filtra y condensa los formatos disponibles en opciones claras."""
    # Formatos combinados (video+audio) y solo-audio
    out = []
    seen_res = set()

    # Primero: formatos con video + audio (mp4/webm)
    for f in reversed(formatos_raw):
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        ext    = f.get("ext") or ""
        height = f.get("height") or 0
        fid    = f.get("format_id") or ""

        if vcodec == "none" or acodec == "none":
            continue
        if ext not in ("mp4", "webm", "mkv"):
            continue
        if height in seen_res:
            continue

        seen_res.add(height)
        filesize = f.get("filesize") or f.get("filesize_approx") or 0
        tam = f"~{filesize // (1024*1024)} MB" if filesize else "tamaño desconocido"
        calidad = f"{height}p" if height else "desconocida"

        out.append({
            "id":      fid,
            "ext":     ext,
            "calidad": calidad,
            "tamanio": tam,
            "tipo":    "video+audio",
        })

    out.sort(key=lambda x: int(x["calidad"].replace("p", "") or 0), reverse=True)

    # Limitar a las 5 mejores calidades
    out = out[:5]

    # Agregar opción de mejor calidad automática
    out.insert(0, {
        "id":      "bestvideo+bestaudio/best",
        "ext":     "mp4",
        "calidad": "🏆 Mejor calidad (auto)",
        "tamanio": "variable",
        "tipo":    "video+audio",
    })

    # Agregar opción de solo audio
    for f in reversed(formatos_raw):
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        ext    = f.get("ext") or ""
        if vcodec != "none":
            continue
        if acodec == "none":
            continue
        if ext in ("m4a", "mp3", "webm", "opus"):
            filesize = f.get("filesize") or f.get("filesize_approx") or 0
            tam = f"~{filesize // 1024} KB" if filesize else "tamaño desconocido"
            out.append({
                "id":      "bestaudio/best",
                "ext":     ext,
                "calidad": "🎵 Solo audio",
                "tamanio": tam,
                "tipo":    "solo-audio",
            })
            break

    if not any(f["tipo"] == "solo-audio" for f in out):
        out.append({
            "id":      "bestaudio/best",
            "ext":     "m4a",
            "calidad": "🎵 Solo audio",
            "tamanio": "variable",
            "tipo":    "solo-audio",
        })

    return out


# ══════════════════════════════════════════════════════════════════
#  Descargar video
# ══════════════════════════════════════════════════════════════════

def descargar_video(url: str, carpeta: str, formato_id: str = "bestvideo+bestaudio/best",
                    cb_progreso=None, cb_fin=None, cb_err=None) -> None:
    """
    Descarga el video en un hilo separado para no bloquear la UI.

    Args:
        url:         URL del video.
        carpeta:     Carpeta de destino.
        formato_id:  ID de formato yt-dlp (ej. "137+140", o "bestvideo+bestaudio/best").
        cb_progreso: callback(pct: float, velocidad: str, tamanio: str)
        cb_fin:      callback(ruta: str) — llamado al terminar
        cb_err:      callback(msg: str) — llamado en error
    """
    def _run():
        try:
            _descargar_interno(url, carpeta, formato_id, cb_progreso, cb_fin)
        except Exception as e:
            if cb_err:
                cb_err(str(e))

    t = threading.Thread(target=_run, daemon=True)
    t.start()


def _descargar_interno(url, carpeta, formato_id, cb_progreso, cb_fin):
    import yt_dlp

    ruta_final = [None]

    def hook(d):
        status = d.get("status")
        if status == "downloading":
            pct_raw  = d.get("_percent_str", "0%").strip().replace("%", "")
            velocidad = d.get("_speed_str", "?").strip()
            total_str = d.get("_total_bytes_str") or d.get("_total_bytes_estimate_str") or "?"
            try:
                pct = float(pct_raw)
            except ValueError:
                pct = 0.0
            if cb_progreso:
                cb_progreso(pct, velocidad, total_str)
        elif status == "finished":
            ruta_final[0] = d.get("filename", "")

    # Si es best quality, usar postprocessor para fusionar
    es_combinado = "+" in formato_id or "best" in formato_id
    pps = [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}] if es_combinado else []

    opts = {
        "format":           formato_id,
        "outtmpl":          os.path.join(carpeta, "%(title)s.%(ext)s"),
        "progress_hooks":   [hook],
        "quiet":            True,
        "no_warnings":      True,
        "noplaylist":       True,
        "merge_output_format": "mp4",
    }
    if pps:
        opts["postprocessors"] = pps

    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])

    if cb_fin:
        cb_fin(ruta_final[0] or carpeta)


# ══════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════

def _segundos_a_tiempo(seg: int) -> str:
    """Convierte segundos a cadena MM:SS o HH:MM:SS."""
    if not seg:
        return "Desconocida"
    seg = int(seg)
    h, rem = divmod(seg, 3600)
    m, s   = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _fmt_numero(n) -> str:
    """Formatea un número grande con separadores de miles."""
    if n is None:
        return "—"
    try:
        return f"{int(n):,}".replace(",", ".")
    except (ValueError, TypeError):
        return str(n)


def is_ytdlp_available() -> bool:
    """Comprueba si yt-dlp está instalado."""
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


# ══════════════════════════════════════════════════════════════════
#  CLI de prueba rápida
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    if not is_ytdlp_available():
        print("yt-dlp no instalado. Ejecuta: pip install yt-dlp")
        sys.exit(1)

    url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    print(f"Obteniendo info de: {url}\n")

    info = obtener_info_video(url)
    print(f"Título     : {info['titulo']}")
    print(f"Canal      : {info['canal']}")
    print(f"Plataforma : {info['plataforma']}")
    print(f"Duración   : {info['duracion_str']}")
    print(f"Vistas     : {info['vistas']}")
    print(f"Likes      : {info['likes']}")
    print(f"Fecha      : {info['fecha']}")
    print(f"Thumbnail  : {info['thumbnail']}")
    print(f"\nFormatos disponibles ({len(info['formatos'])}):")
    for f in info["formatos"]:
        print(f"  [{f['id'][:20]:20}] {f['calidad']:20} {f['ext']:6} {f['tamanio']}")
