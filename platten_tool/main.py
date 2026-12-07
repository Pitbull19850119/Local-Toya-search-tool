"""Platten-Werkzeug: listet Laufwerke, formatiert eine gewählte Platte als ext4.
Formatieren nur mit exakter Seriennummer als Bestätigung und nie die System-Platte."""
import json, os, subprocess, threading, time
import waitress
from flask import Flask, request

app = Flask(__name__)
LOG = []


def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    LOG.append(f"$ {' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r


def disks():
    r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,MODEL,SERIAL,TRAN,TYPE,FSTYPE,LABEL,MOUNTPOINTS"],
                       capture_output=True, text=True)
    return [d for d in json.loads(r.stdout)["blockdevices"] if d["type"] == "disk"]


def is_system(d):
    for c in d.get("children") or []:
        if (c.get("label") or "").startswith("hassos") or c.get("label") in ("hassos-data", "hassos-boot"):
            return True
    return False


@app.route("/api/disks")
def api_disks():
    out = []
    for d in disks():
        out.append({"path": d["path"], "size_gb": round(d["size"] / 1e9), "model": d.get("model"),
                    "serial": d.get("serial"), "tran": d.get("tran"), "system": is_system(d),
                    "parts": [{"path": c["path"], "fs": c.get("fstype"), "label": c.get("label"),
                               "size_gb": round(c["size"] / 1e9)} for c in d.get("children") or []]})
    return {"disks": out}


@app.route("/api/format", methods=["POST"])
def api_format():
    data = request.get_json(silent=True) or request.form
    dev, serial, label = data.get("path"), data.get("serial"), data.get("label", "Filme")
    d = next((x for x in disks() if x["path"] == dev), None)
    if not d:
        return {"ok": False, "err": "Gerät nicht gefunden"}, 400
    if is_system(d):
        return {"ok": False, "err": "System-Platte – wird nie formatiert"}, 400
    expect = d.get("serial") or f"{(d.get('model') or '').strip()}|{round(d['size'] / 1e9)}"
    if not serial or serial != expect:
        return {"ok": False, "err": f"Bestätigung stimmt nicht (erwartet Modell|GB) – Abbruch"}, 400
    if dev == "/dev/sda" or (d.get("tran") != "usb"):
        return {"ok": False, "err": "Nur USB-Platten werden formatiert"}, 400
    if d["size"] < 1e12:
        return {"ok": False, "err": "Platte kleiner als 1 TB – Abbruch zur Sicherheit"}, 400
    LOG.clear()
    for c in d.get("children") or []:
        sh(["umount", "-l", c["path"]])
    sh(["wipefs", "-a", dev])
    sh(["parted", "-s", dev, "mklabel", "gpt", "mkpart", "primary", "ext4", "0%", "100%"])
    sh(["partprobe", dev]); time.sleep(3)
    part = dev + ("p1" if dev[-1].isdigit() else "1")
    r = sh(["mkfs.ext4", "-F", "-L", label, "-m", "0", "-T", "largefile", part])
    return {"ok": r.returncode == 0, "part": part, "log": LOG}


COPY = {"state": "idle", "lines": [], "result": None}


def by_label(label):
    for d in disks():
        for c in d.get("children") or []:
            if c.get("label") == label:
                return c["path"], c.get("fstype")
    return None, None


def cp_log(msg):
    COPY["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {msg}")
    del COPY["lines"][:-200]
    print(msg, flush=True)


def tree_stats(root):
    n = b = 0
    for r, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ("$RECYCLE.BIN", "System Volume Information", "lost+found")]
        for f in files:
            try:
                b += os.path.getsize(os.path.join(r, f)); n += 1
            except OSError:
                pass
    return n, b


def copy_job(src_label, dst_label):
    COPY.update(state="läuft", lines=[], result=None)
    src, sfs = by_label(src_label)
    dst, dfs = by_label(dst_label)
    if not src or not dst:
        cp_log(f"FEHLER: Quelle „{src_label}“ oder Ziel „{dst_label}“ nicht gefunden"); COPY["state"] = "fehler"; return
    if dfs != "ext4":
        cp_log("FEHLER: Ziel ist nicht ext4 – Abbruch"); COPY["state"] = "fehler"; return
    os.makedirs("/mnt/quelle", exist_ok=True); os.makedirs("/mnt/ziel", exist_ok=True)
    tries = ([["mount", "-t", "ntfs3", "-o", "ro", src, "/mnt/quelle"],
              ["ntfs-3g", "-o", "ro", src, "/mnt/quelle"]] if sfs == "ntfs" else
             [["mount", "-o", "ro", src, "/mnt/quelle"]])
    for t in tries:
        m = subprocess.run(t, capture_output=True, text=True)
        if m.returncode == 0:
            cp_log(f"Quelle eingebunden mit: {t[0]} {t[2] if t[1] == '-t' else ''}".strip())
            break
    if m.returncode:
        cp_log(f"FEHLER: Quelle nicht einbindbar: {m.stderr.strip()}"); COPY["state"] = "fehler"; return
    m = subprocess.run(["mount", dst, "/mnt/ziel"], capture_output=True, text=True)
    if m.returncode:
        cp_log(f"FEHLER: Ziel nicht einbindbar: {m.stderr.strip()}"); subprocess.run(["umount", "/mnt/quelle"])
        COPY["state"] = "fehler"; return
    qn, qb = tree_stats("/mnt/quelle")
    cp_log(f"Quelle {src} („{src_label}“, nur lesend): {qn} Dateien, {qb/1e9:.0f} GB → Ziel {dst} („{dst_label}“)")
    p = subprocess.Popen(["rsync", "-rltD", "--no-perms", "--no-owner", "--no-group", "--info=progress2",
                          "--exclude=$RECYCLE.BIN", "--exclude=System Volume Information",
                          "/mnt/quelle/", "/mnt/ziel/"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last = 0
    buf = ""
    while True:
        ch = p.stdout.read(1)
        if not ch:
            break
        if ch in "\r\n":
            if buf.strip() and time.time() - last > 60:
                cp_log("Fortschritt: " + " ".join(buf.split()[:4])); last = time.time()
            buf = ""
        else:
            buf += ch
    rc = p.wait()
    zn, zb = tree_stats("/mnt/ziel")
    diff = subprocess.run(["rsync", "-rn", "--size-only", "--out-format=%n", "--exclude=$RECYCLE.BIN",
                           "--exclude=System Volume Information", "/mnt/quelle/", "/mnt/ziel/"],
                          capture_output=True, text=True).stdout.split("\n")
    missing = [x for x in diff if x and not x.endswith("/")]
    ok = rc == 0 and not missing and zn >= qn
    COPY["result"] = {"ok": ok, "rsync": rc, "quelle_dateien": qn, "quelle_gb": round(qb/1e9, 1),
                      "ziel_dateien": zn, "ziel_gb": round(zb/1e9, 1), "fehlend": missing[:50]}
    cp_log(("FERTIG: vollständig – " if ok else "WARNUNG: unvollständig – ") +
           f"Quelle {qn} Dateien/{qb/1e9:.1f} GB, Ziel {zn} Dateien/{zb/1e9:.1f} GB, fehlend {len(missing)}")
    subprocess.run(["sync"]); subprocess.run(["umount", "/mnt/ziel"]); subprocess.run(["umount", "/mnt/quelle"])
    COPY["state"] = "fertig" if ok else "unvollständig"


@app.route("/api/copy", methods=["POST"])
def api_copy():
    data = request.get_json(silent=True) or request.form
    if COPY["state"] == "läuft":
        return {"ok": False, "err": "Kopie läuft bereits"}, 409
    threading.Thread(target=copy_job, args=(data.get("src_label"), data.get("dst_label")), daemon=True).start()
    return {"ok": True}


@app.route("/api/copy_status")
def api_copy_status():
    return COPY


# ---------------------------------------------------------------- Ordner anlegen / sortieren
def mount_label(label, where):
    dev, fs = by_label(label)
    if not dev:
        return None
    os.makedirs(where, exist_ok=True)
    if os.path.ismount(where):
        return dev
    r = subprocess.run(["mount", dev, where], capture_output=True, text=True)
    return dev if r.returncode == 0 else None


@app.route("/api/organize", methods=["POST"])
def api_organize():
    """Alles im Wurzelverzeichnis der Zielplatte nach <ordner>/ verschieben, weitere Ordner anlegen."""
    data = request.get_json(silent=True) or request.form
    label = data.get("label", "Medien")
    into = data.get("into", "Filme & Serien")
    extra = data.get("create", ["Fotos"])
    if COPY["state"] == "läuft":
        return {"ok": False, "err": "Kopie läuft noch"}, 409
    root = "/mnt/org"
    if not mount_label(label, root):
        return {"ok": False, "err": f"„{label}“ nicht gefunden/einbindbar"}, 400
    keep = {into, "lost+found", "_Gelöscht"} | set(extra)
    os.makedirs(os.path.join(root, into), exist_ok=True)
    moved = []
    for name in sorted(os.listdir(root)):
        if name in keep:
            continue
        dst = os.path.join(root, into, name)
        if os.path.exists(dst):
            return {"ok": False, "err": f"„{into}/{name}“ existiert schon – nichts weiter verschoben", "moved": moved}, 409
        os.rename(os.path.join(root, name), dst)  # gleiche Platte: nur umbenennen
        moved.append(name)
    for e in extra:
        os.makedirs(os.path.join(root, e), exist_ok=True)
    top = sorted(os.listdir(root))
    subprocess.run(["sync"]); subprocess.run(["umount", root])
    return {"ok": True, "moved": len(moved), "oben": top}


# ---------------------------------------------------------------- nächtlicher Foto-Abgleich
SYNC = {"state": "idle", "last": None, "lines": []}


def opt():
    try:
        return json.load(open("/data/options.json"))
    except Exception:  # noqa: BLE001
        return {}


def notify(msg, title="Foto-Abgleich 5 TB"):
    svc = opt().get("notify_service")
    if not svc:
        return
    try:
        import requests
        requests.post(f"http://supervisor/core/api/services/notify/{svc}",
                      headers={"Authorization": f"Bearer {os.environ.get('SUPERVISOR_TOKEN')}"},
                      json={"title": title, "message": msg}, timeout=10)
    except Exception:  # noqa: BLE001
        pass


def s_log(msg):
    SYNC["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {msg}")
    del SYNC["lines"][:-100]
    print("SYNC " + msg, flush=True)


HA_BACKUP_ANZAHL = 60  # ca. zwei Monate bei einer Sicherung pro Nacht


def ha_aufraeumen(ordner):
    """Nur im Ordner HA-Backup: die 60 neuesten .tar behalten, ältere entfernen."""
    try:
        t = sorted([f for f in os.listdir(ordner) if f.endswith(".tar")],
                   key=lambda f: os.path.getmtime(os.path.join(ordner, f)), reverse=True)
        for f in t[HA_BACKUP_ANZAHL:]:
            os.remove(os.path.join(ordner, f)); s_log(f"HA-Backup alt entfernt: {f}")
    except Exception as ex:  # noqa: BLE001
        s_log(f"HA-Backup-Aufräumen fehlgeschlagen: {ex}")


def sync_job():
    """Nächtlich: 5-TB-Platte → WD (Fotos, Privat). Nur hinzufügen/aktualisieren, auf der WD wird NIE gelöscht."""
    o = opt()
    SYNC["state"] = "läuft"
    wd, src_root = "/mnt/wdsync", "/mnt/syncquelle"
    day = time.strftime("%Y-%m-%d")
    if SYNC.get("tag") != day:
        SYNC["tag"], SYNC["versuche"] = day, 0
    SYNC["versuche"] += 1
    ok_mount = wd_mount(wd, ro=False)
    if not ok_mount:
        s_log(f"WD nicht erreichbar/Anmeldung fehlgeschlagen ({WDC.get('mount_err','')[:80]}) – Versuch {SYNC['versuche']}/6")
        SYNC["state"] = "warte"
        if SYNC["versuche"] >= 6:
            notify("Sicherung 5 TB → WD: WD heute nicht erreichbar (6 Versuche).", "WD-Sicherung")
            return True
        return False
    if not mount_label(o.get("ziel_name", "Medien"), src_root):
        s_log("5-TB-Platte nicht gefunden"); subprocess.run(["umount", "-l", wd]); SYNC["state"] = "fehler"
        notify("Die 5-TB-Platte wurde nicht gefunden – WD-Sicherung ausgefallen.", "WD-Sicherung")
        return True
    folders = list(o.get("sync_ordner") or ["Fotos", "Privat"])
    # HA-Sicherungen: /backup (nur lesen) → 5 TB/HA-Backup (nur hinzufügen), danach mit nach WD
    try:
        if os.path.isdir("/backup") and os.listdir("/backup"):
            hb = os.path.join(src_root, "HA-Backup"); os.makedirs(hb, exist_ok=True)
            neu = sorted([f for f in os.listdir("/backup") if f.endswith(".tar")],
                         key=lambda f: os.path.getmtime(os.path.join("/backup", f)), reverse=True)[:HA_BACKUP_ANZAHL]
            rb = subprocess.run(["rsync", "-t", "--no-perms", "--no-owner", "--no-group", "--ignore-existing"]
                                + [os.path.join("/backup", f) for f in neu] + [hb + "/"], capture_output=True, text=True)
            ha_aufraeumen(hb)
            s_log(f"HA-Sicherungen → 5 TB/HA-Backup: rsync-Code {rb.returncode}, {len([f for f in os.listdir(hb) if f.endswith('.tar')])} Dateien dort")
            if "HA-Backup" not in folders:
                folders.append("HA-Backup")
    except Exception as ex:  # noqa: BLE001
        s_log(f"HA-Backup-Kopie fehlgeschlagen: {ex}")
    worst, summary = 0, []
    for name in folders:
        src = os.path.join(src_root, name).rstrip("/") + "/"
        if not os.path.isdir(src):
            s_log(f"„{name}“ auf der 5 TB nicht gefunden – übersprungen"); continue
        tgt = os.path.join(wd, name).rstrip("/") + "/"
        os.makedirs(tgt, exist_ok=True)
        s_log(f"Sicherung 5 TB/{name} → WD/{name} (nichts wird gelöscht)")
        beob = {"t": time.time(), "tot": False}
        for runde in range(1, 6):  # bei Stillstand (WD hängt) rsync beenden, WD neu einhängen, weitermachen
            beob["t"], beob["tot"] = time.time(), False
            pr = subprocess.Popen(["rsync", "-rlt", "--no-perms", "--no-owner", "--no-group", "--timeout=180",
                                   "--exclude=_Papierkorb/", "--exclude=_Gelöscht/", "--stats", "--info=progress2", src, tgt],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            def wache(pr=pr, beob=beob):
                while pr.poll() is None:
                    time.sleep(30)
                    if time.time() - beob["t"] > 420 and pr.poll() is None:
                        beob["tot"] = True
                        pr.kill()
                        return
            threading.Thread(target=wache, daemon=True).start()
            lines_out, last_log = [], 0
            for ln in pr.stdout:
                beob["t"] = time.time()
                lines_out.append(ln.rstrip("\n"))
                if "%" in ln and time.time() - last_log > 120:
                    last_log = time.time(); s_log(f"{name}: Fortschritt " + " ".join(ln.split()[:4]))
            err = pr.stderr.read()
            pr.wait()
            if not beob["tot"]:
                break
            s_log(f"{name}: Stillstand erkannt (7 Min ohne Daten) – WD wird neu eingehängt, Runde {runde}/5")
            subprocess.run(["umount", "-l", wd]); time.sleep(20)
            for _ in range(20):
                if wd_mount(wd, ro=False):
                    break
                time.sleep(30)
        r = type("R", (), {"returncode": pr.returncode, "stdout": "\n".join(lines_out), "stderr": err})()
        stats = {k: v for k, v in (l.split(":", 1) for l in r.stdout.splitlines() if ":" in l and "%" not in l)}
        nfiles = stats.get("Number of regular files transferred", "?").strip()
        s_log(f"{name}: rsync-Code {r.returncode}, {nfiles} neu/geändert")
        summary.append(f"{name}: {nfiles} neu")
        if r.returncode not in (0, 24):
            worst = r.returncode
            s_log("Fehler: " + r.stderr.strip()[-300:])
    if not worst and os.path.isdir(os.path.join(wd, "HA-Backup")):
        ha_aufraeumen(os.path.join(wd, "HA-Backup"))
    subprocess.run(["sync"]); subprocess.run(["umount", "-l", src_root]); subprocess.run(["umount", "-l", wd])
    SYNC["last"] = time.strftime("%Y-%m-%d %H:%M")
    if worst:
        SYNC["state"] = "fehler"
        notify(f"Sicherung 5 TB → WD mit Fehler (Code {worst}). " + "; ".join(summary), "WD-Sicherung")
        return SYNC["versuche"] >= 6
    SYNC["state"] = "fertig"
    notify("Sicherung 5 TB → WD fertig. " + "; ".join(summary), "WD-Sicherung")
    return True


def sync_scheduler():
    done_day = None
    while True:
        o = opt()
        now = time.localtime()
        if o.get("sync_aktiv") and now.tm_hour >= int(o.get("sync_uhrzeit", 5)) \
                and done_day != now.tm_yday and COPY["state"] != "läuft":
            try:
                if sync_job():
                    done_day = now.tm_yday
            except Exception as ex:  # noqa: BLE001
                s_log(f"Fehler: {ex}"); done_day = now.tm_yday
        time.sleep(900)


@app.route("/api/sync_now", methods=["POST"])
def api_sync_now():
    if SYNC["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    threading.Thread(target=sync_job, daemon=True).start()
    return {"ok": True}


@app.route("/api/sync_status")
def api_sync_status():
    return SYNC


JELLYFIN_HOOK = """#!/bin/bash
# Von Platten-Werkzeug angelegt: 5-TB-Platte „Medien“ unter dem alten Pfad bereitstellen,
# damit Bibliotheken und Gesehen-Status unverändert bleiben.
SRC="/mnt/Medien/Filme & Serien"
if [ -d "$SRC" ]; then
  mkdir -p /mnt/Portable-2
  mountpoint -q /mnt/Portable-2 || mount --bind "$SRC" /mnt/Portable-2 && echo "Medien/Filme & Serien -> /mnt/Portable-2 eingebunden"
else
  echo "WARNUNG: $SRC nicht gefunden (localdisks: Medien gesetzt?)"
fi
"""


@app.route("/api/jellyfin_hook", methods=["POST"])
def api_jellyfin_hook():
    base = "/addon_configs"
    cands = [d for d in os.listdir(base) if d.endswith("_jellyfin")] if os.path.isdir(base) else []
    if not cands:
        return {"ok": False, "err": f"Jellyfin-Konfigordner nicht gefunden: {os.listdir(base) if os.path.isdir(base) else 'kein /addon_configs'}"}, 400
    path = os.path.join(base, cands[0], "jellyfin.sh")
    if os.path.exists(path):
        os.rename(path, path + ".bak")
    with open(path, "w") as f:
        f.write(JELLYFIN_HOOK)
    os.chmod(path, 0o755)
    return {"ok": True, "path": path}


# ---------------------------------------------------------------- WD-Ordner auflisten / kopieren
WDC = {"state": "idle", "lines": [], "result": None, "stop": False}


def wd_mount(where="/mnt/wdlist", ro=True):
    o = opt()
    os.makedirs(where, exist_ok=True)
    if os.path.ismount(where):
        return True
    cred = "/tmp/wdcred2"
    with open(cred, "w") as f:
        f.write(f"username={o.get('wd_user','')}\npassword={o.get('wd_password','')}\n")
    os.chmod(cred, 0o600)
    try:
        for v in ("3.0", "2.1", "2.0"):
            r = subprocess.run(["mount", "-t", "cifs", o.get("wd_share"), where, "-o",
                                f"credentials={cred},vers={v},{'ro,' if ro else ''}iocharset=utf8,soft,echo_interval=10"],
                               capture_output=True, text=True, timeout=90)
            if r.returncode == 0:
                return True
            WDC["mount_err"] = f"vers={v}: {r.stderr.strip() or r.stdout.strip()}"
    finally:
        os.remove(cred)
    return False


@app.route("/api/wd_list")
def api_wd_list():
    """Ordner der WD-Freigabe (2 Ebenen) mit Größe – Fotos/ wird nur gezählt, nicht vermessen."""
    root = "/mnt/wdlist"
    if not wd_mount(root):
        return {"ok": False, "err": "WD nicht einbindbar", "detail": WDC.get("mount_err"), "share": opt().get("wd_share"), "user_set": bool(opt().get("wd_user"))}, 400
    out = []
    for top in sorted(os.listdir(root)):
        full = os.path.join(root, top)
        if not os.path.isdir(full) or top.startswith("."):
            continue
        entry = {"name": top, "subs": []}
        try:
            subs = sorted(x for x in os.listdir(full) if not x.startswith("."))
        except OSError:
            subs = []
        entry["anzahl"] = len(subs)
        if top.lower() not in ("fotos",):
            r = subprocess.run(["du", "-B1G", "--max-depth=1", full], capture_output=True, text=True, timeout=900)
            for line in r.stdout.splitlines():
                gb, path = line.split("\t", 1)
                name = os.path.relpath(path, full)
                if name == ".":
                    entry["gb"] = int(gb)
                else:
                    entry["subs"].append({"name": name, "gb": int(gb)})
        else:
            entry["subs"] = [{"name": x} for x in subs[:50]]
        out.append(entry)
    return {"ok": True, "ordner": out}



SKIPF = "/data/wd_defekt.json"


def wd_copy_safe(src, dst, src_root, lg):
    """Merge-Kopie Datei für Datei: Hängt die WD bei einer Datei (kein Fortschritt > 180 s), wird sie
    übersprungen, notiert und nach dem WD-Neustart mit der nächsten weitergemacht."""
    try:
        bad = json.load(open(SKIPF))
    except Exception:
        bad = []
    miss = subprocess.run(["rsync", "-rn", "--ignore-existing", "--out-format=%n", src, dst],
                          capture_output=True, text=True).stdout.split("\n")
    miss = [x for x in miss if x and not x.endswith("/") and x not in bad]
    lg(f"{len(miss)} Dateien zu kopieren ({len(bad)} bekannte defekte werden übersprungen)")
    WDC["defekt"] = bad
    t0, n = time.time(), 0
    for rel in miss:
        if WDC["stop"]:
            return 0, True
        sp, dp = os.path.join(src, rel), os.path.join(dst, rel)
        tmp = dp + ".wdtmp"
        os.makedirs(os.path.dirname(dp), exist_ok=True)
        p = subprocess.Popen(["rsync", "-lt", "--no-perms", "--no-owner", "--no-group", sp, tmp],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        last_sz, last_ch = -1, time.time()
        hung = False
        while p.poll() is None:
            time.sleep(5)
            try:
                sz = os.path.getsize(tmp)
            except OSError:
                sz = 0
            if sz != last_sz:
                last_sz, last_ch = sz, time.time()
            elif time.time() - last_ch > 180:
                hung = True
                p.kill()
                break
        if hung or p.returncode not in (0, None):
            if hung:
                lg(f"HÄNGT/ABGESTÜRZT: {rel} – übersprungen")
            else:
                lg(f"FEHLER ({p.returncode}): {rel} – übersprungen")
            bad.append(rel); WDC["defekt"] = bad
            json.dump(bad, open(SKIPF, "w"), ensure_ascii=False, indent=1)
            try:
                os.remove(tmp)
            except OSError:
                pass
            if hung:
                subprocess.run(["umount", "-l", src_root])
                ok = False
                for _ in range(60):
                    time.sleep(30)
                    if wd_mount(src_root):
                        ok = True; break
                if not ok:
                    lg("WD kommt nicht wieder – Abbruch (beim nächsten Start geht es weiter)")
                    return 1, True
                lg("WD wieder eingebunden – weiter")
            continue
        os.replace(tmp, dp)
        n += 1
        if time.time() - t0 > 120 * (WDC.get("_k", 0) + 1):
            WDC["_k"] = WDC.get("_k", 0) + 1
            lg(f"Fortschritt: {n}/{len(miss)} Dateien")
    return 0, False


def wd_copy_job(folders, dest_sub, stop_hour, merge=False):
    WDC.update(state="läuft", lines=[], result=None, stop=False, mount_err="")
    def lg(m):
        WDC["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {m}"); del WDC["lines"][:-200]; print("WDCOPY " + m, flush=True)
    src_root, dst_root = "/mnt/wdcopy", "/mnt/wdziel"
    if not wd_mount(src_root):
        lg("FEHLER: WD nicht einbindbar"); WDC["state"] = "fehler"; return
    if not mount_label(opt().get("ziel_name", "Medien"), dst_root):
        lg("FEHLER: Zielplatte nicht gefunden"); WDC["state"] = "fehler"; return
    results = []
    for f in folders:
        src = os.path.join(src_root, f).rstrip("/") + "/"
        dst = (os.path.join(dst_root, dest_sub) if merge else
               os.path.join(dst_root, dest_sub, os.path.basename(f.rstrip("/")))) + "/"
        if not os.path.isdir(src):
            lg(f"übersprungen (nicht gefunden): {f}"); continue
        os.makedirs(dst, exist_ok=True)
        lg(f"Kopiere „{f}“ → {dest_sub}/{os.path.basename(f.rstrip('/'))}")
        if merge:
            # nichts Vorhandenes überschreiben: gleichnamige Dateien mit anderer Größe nur melden
            conf = subprocess.run(["rsync", "-rn", "--size-only", "--existing", "--out-format=%n", src, dst],
                                  capture_output=True, text=True).stdout.split("\n")
            conf = [x for x in conf if x and not x.endswith("/")]
            WDC["konflikte"] = conf[:200]
            lg(f"{len(conf)} gleichnamige Dateien mit anderer Größe – werden NICHT überschrieben (Liste in konflikte)")
        if merge:
            rc, stopped = wd_copy_safe(src, dst, src_root, lg)
            if stopped:
                lg("PAUSIERT/ABGEBROCHEN – beim nächsten Start geht es nahtlos weiter"); WDC["state"] = "pausiert"; break
            diff = subprocess.run(["rsync", "-rn", "--size-only", "--out-format=%n", "--ignore-existing", src, dst], capture_output=True, text=True).stdout.split("\n")
            missing = [x for x in diff if x and not x.endswith("/")]
            results.append({"ordner": f, "rsync": rc, "fehlend": len(missing), "defekt": len(WDC.get("defekt", []))})
            lg(f"„{f}“ fertig: fehlend {len(missing)}, davon nicht lesbar {len(WDC.get('defekt', []))} (Liste in defekt)")
            continue
        p = subprocess.Popen(["rsync", "-rlt", "--no-perms", "--no-owner", "--no-group", "--partial",
                              "--info=progress2"] + (["--ignore-existing"] if merge else []) + [src, dst], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        last, buf, stopped = 0, "", False
        while True:
            ch = p.stdout.read(1)
            if not ch:
                break
            if ch in "\r\n":
                if buf.strip() and time.time() - last > 120:
                    lg("Fortschritt: " + " ".join(buf.split()[:4])); last = time.time()
                buf = ""
                h = time.localtime().tm_hour
                if WDC["stop"] or (stop_hour is not None and h >= stop_hour):
                    p.terminate(); stopped = True; break
            else:
                buf += ch
        rc = p.wait()
        if stopped:
            lg(f"PAUSIERT ({'Stopp angefordert' if WDC['stop'] else f'ab {stop_hour} Uhr für das Foto-Backup'}) – beim nächsten Start geht es nahtlos weiter")
            WDC["state"] = "pausiert"; break
        diff = subprocess.run(["rsync", "-rn", "--size-only", "--out-format=%n"] + (["--ignore-existing"] if merge else []) + [src, dst], capture_output=True, text=True).stdout.split("\n")
        missing = [x for x in diff if x and not x.endswith("/")]
        results.append({"ordner": f, "rsync": rc, "fehlend": len(missing)})
        lg(f"„{f}“ fertig: rsync-Code {rc}, fehlend {len(missing)}")
    WDC["result"] = results
    if WDC["state"] == "läuft":
        WDC["state"] = "fertig"
    subprocess.run(["sync"]); subprocess.run(["umount", dst_root]); subprocess.run(["umount", src_root])


@app.route("/api/wd_copy", methods=["POST"])
def api_wd_copy():
    data = request.get_json(silent=True) or {}
    if WDC["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    folders = data.get("folders") or []
    if not folders:
        return {"ok": False, "err": "keine Ordner angegeben"}, 400
    threading.Thread(target=wd_copy_job, args=(folders, data.get("dest_sub", "Filme & Serien"),
                     data.get("stop_hour", 23), bool(data.get("merge"))), daemon=True).start()
    return {"ok": True}


@app.route("/api/wd_copy_stop", methods=["POST"])
def api_wd_copy_stop():
    WDC["stop"] = True
    return {"ok": True}


@app.route("/api/wd_copy_status")
def api_wd_copy_status():
    return WDC


VER = {"state": "idle", "lines": [], "result": None}
IMG = (".jpg", ".jpeg", ".png", ".nfo", ".xml", ".srt", ".txt")


def wd_verify_job(folder, dest_sub):
    """Nur lesen: Prüfsummen-Vergleich WD-Ordner gegen Zielplatte (rsync -c, trocken). Löscht/schreibt nichts."""
    VER.update(state="läuft", lines=[], result=None)
    def lg(m):
        VER["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {m}"); del VER["lines"][:-200]; print("WDVERIFY " + m, flush=True)
    src_root, dst_root = "/mnt/wdver", "/mnt/wdverziel"
    if not wd_mount(src_root):
        lg("FEHLER: WD nicht einbindbar"); VER["state"] = "fehler"; return
    if not mount_label(opt().get("ziel_name", "Medien"), dst_root):
        lg("FEHLER: Zielplatte nicht gefunden"); VER["state"] = "fehler"; return
    src = os.path.join(src_root, folder).rstrip("/") + "/"
    dst = os.path.join(dst_root, dest_sub).rstrip("/") + "/"
    lg(f"Prüfsummen-Vergleich „{folder}“ gegen {dest_sub} (nur lesen) …")
    p = subprocess.Popen(["rsync", "-rnc", "--itemize-changes", "--out-format=%i %n", src, dst],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = p.communicate()
    film_diff, img_diff, missing_film, missing_img = [], [], [], []
    for line in out.split("\n"):
        if not line.startswith(">f"):
            continue
        flags, name = line.split(" ", 1)
        is_img = name.lower().endswith(IMG)
        new_file = flags[2:].startswith("+++")
        (missing_img if (new_file and is_img) else missing_film if new_file else
         img_diff if is_img else film_diff).append(name)
    VER["result"] = {"rsync": p.returncode, "fehler": err.strip()[:500],
                     "film_fehlt": missing_film[:200], "film_unterschiedlich": film_diff[:200],
                     "bild_fehlt": missing_img[:200], "bild_unterschiedlich": img_diff[:200],
                     "anzahl": {"film_fehlt": len(missing_film), "film_unterschiedlich": len(film_diff),
                                "bild_fehlt": len(missing_img), "bild_unterschiedlich": len(img_diff)}}
    VER["state"] = "fertig"
    lg(f"FERTIG: rsync {p.returncode}; Filme fehlen {len(missing_film)}, Filme abweichend {len(film_diff)}, "
       f"Nebendateien fehlen {len(missing_img)}, abweichend {len(img_diff)}")
    subprocess.run(["umount", dst_root]); subprocess.run(["umount", src_root])


@app.route("/api/wd_verify", methods=["POST"])
def api_wd_verify():
    data = request.get_json(silent=True) or {}
    if VER["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    threading.Thread(target=wd_verify_job, args=(data.get("folder", "Filme & Serien"),
                     data.get("dest_sub", "Filme & Serien")), daemon=True).start()
    return {"ok": True}


@app.route("/api/wd_verify_status")
def api_wd_verify_status():
    return VER



BILD_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tbn")
ART = ("poster", "backdrop", "landscape", "logo", "folder", "thumb", "banner", "clearart",
       "fanart", "disc", "cover", "season", "clearlogo", "art", "keyart", "screenshot")


def _artwork(name):
    n = name.lower()
    stem = os.path.splitext(n)[0]
    return any(k in stem for k in ART)


@app.route("/api/bilder_loeschen", methods=["POST"])
def api_bilder_loeschen():
    """Bilder (Cover, Poster, Logos ...) im Ordner Filme & Serien der Zielplatte. dry=true zaehlt nur."""
    data = request.get_json(silent=True) or {}
    dry = data.get("dry", True)
    sub = data.get("ordner", "Filme & Serien")
    root = "/mnt/bildpruef"
    if not mount_label(opt().get("ziel_name", "Medien"), root):
        return {"ok": False, "err": "Zielplatte nicht gefunden"}, 500
    base = os.path.join(root, sub)
    n = size = 0
    andere, per = [], {}
    for d, dirs, files in os.walk(base):
        for f in files:
            if not f.lower().endswith(BILD_EXT):
                continue
            p = os.path.join(d, f)
            if not _artwork(f) and not data.get("alle"):
                andere.append(os.path.relpath(p, base)); continue
            try:
                sz = os.path.getsize(p)
                if not dry:
                    os.remove(p)
                n += 1; size += sz
                top = os.path.relpath(d, base).split(os.sep)[0]
                per[top] = per.get(top, 0) + 1
            except OSError as ex:
                andere.append(f"{os.path.relpath(p, base)} ({ex})")
    leer = 0
    if not dry and data.get("alle"):
        for d, dirs, files in os.walk(base, topdown=False):
            if d != base and os.path.basename(d).endswith(".trickplay") or (d != base and os.path.basename(d).startswith("320 - ")):
                try:
                    os.rmdir(d); leer += 1
                except OSError:
                    pass
    if not dry:
        subprocess.run(["sync"])
    subprocess.run(["umount", root])
    return {"ok": True, "dry": dry, "leere_trickplay_ordner_entfernt": leer, "dateien": n, "mb": round(size / 1e6, 1), "pro_ordner": per,
            "uebersprungen_kein_cover_name": andere[:100], "anzahl_uebersprungen": len(andere)}


@app.route("/api/jf_keine_bilder", methods=["POST"])
def api_jf_keine_bilder():
    """Jellyfin: Bibliotheks-Optionen so setzen, dass keine Bilder/NFO in Medienordner geschrieben werden."""
    import glob, re, shutil
    data = request.get_json(silent=True) or {}
    dry = data.get("dry", True)
    out = []
    for p in glob.glob("/addon_configs/db21ed7f_jellyfin/**/options.xml", recursive=True):
        t = open(p, encoding="utf-8").read()
        if "<LibraryOptions" not in t:
            continue
        new = re.sub(r"<SaveLocalMetadata>\s*true\s*</SaveLocalMetadata>", "<SaveLocalMetadata>false</SaveLocalMetadata>", t)
        new = re.sub(r"<MetadataSavers>.*?</MetadataSavers>", "<MetadataSavers />", new, flags=re.S)
        out.append({"datei": p, "aenderung": new != t, "save_vorher": re.findall(r"<SaveLocalMetadata>(.*?)</SaveLocalMetadata>", t)})
        if new != t and not dry:
            shutil.copy(p, p + ".bak")
            open(p, "w", encoding="utf-8").write(new)
    ls = []
    for d, dirs, files in os.walk("/addon_configs/db21ed7f_jellyfin"):
        if d.count("/") > 5:
            dirs[:] = []; continue
        ls.append(d + " :: " + ",".join(sorted(files))[:150])
    return {"ok": True, "dry": dry, "dateien": out, "verzeichnis": ls[:60]}


@app.route("/api/wd_loeschen", methods=["POST"])
def api_wd_loeschen():
    """Loescht den Inhalt von WD/<ordner> NUR wenn jede Datei (ausser Bilder) mit gleicher Groesse auf der Zielplatte liegt.
    Body: {"ordner": "Filme & Serien", "dest_sub": "Filme & Serien", "dry": true|false}"""
    import shutil
    data = request.get_json(silent=True) or {}
    ordner = data.get("ordner", "Filme & Serien")
    dest_sub = data.get("dest_sub", ordner)
    dry = data.get("dry", True)
    if not ordner or ordner.strip("/") in ("", ".", ".."):
        return {"ok": False, "err": "ungueltiger Ordner"}, 400
    src_root, dst_root = "/mnt/wdloesch", "/mnt/wdloeschziel"
    if not wd_mount(src_root, ro=False):
        return {"ok": False, "err": "WD nicht einbindbar"}, 500
    if not mount_label(opt().get("ziel_name", "Medien"), dst_root):
        return {"ok": False, "err": "Zielplatte nicht gefunden"}, 500
    src = os.path.join(src_root, ordner).rstrip("/") + "/"
    dst = os.path.join(dst_root, dest_sub).rstrip("/") + "/"
    if not os.path.isdir(src):
        return {"ok": False, "err": "WD-Ordner nicht gefunden"}, 404
    ex = []
    for e in BILD_EXT:
        ex += ["--exclude", "*" + e]
    ex += ["--exclude", "*.trickplay/"]
    r = subprocess.run(["rsync", "-rn", "--size-only", "--out-format=%i %n"] + ex + [src, dst], capture_output=True, text=True)
    fehlt = [l for l in r.stdout.split("\n") if l.startswith(">f")]
    if fehlt and r.returncode == 0:
        # evtl. verschoben: Name+Groesse irgendwo auf der Zielplatte suchen
        idx = set()
        for dp, _, fs in os.walk(dst_root):
            for f in fs:
                try:
                    idx.add((f, os.path.getsize(os.path.join(dp, f))))
                except OSError:
                    pass
        rest = []
        for l in fehlt:
            rel = l[l.index(" ") + 1:]
            try:
                sz = os.path.getsize(os.path.join(src, rel))
            except OSError:
                rest.append(l); continue
            if (os.path.basename(rel), sz) not in idx:
                rest.append(l)
        fehlt = rest
    if r.returncode != 0 or fehlt:
        return {"ok": False, "err": "Abbruch: Dateien fehlen/abweichend auf der Zielplatte", "rsync": r.returncode,
                "anzahl": len(fehlt), "beispiele": fehlt[:30], "stderr": r.stderr[:300]}, 409
    eintraege = sorted(os.listdir(src))
    n_files = sum(len(f) for _, _, f in os.walk(src))
    if dry:
        subprocess.run(["umount", dst_root]); subprocess.run(["umount", src_root])
        return {"ok": True, "dry": True, "wuerde_loeschen": eintraege, "dateien": n_files}
    geloescht, fehler = [], []
    for name in eintraege:
        p = os.path.join(src, name)
        try:
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
            geloescht.append(name)
        except OSError as ex2:
            fehler.append(f"{name}: {ex2}")
    subprocess.run(["sync"]); subprocess.run(["umount", dst_root]); subprocess.run(["umount", src_root])
    return {"ok": not fehler, "dry": False, "geloescht": geloescht, "fehler": fehler, "dateien_vorher": n_files}



# ---------------------------------------------------------------- HA-Backups auf die 5 TB
HAB = {"state": "idle", "last": None, "info": ""}


def hab_job():
    import glob, shutil
    HAB["state"] = "läuft"
    dst = "/mnt/habackup"
    if not mount_label(opt().get("ziel_name", "Medien"), dst):
        HAB.update(state="fehler", info="Zielplatte nicht gefunden"); return False
    try:
        zielordner = os.path.join(dst, "HA-Backups")
        os.makedirs(zielordner, exist_ok=True)
        neu = 0
        for f in sorted(glob.glob("/backup/*.tar")):
            z = os.path.join(zielordner, os.path.basename(f))
            if not os.path.exists(z) or os.path.getsize(z) != os.path.getsize(f):
                shutil.copy2(f, z + ".part"); os.replace(z + ".part", z); neu += 1
        alle = sorted(glob.glob(os.path.join(zielordner, "*.tar")), key=os.path.getmtime)
        for old in alle[:-12]:
            os.remove(old)
        subprocess.run(["sync"])
        HAB.update(state="fertig", last=time.strftime("%Y-%m-%d %H:%M"), info=f"{neu} neu, {min(len(alle),12)} gespeichert")
        return True
    except Exception as ex:  # noqa: BLE001
        HAB.update(state="fehler", info=str(ex)); return False
    finally:
        subprocess.run(["umount", dst])


def hab_scheduler():
    done_day = None
    while True:
        now = time.localtime()
        if now.tm_hour >= 9 and done_day != now.tm_yday and opt().get("ha_backup_kopie", True):
            if hab_job():
                done_day = now.tm_yday
        time.sleep(900)


@app.route("/api/ha_backup_now", methods=["POST"])
def api_ha_backup_now():
    if HAB["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    threading.Thread(target=hab_job, daemon=True).start()
    return {"ok": True}


@app.route("/api/ha_backup_status")
def api_ha_backup_status():
    return HAB



RESTORE = {"state": "idle", "lines": [], "result": None}


def wd_restore_job(ordner, src_sub):
    RESTORE.update(state="läuft", lines=[], result=None)
    def lg(m):
        RESTORE["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {m}"); del RESTORE["lines"][:-100]
    wd_root, ziel = "/mnt/wdrestore", "/mnt/wdrestoreziel"
    if not wd_mount(wd_root, ro=False):
        lg("FEHLER: WD nicht einbindbar"); RESTORE["state"] = "fehler"; return
    if not mount_label(opt().get("ziel_name", "Medien"), ziel):
        lg("FEHLER: Zielplatte nicht gefunden"); RESTORE["state"] = "fehler"; return
    src = os.path.join(ziel, src_sub).rstrip("/") + "/"
    dst = os.path.join(wd_root, ordner).rstrip("/") + "/"
    os.makedirs(dst, exist_ok=True)
    lg(f"Stelle {src_sub} -> WD/{ordner} wieder her (nichts wird ueberschrieben)")
    rc = subprocess.run(["rsync", "-rlt", "--no-perms", "--no-owner", "--no-group", "--ignore-existing", src, dst]).returncode
    diff = subprocess.run(["rsync", "-rn", "--size-only", "--ignore-existing", "--out-format=%n", src, dst], capture_output=True, text=True).stdout.split("\n")
    missing = [x for x in diff if x and not x.endswith("/")]
    RESTORE["result"] = {"rsync": rc, "fehlend": len(missing)}
    lg(f"fertig: rsync {rc}, fehlend {len(missing)}")
    RESTORE["state"] = "fertig"
    subprocess.run(["sync"]); subprocess.run(["umount", ziel]); subprocess.run(["umount", wd_root])


@app.route("/api/wd_restore", methods=["POST"])
def api_wd_restore():
    data = request.get_json(silent=True) or {}
    if RESTORE["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    threading.Thread(target=wd_restore_job, args=(data.get("ordner", "Privat"), data.get("src_sub", "WD-Kopie/Privat")), daemon=True).start()
    return {"ok": True}


@app.route("/api/wd_restore_status")
def api_wd_restore_status():
    return RESTORE


SMBST = {"state": "aus", "info": ""}
SMB_MNT = "/mnt/smbmedien"


def smb_server():
    """Gibt die Zielplatte (5 TB) per SMB im Heimnetz frei (lesen + schreiben, nur mit Login)."""
    o = opt()
    user, pw = (o.get("smb_user") or "").strip(), o.get("smb_password") or ""
    if not o.get("smb_aktiv") or not user or not pw:
        SMBST["state"] = "aus"; return
    while True:
        dev = mount_label(o.get("ziel_name", "Medien"), SMB_MNT)
        if dev:
            break
        SMBST.update(state="warte", info="Zielplatte nicht gefunden"); time.sleep(60)
    subprocess.run(["useradd", "-M", "-s", "/usr/sbin/nologin", user], capture_output=True)
    subprocess.run(["smbpasswd", "-a", "-s", user], input=f"{pw}\n{pw}\n", text=True, capture_output=True)
    conf = (
        "[global]\n workgroup = WORKGROUP\n server role = standalone server\n map to guest = never\n"
        " disable netbios = yes\n smb ports = 445\n server min protocol = SMB2\n"
        " load printers = no\n printcap name = /dev/null\n disable spoolss = yes\n log file = /tmp/smb.log\n"
        "\n[Medien]\n path = " + SMB_MNT + "\n read only = no\n valid users = " + user + "\n"
        " force user = root\n create mask = 0664\n directory mask = 0775\n"
        "\n[TimeMachine]\n path = " + SMB_MNT + "/TimeMachine\n read only = no\n valid users = " + user + "\n"
        " force user = root\n vfs objects = catia fruit streams_xattr\n fruit:time_machine = yes\n"
        " fruit:time_machine_max_size = 1T\n fruit:metadata = stream\n fruit:model = MacSamba\n"
        " create mask = 0600\n directory mask = 0700\n"
    )
    os.makedirs(SMB_MNT + "/TimeMachine", exist_ok=True)
    open("/etc/samba/smb.conf", "w").write(conf)
    SMBST.update(state="läuft", info="smb://<IP>/Medien")
    print("SMB Freigabe Medien gestartet", flush=True)
    while True:
        subprocess.run(["smbd", "--foreground", "--no-process-group", "-s", "/etc/samba/smb.conf"])
        SMBST.update(state="neustart", info="smbd beendet"); time.sleep(10)


@app.route("/api/smb_status")
def api_smb_status():
    return SMBST


@app.route("/")
def index():
    return "<pre>" + json.dumps(api_disks(), indent=2) + "</pre>"


import foto_server
# ---------------------------------------------------------------- Fotos-Vergleich WD (alt) gegen 5 TB (nur lesen)
FV = {"state": "idle", "lines": [], "result": None}
FV_SKIP_DIRS = {"_papierkorb", "_gelöscht", ".fotocache", "@eadir", "$recycle.bin", "system volume information"}


def _norm(name):
    import unicodedata, re
    stem, ext = os.path.splitext(name)
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", stem), ext.lower().lstrip(".")


def _fv_walk(root, skip_top=()):
    """Liefert (relpfad, größe) aller Dateien; überspringt Punkt-Dateien und Papierkörbe."""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = list(os.scandir(d))
        except OSError:
            continue
        for e in it:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name.lower() not in FV_SKIP_DIRS and not (d == root and e.name.lower() in skip_top):
                        stack.append(e.path)
                elif e.is_file(follow_symlinks=False):
                    yield os.path.relpath(e.path, root), e.stat().st_size
            except OSError:
                continue


def fv_job():
    FV.update(state="läuft", lines=[], result=None)

    def lg(m):
        FV["lines"].append(f"{time.strftime('%d.%m. %H:%M:%S')}  {m}"); del FV["lines"][:-100]; print("FOTOVERGLEICH " + m, flush=True)
    wd_root, z_root = "/mnt/wdfv", "/mnt/zielfv"
    if not wd_mount(wd_root):
        lg("FEHLER: WD nicht einbindbar"); FV["state"] = "fehler"; return
    if not mount_label(opt().get("ziel_name", "Medien"), z_root):
        lg("FEHLER: 5-TB-Platte nicht gefunden"); FV["state"] = "fehler"; return
    # WD-Ordner -> gleichnamiger Ordner auf der 5 TB. Fotos: ohne WD/Fotos/iCloud (das ist der neue iCloud-Download),
    # verglichen wird der alte, von Hand angelegte Bestand.
    areas = [("Fotos", "Fotos", ("icloud",)), ("Privat", "Privat", ()), ("Filme & Serien", "Filme & Serien", ())]
    groups, tot = {}, {"dateien": 0, "gleich": 0, "nur_groesse": 0, "fehlt": 0}
    for wd_sub, z_sub, skip in areas:
        wr, zr = os.path.join(wd_root, wd_sub), os.path.join(z_root, z_sub)
        if not os.path.isdir(wr):
            lg(f"„{wd_sub}“ gibt es auf der WD nicht – übersprungen."); continue
        lg(f"„{wd_sub}“: lese 5 TB …")
        idx, zn = {}, 0
        for rel, size in _fv_walk(zr):
            n, ext = _norm(os.path.basename(rel))
            idx.setdefault(size, {}).setdefault(ext, []).append(n); zn += 1
        lg(f"„{wd_sub}“: 5 TB hat {zn} Dateien. Lese WD und vergleiche …")
        wn = 0
        for rel, size in _fv_walk(wr, skip):
            parts = rel.split(os.sep)
            g = wd_sub + "/" + (parts[0] if len(parts) > 1 else "(lose Dateien)")
            n, ext = _norm(parts[-1])
            cand = idx.get(size, {}).get(ext, [])
            kind = "gleich" if n in cand else ("nur_groesse" if cand else "fehlt")
            e = groups.setdefault(g, {"dateien": 0, "bytes": 0, "gleich": 0, "nur_groesse": 0, "fehlt": 0, "fehlt_liste": []})
            e["dateien"] += 1; e["bytes"] += size; e[kind] += 1
            tot["dateien"] += 1; tot[kind] += 1
            if kind == "fehlt" and len(e["fehlt_liste"]) < 15:
                e["fehlt_liste"].append(f"{parts[-1]} ({size} B)")
            wn += 1
            if wn % 20000 == 0:
                lg(f"„{wd_sub}“: {wn} WD-Dateien verglichen …")
    unvoll = sorted(g for g, e in groups.items() if e["fehlt"])
    FV["result"] = {"summe": tot, "ordner_mit_luecken": unvoll,
                    "urteil": ("ALLES VORHANDEN: jede Datei der WD (Fotos alt, Privat, Filme & Serien) liegt auf der 5 TB."
                               if not tot["fehlt"] else f"{tot['fehlt']} Dateien der WD fehlen auf der 5 TB in {len(unvoll)} Ordnern."),
                    "ordner": dict(sorted(groups.items()))}
    try:
        json.dump(FV["result"], open("/data/fotos_vergleich.json", "w"), ensure_ascii=False, indent=1)
    except OSError:
        pass
    FV["state"] = "fertig"
    lg(f"FERTIG: {tot['dateien']} WD-Dateien: {tot['gleich']} gleich, {tot['nur_groesse']} nur Größe, {tot['fehlt']} fehlen.")
    subprocess.run(["umount", z_root]); subprocess.run(["umount", wd_root])


@app.route("/api/fotos_vergleich", methods=["POST"])
def api_fotos_vergleich():
    if FV["state"] == "läuft":
        return {"ok": False, "err": "läuft bereits"}, 409
    threading.Thread(target=fv_job, daemon=True).start()
    return {"ok": True}


@app.route("/api/fotos_vergleich_status")
def api_fotos_vergleich_status():
    r = FV.get("result") or {}
    return {"state": FV["state"], "lines": FV["lines"][-8:], "summe": r.get("summe"), "urteil": r.get("urteil"),
            "ordner_mit_luecken": r.get("ordner_mit_luecken"),
            "details": {g: e for g, e in (r.get("ordner") or {}).items() if e["fehlt"]} if r else None}


foto_server.init(app, opt, mount_label, wd_mount)
threading.Thread(target=sync_scheduler, daemon=True).start()
threading.Thread(target=hab_scheduler, daemon=True).start()
threading.Thread(target=smb_server, daemon=True).start()
waitress.serve(app, host="0.0.0.0", port=8120, threads=16)
