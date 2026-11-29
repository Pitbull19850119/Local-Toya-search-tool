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

AUD = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"}
MUS = {"items": [], "paths": {}}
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


WDMNT = "/mnt/wdlist"


def scan(opt, mount_label, wd_mount=None):
    """Baut den Zeitindex. Bekannte Dateien (gleiche Größe + Änderungszeit) werden nicht neu gelesen.
    Quellen: Ordner auf der 5 TB; zusätzlich der WD-Ordner Fotos, solange die 5 TB dort noch nichts hat."""
    if ST["scanning"]:
        return
    ST["scanning"] = True
    ST["fehler"] = ""
    try:
        if not mount_label(opt.get("ziel_name", "Medien"), MOUNT):
            ST["fehler"] = "5-TB-Platte nicht gefunden"
            return
        try:
            old = json.load(open(INDEX_FILE))
        except Exception:  # noqa: BLE001
            old = {}
        new, items, paths = {}, [], {}

        def publish():
            snap = sorted(items, key=lambda x: -x[1])
            with LOCK:
                ST["items"], ST["paths"] = snap, dict(paths)
            try:
                os.makedirs(os.path.dirname(INDEX_FILE), exist_ok=True)
                json.dump({**old, **new}, open(INDEX_FILE, "w"))
            except Exception:  # noqa: BLE001
                pass

        def add(full, key, alb):
            ext = os.path.splitext(full)[1].lower()
            try:
                stt = os.stat(full)
            except OSError:
                return
            o = old.get(key)
            if o and o[0] == int(stt.st_mtime) and o[1] == stt.st_size:
                ts = o[2]
            else:
                ts = _exif_time(full) if ext in IMG else None
                ts = ts or stt.st_mtime
            new[key] = [int(stt.st_mtime), stt.st_size, ts]
            pid = hashlib.sha1(key.encode()).hexdigest()[:10]
            paths[pid] = full
            items.append([pid, int(ts), 1 if ext in VID else 0, alb])
            if len(items) % 400 == 0:
                publish()

        def walk(base, key_of, alb_of):
            n = 0
            for dp, dns, fns in os.walk(base):
                dns[:] = [d for d in dns if not d.startswith(".") and d.lower() not in SKIP_DIRS]
                for fn in fns:
                    ext = os.path.splitext(fn)[1].lower()
                    if fn.startswith(".") or (ext not in IMG and ext not in VID):
                        continue
                    full = os.path.join(dp, fn)
                    add(full, key_of(full), alb_of(dp))
                    n += 1
            return n

        def alb_mount(dp):
            alb = os.path.relpath(dp, MOUNT).replace(os.sep, "/")
            if alb.startswith("Fotos/"):
                return alb[len("Fotos/"):]
            return "Ohne Album" if alb == "Fotos" else alb

        n_fotos = 0
        for r in (opt.get("foto_ordner") or ["Fotos"]):
            base = os.path.join(MOUNT, r)
            if os.path.isdir(base):
                c = walk(base, lambda f: os.path.relpath(f, MOUNT), alb_mount)
                if r == "Fotos":
                    n_fotos = c

        publish()

        # WD-Fotos (iCloud-Sicherung), solange die 5 TB noch keine Fotos hat
        if wd_mount and opt.get("foto_wd", True) and n_fotos == 0:
            wdb = os.path.join(WDMNT, opt.get("wd_ordner", "Fotos"))
            ok = False
            try:
                ok = wd_mount(WDMNT, True) and os.path.isdir(wdb)
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                def alb_wd(dp):
                    a = os.path.relpath(dp, wdb).replace(os.sep, "/")
                    return "Ohne Album" if a == "." else a
                walk(wdb, lambda f: "WD:" + os.path.relpath(f, WDMNT), alb_wd)
            else:
                # WD nicht erreichbar (z. B. nachts): bisherige WD-Einträge behalten
                with LOCK:
                    for it in ST["items"]:
                        p = ST["paths"].get(it[0], "")
                        if p.startswith(WDMNT):
                            items.append(it)
                            paths[it[0]] = p
                for k, v in old.items():
                    if k.startswith("WD:"):
                        new[k] = v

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


def scan_music(opt, mount_label):
    """Musik für die Diashow: Audiodateien aus den Ordnern musik_ordner (Standard: Musik) auf der 5 TB."""
    try:
        if not mount_label(opt.get("ziel_name", "Medien"), MOUNT):
            return
        items, paths = [], {}
        for r in (opt.get("musik_ordner") or ["Musik"]):
            base = os.path.join(MOUNT, r)
            for dp, dns, fns in os.walk(base):
                dns[:] = [d for d in dns if not d.startswith(".") and d.lower() not in SKIP_DIRS]
                for fn in fns:
                    if fn.startswith(".") or os.path.splitext(fn)[1].lower() not in AUD:
                        continue
                    full = os.path.join(dp, fn)
                    pid = hashlib.sha1(("m:" + full).encode()).hexdigest()[:10]
                    paths[pid] = full
                    items.append([pid, os.path.splitext(fn)[0]])
        MUS["items"], MUS["paths"] = items, paths
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- freie Musik laden (archive.org, nur Public Domain / CC0)
MLOAD = {"state": "idle", "lines": [], "geladen": 0}
FREE_LIC = ("publicdomain/zero", "publicdomain/mark", "creativecommons.org/publicdomain")


def _mload_log(t):
    MLOAD["lines"] = (MLOAD["lines"] + [t])[-40:]


def musik_laden(opt, mount_label, anzahl=25, max_mb=12):
    """Lädt Musik, deren Lizenz laut archive.org-Metadaten CC0 bzw. Public Domain ist, nach <5TB>/Musik."""
    import urllib.parse, urllib.request
    MLOAD.update(state="läuft", lines=[], geladen=0)
    try:
        root = "/mnt/musikload"
        if not mount_label(opt.get("ziel_name", "Medien"), root):
            _mload_log("5-TB-Platte nicht gefunden")
            return
        ziel = os.path.join(root, "Musik")
        os.makedirs(ziel, exist_ok=True)

        def get(url, timeout=60):
            rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Platten-Werkzeug)"})
            return urllib.request.urlopen(rq, timeout=timeout)

        q = ('mediatype:audio AND format:MP3 AND (licenseurl:*publicdomain* ) '
             'AND (subject:piano OR subject:classical OR subject:ambient OR subject:instrumental)')
        url = ("https://archive.org/advancedsearch.php?q=" + urllib.parse.quote(q)
               + "&fl[]=identifier&fl[]=licenseurl&sort[]=downloads+desc&rows=60&output=json")
        docs = json.load(get(url))["response"]["docs"]
        _mload_log(f"{len(docs)} mögliche Sammlungen gefunden")
        total = 0
        for d in docs:
            if MLOAD["geladen"] >= anzahl:
                break
            lic = str(d.get("licenseurl", "")).lower()
            if not any(f in lic for f in FREE_LIC):
                continue
            ident = d["identifier"]
            try:
                meta = json.load(get(f"https://archive.org/metadata/{ident}"))
            except Exception as ex:  # noqa: BLE001
                _mload_log(f"{ident}: Metadaten nicht lesbar ({ex})")
                continue
            files = [f for f in meta.get("files", [])
                     if f.get("name", "").lower().endswith(".mp3") and f.get("source") != "derivative"
                     or f.get("name", "").lower().endswith(".mp3") and f.get("format", "").startswith("VBR")]
            seen = set()
            for f in files:
                if MLOAD["geladen"] >= anzahl or total > 300 * 1024 * 1024:
                    break
                name = f["name"].split("/")[-1]
                size = int(f.get("size", 0) or 0)
                if name in seen or not size or size > max_mb * 1024 * 1024:
                    continue
                seen.add(name)
                safe = "".join(c for c in name if c.isalnum() or c in " ._-()")[:120]
                dst = os.path.join(ziel, f"{ident[:30]}_{safe}")
                if os.path.exists(dst):
                    continue
                try:
                    data = get(f"https://archive.org/download/{ident}/{urllib.parse.quote(f['name'])}", 120).read()
                    if not (data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")):
                        _mload_log(f"{name}: keine MP3-Datei, übersprungen")
                        continue
                    with open(dst + ".tmp", "wb") as fh:
                        fh.write(data)
                    os.replace(dst + ".tmp", dst)
                    total += len(data)
                    MLOAD["geladen"] += 1
                    _mload_log(f"{name} ({len(data) // 1024} KB) – {lic.split('//')[-1]}")
                except Exception as ex:  # noqa: BLE001
                    _mload_log(f"{name}: Fehler {ex}")
        _mload_log(f"fertig: {MLOAD['geladen']} Titel, {total // (1024 * 1024)} MB")
        scan_music(opt, mount_label)
    except Exception as ex:  # noqa: BLE001
        _mload_log(f"Fehler: {ex}")
    finally:
        MLOAD["state"] = "idle"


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


def init(app, opt, mount_label, wd_mount=None):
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

    @app.route("/api/foto/music")
    def foto_music():
        return jsonify({"count": len(MUS["items"]), "items": MUS["items"]})

    @app.route("/api/foto/song/<pid>")
    def foto_song(pid):
        p = MUS["paths"].get(pid)
        if not p or not os.path.isfile(p):
            abort(404)
        return send_file(p, conditional=True, max_age=3600)

    @app.route("/api/musik_laden", methods=["POST"])
    def musik_laden_route():
        if MLOAD["state"] == "läuft":
            return {"ok": False, "err": "läuft schon"}, 409
        threading.Thread(target=musik_laden, args=(opt(), mount_label), daemon=True).start()
        return {"ok": True}

    @app.route("/api/musik_laden_status")
    def musik_laden_status():
        return MLOAD

    @app.route("/api/foto/status")
    def foto_status():
        return {"scanning": ST["scanning"], "count": len(ST["items"]), "last": ST["last"], "fehler": ST["fehler"],
                "musik": len(MUS["items"])}

    @app.route("/api/foto/rescan", methods=["POST"])
    def foto_rescan():
        threading.Thread(target=scan, args=(opt(), mount_label, wd_mount), daemon=True).start()
        threading.Thread(target=scan_music, args=(opt(), mount_label), daemon=True).start()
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
                scan_music(opt(), mount_label)
                scan(opt(), mount_label, wd_mount)
            time.sleep(1800)

    threading.Thread(target=loop, daemon=True).start()
