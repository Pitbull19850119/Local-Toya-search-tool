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
CACHE = os.path.join(MOUNT, ".fotocache", "img")
OLD_CACHE = "/data/fotocache"
INDEX_FILE = "/data/foto_index.json"

AUD = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"}
MUS = {"items": [], "paths": {}}
HIDE = set()
CELLS = {}
GEO = {}
FAV = set()
ST = {"scanning": False, "items": [], "paths": {}, "last": None, "fehler": ""}
LOCK = threading.Lock()


def _gps(ex):
    try:
        g = ex.get_ifd(0x8825)
        if not g or 2 not in g or 4 not in g:
            return None

        def deg(v):
            return float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600

        lat = deg(g[2]) * (-1 if str(g.get(1, "N")).upper().startswith("S") else 1)
        lon = deg(g[4]) * (-1 if str(g.get(3, "E")).upper().startswith("W") else 1)
        if abs(lat) < 0.001 and abs(lon) < 0.001:
            return None
        return lat, lon
    except Exception:  # noqa: BLE001
        return None


def _exif_info(path):
    """(Aufnahmezeit oder None, (lat, lon) oder None)"""
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            val = None
            try:
                val = ex.get_ifd(0x8769).get(0x9003)
            except Exception:  # noqa: BLE001
                pass
            val = val or ex.get(0x9003) or ex.get(0x0132)
            ts = None
            if val:
                try:
                    ts = datetime.strptime(str(val)[:19], "%Y:%m:%d %H:%M:%S").timestamp()
                except Exception:  # noqa: BLE001
                    ts = None
            return ts, _gps(ex)
    except Exception:  # noqa: BLE001
        return None, None


def _cell(lat, lon):
    return f"{round(lat, 1)},{round(lon, 1)}"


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

        seen = set()
        dedupe = opt.get("foto_dedupe", True)
        excl = opt.get("diashow_ausschluss") or []
        HIDE.clear()

        def add(full, key, alb):
            ext = os.path.splitext(full)[1].lower()
            try:
                stt = os.stat(full)
            except OSError:
                return
            o = old.get(key)
            if o and o[0] == int(stt.st_mtime) and o[1] == stt.st_size and len(o) >= 5:
                ts, lat, lon = o[2], o[3], o[4]
            else:
                ts, gps = _exif_info(full) if ext in IMG else (None, None)
                ts = ts or stt.st_mtime
                lat, lon = gps if gps else (None, None)
            if dedupe:
                dk = (stt.st_size, int(ts))
                if dk in seen:
                    return
                seen.add(dk)
            new[key] = [int(stt.st_mtime), stt.st_size, ts, lat, lon]
            pid = hashlib.sha1(key.encode()).hexdigest()[:10]
            low = full.lower()
            if (ext == ".png" or "screenshot" in low or "bildschirmfoto" in low
                    or any(x.lower() in low for x in excl)):
                HIDE.add(pid)
            paths[pid] = full
            if lat is not None:
                CELLS[pid] = _cell(lat, lon)
            items.append([pid, int(ts), 1 if ext in VID else 0, alb, int(stt.st_mtime)])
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

        roots = opt.get("foto_ordner") or ["Fotos"]
        n_fotos = 0
        for r in roots:
            base = os.path.join(MOUNT, r)
            if r == "Fotos" and os.path.isdir(base):
                n_fotos = walk(base, lambda f: os.path.relpath(f, MOUNT), alb_mount)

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

        # übrige Ordner (z. B. WD-Kopie) zuletzt, damit bei Duplikaten die benannten Alben gewinnen
        for r in roots:
            base = os.path.join(MOUNT, r)
            if r != "Fotos" and os.path.isdir(base):
                walk(base, lambda f: os.path.relpath(f, MOUNT), alb_mount)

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


# ---------------------------------------------------------------- Favoriten, Orte, schnelle Videos
FAV_FILE = "/data/foto_fav.json"
TRASH_LOG = "/data/foto_trash.json"
GEO_FILE = "/data/foto_geo.json"
FS_DIR = os.path.join(MOUNT, ".fotocache", "fs")
FS_CAP = 150 * 1024 ** 3


def _load_json(path, default):
    try:
        return json.load(open(path))
    except Exception:  # noqa: BLE001
        return default


def _save_json(path, obj):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump(obj, open(path, "w"), ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass


def geocode_missing():
    """Ortsnamen für Fotos mit GPS (Raster ~11 km) über OpenStreetMap/Nominatim, höchstens 1 Anfrage pro Sekunde."""
    import urllib.request
    todo = sorted({c for c in CELLS.values() if c not in GEO})[:300]
    for c in todo:
        lat, lon = c.split(",")
        url = (f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&accept-language=de"
               f"&lat={lat}&lon={lon}")
        try:
            rq = urllib.request.Request(url, headers={"User-Agent": "Hengen-Fotos/1.0 (privat, Heimnetz)"})
            a = json.load(urllib.request.urlopen(rq, timeout=20)).get("address", {})
            name = (a.get("city") or a.get("town") or a.get("village") or a.get("municipality")
                    or a.get("county") or a.get("state") or "")
            GEO[c] = (name + ", " if name else "") + a.get("country", "")
        except Exception:  # noqa: BLE001
            break  # offline / gesperrt: beim nächsten Durchlauf weiter
        time.sleep(1.2)
    _save_json(GEO_FILE, GEO)


def _remux_path(pid):
    return os.path.join(FS_DIR, pid + ".mp4")


REMUX_Q = []
REMUX_LOCK = threading.Lock()
REMUX_ACTIVE = {"pid": None}


def remux_one(pid, src):
    """Verlustfrei mit +faststart umpacken (AVI: nach H.264/AAC umwandeln). True, wenn fertig."""
    dst = _remux_path(pid)
    if os.path.exists(dst):
        return True
    if os.path.exists(dst + ".fail"):
        return False
    ext = os.path.splitext(src)[1].lower()
    os.makedirs(FS_DIR, exist_ok=True)
    REMUX_ACTIVE["pid"] = pid
    try:
        if ext in (".avi", ".wmv", ".mpg", ".mpeg", ".flv"):
            cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-i", src, "-c:v", "libx264",
                   "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-movflags", "+faststart",
                   "-f", "mp4", dst + ".tmp"]
        else:
            cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-i", src, "-c", "copy",
                   "-movflags", "+faststart", "-f", "mp4", dst + ".tmp"]
        r = subprocess.run(cmd, capture_output=True, timeout=4 * 3600)
        if r.returncode == 0 and os.path.exists(dst + ".tmp"):
            os.replace(dst + ".tmp", dst)
            return True
        open(dst + ".fail", "w").write((r.stderr or b"")[-500:].decode("utf8", "ignore"))
    except Exception as ex:  # noqa: BLE001
        try:
            open(dst + ".fail", "w").write(str(ex))
        except OSError:
            pass
    finally:
        REMUX_ACTIVE["pid"] = None
        try:
            os.remove(dst + ".tmp")
        except OSError:
            pass
    return False


def purge_trash(days=30):
    tdir = os.path.join(MOUNT, "_Papierkorb", "Fotos-App")
    if not os.path.isdir(tdir):
        return
    log = _load_json(TRASH_LOG, {})
    for fn in os.listdir(tdir):
        p = os.path.join(tdir, fn)
        try:
            if time.time() - os.path.getmtime(p) > days * 86400:
                os.remove(p)
                log.pop(fn, None)
        except OSError:
            pass
    _save_json(TRASH_LOG, log)


def remux_worker():
    """Arbeitet zuerst angeforderte Videos ab (REMUX_Q), sonst nichts; der Rest kommt über remux_videos()."""
    while True:
        item = None
        with REMUX_LOCK:
            if REMUX_Q:
                item = REMUX_Q.pop(0)
        if item:
            remux_one(*item)
        else:
            time.sleep(2)


def request_remux(pid, src):
    with REMUX_LOCK:
        if not any(q[0] == pid for q in REMUX_Q) and REMUX_ACTIVE["pid"] != pid:
            REMUX_Q.insert(0, (pid, src))


def remux_videos():
    """Alle großen Videos im Hintergrund umpacken (moov-Atom nach vorn), höchstens FS_CAP Platz."""
    try:
        os.makedirs(FS_DIR, exist_ok=True)
        used = sum(os.path.getsize(os.path.join(FS_DIR, f)) for f in os.listdir(FS_DIR))
        with LOCK:
            vids = [(it[0], ST["paths"].get(it[0])) for it in ST["items"] if it[2] == 1]
        def _sz(x):
            try:
                return os.path.getsize(x[1])
            except Exception:  # noqa: BLE001
                return 0

        vids.sort(key=_sz, reverse=True)  # die größten (längsten) Videos zuerst
        for pid, src in vids:
            if not src or not os.path.isfile(src) or used > FS_CAP:
                continue
            ext = os.path.splitext(src)[1].lower()
            dst = _remux_path(pid)
            if ext not in (".mp4", ".mov", ".m4v", ".avi") or os.path.exists(dst) or os.path.exists(dst + ".fail"):
                continue
            if os.path.getsize(src) < 40 * 1024 * 1024:
                continue
            while REMUX_ACTIVE["pid"] or REMUX_Q:
                time.sleep(3)
            if remux_one(pid, src):
                used += os.path.getsize(dst)
    except Exception:  # noqa: BLE001
        pass


def _thumb_path(pid, kind):
    os.makedirs(os.path.join(CACHE, kind), exist_ok=True)
    return os.path.join(CACHE, kind, pid + ".jpg")


def _make_image(src, dst, size):
    with Image.open(src) as im:
        try:
            im.draft("RGB", (size * 2, size * 2))  # JPEG: viel schneller dekodieren
        except Exception:  # noqa: BLE001
            pass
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


DUR_FILE = "/data/foto_dur.json"
DUR = {}
JOBS = {}


def ensure_thumb(pid, src, size=360, kind="t"):
    dst = _thumb_path(pid, kind)
    if os.path.exists(dst):
        return True
    ext = os.path.splitext(src)[1].lower()
    try:
        if ext in VID:
            return _make_video_thumb(src, dst, size)
        _make_image(src, dst, size)
        return True
    except Exception:  # noqa: BLE001
        return False


def probe_durations():
    """Videolängen (Sekunden) per ffprobe, gemerkt in /data/foto_dur.json."""
    try:
        with LOCK:
            vids = [(it[0], ST["paths"].get(it[0])) for it in ST["items"] if it[2] == 1]
        n = 0
        for pid, src in vids:
            if pid in DUR or not src:
                continue
            try:
                r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", src], capture_output=True, timeout=60)
                DUR[pid] = int(float(r.stdout.decode().strip() or 0))
            except Exception:  # noqa: BLE001
                DUR[pid] = 0
            n += 1
            if n % 50 == 0:
                _save_json(DUR_FILE, DUR)
        _save_json(DUR_FILE, DUR)
    finally:
        JOBS["dur"] = False


def pregen_thumbs():
    """Vorschaubilder im Hintergrund vorab erzeugen: zuerst Album-Titelbilder, dann alles, neueste zuerst."""
    try:
        with LOCK:
            items = list(ST["items"])
            paths = dict(ST["paths"])
        covers, seen = [], set()
        for it in items:  # items sind nach Zeit absteigend sortiert
            if it[3] not in seen:
                seen.add(it[3])
                covers.append(it)
        order = covers + [it for it in items if it not in covers]
        for it in order:
            src = paths.get(it[0])
            if src and os.path.isfile(src):
                ensure_thumb(it[0], src)
    finally:
        JOBS["thumbs"] = False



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
        out = [it + [GEO.get(CELLS.get(it[0], ""), ""), DUR.get(it[0], 0), 1 if it[0] in HIDE else 0] for it in items]
        return jsonify({"count": len(out), "scanning": ST["scanning"], "last": ST["last"], "items": out})

    @app.route("/api/foto/fav")
    def foto_fav():
        return jsonify({"ids": sorted(FAV)})

    @app.route("/api/foto/fav/<pid>", methods=["POST"])
    def foto_fav_toggle(pid):
        if pid in FAV:
            FAV.discard(pid)
        else:
            FAV.add(pid)
        _save_json(FAV_FILE, sorted(FAV))
        return jsonify({"fav": pid in FAV})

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

    @app.route("/api/foto/info/<pid>")
    def foto_info(pid):
        src = path_of(pid)
        fs = _remux_path(pid)
        out = {"pfad": src, "mb": round(os.path.getsize(src) / 1048576, 1),
               "umgepackt": os.path.isfile(fs), "fehler": "", "arbeitet": REMUX_ACTIVE["pid"] == pid,
               "warteschlange": len(REMUX_Q)}
        if os.path.exists(fs + ".fail"):
            out["fehler"] = open(fs + ".fail").read()[-300:]
        try:
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                "format=duration,format_name:stream=codec_name,codec_type,width,height,r_frame_rate",
                                "-of", "json", src], capture_output=True, timeout=60)
            out["probe"] = json.loads(r.stdout or b"{}")
        except Exception as ex:  # noqa: BLE001
            out["probe"] = str(ex)
        return jsonify(out)

    @app.route("/api/foto/meta/<pid>")
    def foto_meta(pid):
        src = path_of(pid)
        out = {"name": os.path.basename(src), "ordner": os.path.dirname(src).replace(MOUNT, "").replace(WDMNT, "WD"),
               "mb": round(os.path.getsize(src) / 1048576, 1)}
        try:
            with Image.open(src) as im:
                out["groesse"] = f"{im.width} x {im.height}"
                ex = im.getexif()
                kam = " ".join(x for x in (str(ex.get(0x010F, "")).strip(), str(ex.get(0x0110, "")).strip()) if x)
                if kam:
                    out["kamera"] = kam
        except Exception:  # noqa: BLE001
            pass
        return jsonify(out)

    @app.route("/api/foto/trash/<pid>", methods=["POST"])
    def foto_trash(pid):
        src = path_of(pid)
        if not src.startswith(MOUNT + "/"):
            return {"ok": False, "err": "Liegt auf der WD (nur lesbar) – Löschen nur auf der 5-TB-Platte möglich"}, 409
        tdir = os.path.join(MOUNT, "_Papierkorb", "Fotos-App")
        os.makedirs(tdir, exist_ok=True)
        dst = os.path.join(tdir, f"{int(time.time())}_{os.path.basename(src)}")
        try:
            os.rename(src, dst)
        except OSError as ex:
            return {"ok": False, "err": f"Verschieben nicht möglich: {ex}"}, 500
        log = _load_json(TRASH_LOG, {})
        log[os.path.basename(dst)] = src
        _save_json(TRASH_LOG, log)
        with LOCK:
            ST["items"] = [it for it in ST["items"] if it[0] != pid]
            ST["paths"].pop(pid, None)
        FAV.discard(pid)
        return {"ok": True}

    @app.route("/api/foto/prepare/<pid>", methods=["POST"])
    def foto_prepare(pid):
        src = path_of(pid)
        request_remux(pid, src)
        return {"ok": True}

    @app.route("/api/foto/file/<pid>")
    def foto_file(pid):
        src = path_of(pid)
        fs = _remux_path(pid)
        if os.path.splitext(src)[1].lower() in VID and os.path.isfile(fs):
            return send_file(fs, mimetype="video/mp4", conditional=True, max_age=3600)
        if os.path.splitext(src)[1].lower() in VID and os.path.getsize(src) > 40 * 1024 * 1024:
            request_remux(pid, src)  # nächstes Mal schnell
        return send_file(src, conditional=True, max_age=3600)

    FAV.update(_load_json(FAV_FILE, []))
    DUR.update(_load_json(DUR_FILE, {}))
    GEO.update(_load_json(GEO_FILE, {}))

    def loop():
        time.sleep(20)
        while True:
            if (opt().get("foto_token") or "").strip():
                scan_music(opt(), mount_label)
                scan(opt(), mount_label, wd_mount)
                geocode_missing()
                remux_videos()
            time.sleep(1800)

    def forever(fn, pause):
        def run():
            time.sleep(30)
            while True:
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(pause)
        threading.Thread(target=run, daemon=True).start()

    try:
        import shutil
        shutil.rmtree(OLD_CACHE, ignore_errors=True)  # alter Cache lag in /data und blähte die HA-Sicherung auf
    except Exception:  # noqa: BLE001
        pass
    forever(lambda: purge_trash(30), 6 * 3600)
    forever(probe_durations, 60)   # Videolängen laufend nachtragen (auch während des Scans)
    forever(pregen_thumbs, 300)    # Vorschaubilder laufend vorab erzeugen
    threading.Thread(target=remux_worker, daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
