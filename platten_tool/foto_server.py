"""Foto-Server: liefert die Fotos/Videos der 5-TB-Platte für die Shield-App.

Endpunkte (alle brauchen ?t=<foto_token> oder Header X-Token):
  /api/foto/index   -> {"count", "scanning", "items": [[id, zeit, video(0/1)], ...]} neueste zuerst
  /api/foto/thumb/<id>  -> JPEG-Vorschau (360 px, wird zwischengespeichert)
  /api/foto/view/<id>   -> JPEG in Bildschirmgröße (max 2560 px), nur Fotos
  /api/foto/file/<id>   -> Original (mit Range, auch für Videos)
  /api/foto/status
"""
import hashlib, io, json, os, subprocess, threading, time
from datetime import datetime

from flask import Response, abort, jsonify, request, send_file
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:  # noqa: BLE001
    pass

IMG = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif", ".tif", ".tiff"}
VID = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".3gp", ".mts", ".m2ts", ".webm"}
SKIP_DIRS = {"_papierkorb", "@eadir", ".trickplay", "lost+found", "$recycle.bin"}
MOUNT = "/mnt/fotosrv"
CACHE = "/data/fotocache"
INDEX_FILE = "/data/foto_index.json"

ST = {"scanning": False, "items": [], "paths": {}, "last": None, "fehler": ""}
LOCK = threading.Lock()


def _exif_time(path):
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            val = None
            try:
                val = ex.get_ifd(0x8769).get(0x9003)
            except Exception:  # noqa: BLE001
                pass
            val = val or ex.get(0x9003) or ex.get(0x0132)
            if val:
                return datetime.strptime(str(val)[:19], "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:  # noqa: BLE001
        pass
    return None


def scan(opt, mount_label):
    """Baut den Zeitindex. Bekannte Dateien (gleiche Größe + Änderungszeit) werden nicht neu gelesen."""
    if ST["scanning"]:
        return
    ST["scanning"] = True
    ST["fehler"] = ""
    try:
        if not mount_label(opt.get("ziel_name", "Medien"), MOUNT):
            ST["fehler"] = "5-TB-Platte nicht gefunden"
            return
        roots = opt.get("foto_ordner") or ["Fotos"]
        try:
            old = json.load(open(INDEX_FILE))
        except Exception:  # noqa: BLE001
            old = {}
        new, items, paths = {}, [], {}
        for r in roots:
            base = os.path.join(MOUNT, r)
            if not os.path.isdir(base):
                continue
            for dp, dns, fns in os.walk(base):
                dns[:] = [d for d in dns if not d.startswith(".") and d.lower() not in SKIP_DIRS]
                for fn in fns:
                    ext = os.path.splitext(fn)[1].lower()
                    if fn.startswith(".") or (ext not in IMG and ext not in VID):
                        continue
                    full = os.path.join(dp, fn)
                    try:
                        stt = os.stat(full)
                    except OSError:
                        continue
                    rel = os.path.relpath(full, MOUNT)
                    o = old.get(rel)
                    if o and o[0] == int(stt.st_mtime) and o[1] == stt.st_size:
                        ts = o[2]
                    else:
                        ts = _exif_time(full) if ext in IMG else None
                        ts = ts or stt.st_mtime
                    new[rel] = [int(stt.st_mtime), stt.st_size, ts]
                    pid = hashlib.sha1(rel.encode()).hexdigest()[:10]
                    paths[pid] = full
                    alb = os.path.relpath(dp, MOUNT).replace(os.sep, "/")
                    if alb.startswith("Fotos/"):
                        alb = alb[len("Fotos/"):]
                    elif alb == "Fotos":
                        alb = "Ohne Album"
                    items.append([pid, int(ts), 1 if ext in VID else 0, alb])
        items.sort(key=lambda x: -x[1])
        with LOCK:
            ST["items"], ST["paths"] = items, paths
        ST["last"] = time.strftime("%d.%m. %H:%M")
        os.makedirs(os.path.dirname(INDEX_FILE), exist_ok=True)
        json.dump(new, open(INDEX_FILE, "w"))
    except Exception as ex:  # noqa: BLE001
        ST["fehler"] = str(ex)
    finally:
        ST["scanning"] = False


def _thumb_path(pid, kind):
    os.makedirs(os.path.join(CACHE, kind), exist_ok=True)
    return os.path.join(CACHE, kind, pid + ".jpg")


def _make_image(src, dst, size):
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((size, size))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dst + ".tmp", "JPEG", quality=82 if size > 600 else 78)
    os.replace(dst + ".tmp", dst)


def _make_video_thumb(src, dst, size):
    for ss in ("1", "0"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", ss, "-i", src, "-frames:v", "1",
                            "-vf", f"scale='min({size},iw)':-2", "-f", "image2", dst + ".tmp.jpg"],
                           capture_output=True, timeout=60)
        if r.returncode == 0 and os.path.exists(dst + ".tmp.jpg"):
            os.replace(dst + ".tmp.jpg", dst)
            return True
    return False


def init(app, opt, mount_label):
    """Registriert die Routen und startet den Hintergrund-Scan (alle 30 Minuten)."""

    @app.before_request
    def _auth():
        if not request.path.startswith("/api/foto/"):
            return None
        tok = (opt().get("foto_token") or "").strip()
        got = request.args.get("t") or request.headers.get("X-Token", "")
        if not tok or got != tok:
            return Response("Foto-Server: Token fehlt oder ist falsch", 403)
        return None

    def path_of(pid):
        p = ST["paths"].get(pid)
        if not p or not os.path.isfile(p):
            abort(404)
        return p

    @app.route("/api/foto/index")
    def foto_index():
        with LOCK:
            items = ST["items"]
        return jsonify({"count": len(items), "scanning": ST["scanning"], "last": ST["last"], "items": items})

    @app.route("/api/foto/status")
    def foto_status():
        return {"scanning": ST["scanning"], "count": len(ST["items"]), "last": ST["last"], "fehler": ST["fehler"]}

    @app.route("/api/foto/rescan", methods=["POST"])
    def foto_rescan():
        threading.Thread(target=scan, args=(opt(), mount_label), daemon=True).start()
        return {"ok": True}

    def cached(pid, kind, size):
        src = path_of(pid)
        dst = _thumb_path(pid, kind)
        if not os.path.exists(dst):
            ext = os.path.splitext(src)[1].lower()
            ok = True
            try:
                if ext in VID:
                    ok = _make_video_thumb(src, dst, size)
                else:
                    _make_image(src, dst, size)
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                abort(404)
        r = send_file(dst, mimetype="image/jpeg", conditional=True, max_age=31536000)
        return r

    @app.route("/api/foto/thumb/<pid>")
    def foto_thumb(pid):
        return cached(pid, "t", 360)

    @app.route("/api/foto/view/<pid>")
    def foto_view(pid):
        if os.path.splitext(path_of(pid))[1].lower() in VID:
            abort(404)
        return cached(pid, "v", 2560)

    @app.route("/api/foto/file/<pid>")
    def foto_file(pid):
        return send_file(path_of(pid), conditional=True, max_age=3600)

    def loop():
        time.sleep(20)
        while True:
            if (opt().get("foto_token") or "").strip():
                scan(opt(), mount_label)
            time.sleep(1800)

    threading.Thread(target=loop, daemon=True).start()
