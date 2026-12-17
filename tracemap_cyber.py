#!/usr/bin/env python3
# TraceMap CYBER - Licensed under MIT
# Project code: 919
"""
TraceMap CYBER - Peta trafik jaringan LIVE (Tkinter / X11, tema cyan ala cyber)

SUMBER DATA (--source): auto | psutil | proc | adb | rethink (--rethink FILE)
IP lokal/privat DISEMBUNYIKAN secara default (bisa ditampilkan di tab SETELAN, hanya di daftar).

PETA   : roda mouse = zoom ke kursor | seret = geser | dobel klik = zoom x2
         tombol + - R di pojok kanan atas | keyboard: + - 0 dan panah
PANEL  : tepi cyan antara peta dan panel BISA DIGESER untuk melebarkan/menyempitkan
PANEL  : ikon di kanan atas membuka panel mengambang (gaya zoom.earth), satu per satu:
         KONEKSI | IP | FILTER | TEMA | WARNA TRAFIK | SETELAN   (Tab = buka/tutup, Esc = tutup)
SETELAN: disimpan otomatis ke JSON (default ~/.config/tracemap/settings.json, ganti: --config FILE)
         tema bisa dikustomisasi; warna trafik: hijau (baru) -> cyan (lama) -> merah (mulai mati)
PENCARIAN (kotak atas), bisa digabung dengan spasi:
         app:chrome  country:ID  city:jakarta  isp:google  as:15169  host:amazon
         ip:142.250  port:443  proto:udp  ver:6  flag:hosting|proxy|mobile
         awali dengan - atau ! untuk menolak, contoh:  -app:chrome  !country:US
Tombol : Spasi = jeda | Tab = sembunyikan/tampilkan panel | F11 | Esc

TERMUX:
  pkg install x11-repo && pkg install python python-tkinter termux-x11-nightly
  termux-x11 :0 &  ;  export DISPLAY=:0  ;  buka aplikasi Termux:X11
  python tracemap_cyber.py --panel 330
  # /proc diblokir Android -> adb wireless ke HP sendiri:
  pkg install android-tools ; adb pair localhost:PORT ; adb connect localhost:PORT
  python tracemap_cyber.py --source adb
  # atau replay log RethinkDNS:
  python tracemap_cyber.py --rethink log.csv

Privasi: tanpa --mmdb, IP tujuan dikirim ke ip-api.com untuk geolokasi.
"""
import argparse
import collections
import colorsys
import csv
import hashlib
import ipaddress
import json
import math
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

try:
    import psutil
except ImportError:
    psutil = None
try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk
except ImportError:
    tk = None
    ttk = None
try:
    from tkinter import colorchooser
except ImportError:
    colorchooser = None

# ---------------------------------------------------------------- konfigurasi
ACCENTS = {"Cyan": (0, 238, 255), "Matrix": (57, 255, 120),
           "Magenta": (255, 64, 200), "Amber": (255, 176, 32)}
DEFAULT_BG = (5, 9, 16)
DEFAULT_CUSTOM = {"acc": ACCENTS["Cyan"], "bg": DEFAULT_BG, "text": None, "land": None, "edge": None}
# (kunci, label, opsional -> None = otomatis diturunkan dari aksen/latar)
THEME_KEYS = (("acc", "Aksen", False), ("bg", "Latar", False), ("text", "Teks", True),
              ("land", "Daratan", True), ("edge", "Garis negara", True))
# warna trafik berdasarkan umur koneksi: baru -> lama -> mulai mati
AGE_DEFAULT = {"new": (80, 255, 120), "mid": (0, 238, 255), "dead": (255, 64, 64)}
AGE_LABELS = (("new", "Baru aktif"), ("mid", "Sudah lama"), ("dead", "Mulai mati"))
SETTING_RANGES = {"speed": (0.2, 3.0), "tail": (0, 12), "interval": (0.5, 10.0), "stale": (2, 60),
                  "age_hold": (0, 60), "age_fade": (1, 120), "age_dying": (10, 95)}
CONFIG_VERSION = 1
LEFT_PANELS = ("conn", "settings")      # ikon + pop-up di kiri; sisanya di kanan
CONFIG_PATH = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "tracemap", "settings.json")

CACHE_DIR = os.path.expanduser("~/.cache/tracemap")
MAP_URL = "https://raw.githubusercontent.com/johan/world.geo.json/master/countries.geo.json"
MAP_CACHE = os.path.join(CACHE_DIR, "world.json")
GEO_CACHE = os.path.join(CACHE_DIR, "geo2.json")
GEO_BATCH = ("http://ip-api.com/batch?fields=status,country,countryCode,regionName,city,zip,"
             "lat,lon,timezone,isp,org,as,asname,reverse,mobile,proxy,hosting,query")
GEO_SELF = "http://ip-api.com/json/?fields=status,lat,lon,city,country,query"
ARC_POINTS = 56
ZMIN, ZMAX = 0.6, 40.0
FONT = ("monospace", 9)
FONTB = ("monospace", 9, "bold")

WELL_KNOWN_UID = {0: "root", 1000: "system", 1001: "radio", 1002: "bluetooth",
                  1010: "wifi", 1013: "media", 1016: "vpn", 1017: "keystore",
                  1021: "gps", 1051: "netd", 2000: "shell"}
SEARCH_KEYS = {"app", "ip", "host", "country", "cc", "city", "region", "isp", "as",
               "asn", "proto", "port", "flag", "ver"}


# --------------------------------------------------------------- util umum
def hexc(rgb):
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, v))) for v in rgb)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def lum(rgb):
    return (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255.0


def smooth(t):
    """Easing 0..1 (smoothstep) supaya perubahan warna terasa halus."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def parse_hex(s):
    s = (s or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6 or not all(ch in "0123456789abcdefABCDEF" for ch in s):
        return None
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def as_rgb(v):
    """Validasi [r,g,b] dari JSON -> tuple int, atau None bila tidak valid."""
    if isinstance(v, (list, tuple)) and len(v) == 3 and \
            all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return tuple(int(max(0, min(255, round(x)))) for x in v)
    return None


def make_theme(acc, bg=None, text=None, land=None, edge=None):
    """acc/bg wajib; text/land/edge None = diturunkan otomatis (latar terang -> teks gelap)."""
    bg = bg or DEFAULT_BG
    light = lum(bg) > 0.5
    base_text = mix((10, 22, 30), acc, .18) if light else mix((235, 255, 255), acc, .18)
    return {"acc": acc, "bg": bg, "dim": mix(bg, acc, .5), "faint": mix(bg, acc, .14),
            "land": land if land is not None else mix(bg, acc, .11),
            "edge": edge if edge is not None else mix(bg, acc, .42), "grid": mix(bg, acc, .07),
            "panel": mix(bg, acc, .035), "panel2": mix(bg, acc, .10),
            "text": text if text is not None else base_text, "mute": mix(bg, acc, .6),
            "hi": (0, 0, 0) if light else (255, 255, 255),
            "ok": (80, 255, 160), "warn": (255, 210, 80), "bad": (255, 90, 90),
            "down": (80, 255, 160), "up": (255, 120, 80)}


def load_config(path):
    """-> (dict, pesan_error). Tidak pernah melempar; file rusak dipindah ke .bak."""
    if not os.path.exists(path):
        return {}, ""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("isi bukan objek JSON")
        return data, ""
    except Exception as e:
        note = ""
        try:
            os.replace(path, path + ".bak")
            note = " (disalin ke .bak)"
        except OSError:
            pass
        return {}, "Setelan rusak: %s%s, pakai default" % (str(e)[:50], note)


def save_config(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def color_for(name):
    h = int(hashlib.md5(name.encode()).hexdigest()[:8], 16)
    hue = (h % 360) / 360.0
    sat = 0.65 + ((h >> 9) % 25) / 100.0
    r, g, b = colorsys.hsv_to_rgb(hue, sat, 1.0)
    return (int(r * 255), int(g * 255), int(b * 255))


def proj(lon, lat):
    return (lon + 180.0) / 360.0, (90.0 - lat) / 180.0


def make_arc(lon0, lat0, lon1, lat1, n=ARC_POINTS):
    x0, y0 = proj(lon0, lat0)
    x1, y1 = proj(lon1, lat1)
    dist = math.hypot((x1 - x0) * 2.0, y1 - y0)
    cx = (x0 + x1) / 2.0
    cy = max((y0 + y1) / 2.0 - dist * 0.30, -0.08)
    pts = []
    for i in range(n):
        t = i / (n - 1)
        u = 1 - t
        pts.append((u * u * x0 + 2 * u * t * cx + t * t * x1,
                    u * u * y0 + 2 * u * t * cy + t * t * y1))
    return pts


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742.0 * math.asin(math.sqrt(a))


def http_json(url, data=None, timeout=8):
    headers = {"User-Agent": "tracemap/3.0"}
    if data is not None:
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def human(bps):
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024:
            return "%.0f %s" % (bps, unit) if unit == "B/s" else "%.1f %s" % (bps, unit)
        bps /= 1024.0
    return "%.1f TB/s" % bps


def fmt_age(sec):
    sec = int(sec)
    return "%02d:%02d" % (sec // 60, sec % 60) if sec < 3600 else "%dj %02dm" % (sec // 3600, sec % 3600 // 60)


def is_public(ip):
    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_global
    except ValueError:
        return False


def parse_ports(s):
    out = []
    for part in re.split(r"[,\s]+", s.strip()):
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                out.append((int(a), int(b)))
            else:
                out.append((int(part), int(part)))
        except ValueError:
            pass
    return out


def net_counters():
    try:
        if psutil:
            c = psutil.net_io_counters()
            return c.bytes_recv, c.bytes_sent
    except Exception:
        pass
    try:
        rx = tx = 0
        with open("/proc/net/dev") as f:
            for line in f.readlines()[2:]:
                name, data = line.split(":", 1)
                if name.strip() == "lo":
                    continue
                p = data.split()
                rx += int(p[0])
                tx += int(p[8])
        return rx, tx
    except Exception:
        return None


# ------------------------------------------------------------ parser /proc
def hex_ip(h):
    b = bytes.fromhex(h)
    if len(b) == 4:
        return socket.inet_ntoa(b[::-1])
    b = b"".join(b[i:i + 4][::-1] for i in range(0, 16, 4))
    a = ipaddress.IPv6Address(b)
    return str(a.ipv4_mapped) if a.ipv4_mapped else str(a)


PROC_FILES = ("tcp", "tcp6", "udp", "udp6")


def read_proc(adb=False, serial=None):
    out = {}
    if adb:
        script = "; ".join("echo ==%s; cat /proc/net/%s 2>/dev/null" % (n, n) for n in PROC_FILES)
        cmd = ["adb"] + (["-s", serial] if serial else []) + ["shell", script]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        except FileNotFoundError:
            raise RuntimeError("adb tidak ditemukan (pkg install android-tools)")
        except subprocess.TimeoutExpired:
            raise RuntimeError("adb timeout - cek adb connect")
        if r.returncode != 0 and not r.stdout.strip():
            raise RuntimeError("adb: " + (r.stderr.strip() or "gagal")[:120])
        cur = None
        for line in r.stdout.splitlines():
            if line.startswith("=="):
                cur = line[2:].strip()
                out[cur] = ""
            elif cur:
                out[cur] += line + "\n"
        return out
    denied = False
    for n in PROC_FILES:
        try:
            with open("/proc/net/" + n) as f:
                out[n] = f.read()
        except PermissionError:
            denied = True
        except OSError:
            pass
    if denied and not any(len(t.splitlines()) > 1 for t in out.values()):
        raise PermissionError("/proc/net diblokir")
    return out


def parse_proc(texts, uidmap):
    res = []
    for proto, txt in texts.items():
        for line in txt.splitlines():
            p = line.split()
            if len(p) < 10 or not p[0].endswith(":"):
                continue
            try:
                ip_h, port_h = p[2].split(":")
                if proto.startswith("tcp") and p[3] != "01":
                    continue
                if proto.startswith("udp") and int(ip_h, 16) == 0 and int(port_h, 16) == 0:
                    continue
                uid = int(p[7])
                ip = hex_ip(ip_h)
                port = int(port_h, 16)
            except (ValueError, IndexError):
                continue
            base = uid % 100000
            name = uidmap.get(base) or WELL_KNOWN_UID.get(base) or "uid:%d" % uid
            res.append({"name": name, "ip": ip, "port": port, "proto": proto[:3], "host": ""})
    return res


# -------------------------------------------------------- parser log Rethink
_KEYS = {
    "app": ("appname", "app", "package", "packagename", "process", "pkg"),
    "ip": ("ip", "ips", "ipaddress", "dst", "dstip", "destination", "remote", "remoteip", "addr", "address", "target"),
    "port": ("port", "dport", "dstport", "remoteport"),
    "host": ("domain", "host", "hostname", "fqdn", "qname", "query", "server"),
}
_V4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_V6 = re.compile(r"[0-9A-Fa-f:]{3,}")


def find_ips(text):
    cands = _V4.findall(text) + [c for c in _V6.findall(text) if c.count(":") >= 2]
    return [c for c in dict.fromkeys(cands) if is_public(c)]


def _norm(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def parse_rethink(path, cap=400):
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt", ".json", ".log"))]
            if not names:
                raise RuntimeError("zip tidak berisi csv/txt/json")
            raw = z.read(names[0]).decode("utf-8", "ignore")
    else:
        with open(path, encoding="utf-8", errors="ignore") as f:
            raw = f.read()
    raw = raw.lstrip("\ufeff")
    rows = []
    if raw.lstrip()[:1] in ("[", "{"):
        try:
            data = json.loads(raw)
            rows = data if isinstance(data, list) else [data]
        except ValueError:
            for ln in raw.splitlines():
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    pass
    else:
        lines = raw.splitlines()
        if lines and "," in lines[0] and not find_ips(lines[0]):
            rows = list(csv.DictReader(lines))
        else:
            rows = [{"raw": ln} for ln in lines]
    found = collections.OrderedDict()
    for row in rows:
        if not isinstance(row, dict):
            continue
        nk = {_norm(k): str(v) for k, v in row.items() if k is not None and v not in (None, "")}

        def pick(kind):
            for k in _KEYS[kind]:
                if nk.get(k):
                    return nk[k]
            return ""

        app = pick("app") or "rethinkdns"
        ips = find_ips(pick("ip") or " ".join(nk.values()))
        host = pick("host")
        if host and re.fullmatch(r"[0-9a-fA-F:.]+", host):
            host = ""
        try:
            port = int(re.sub(r"\D", "", pick("port")) or 443)
        except ValueError:
            port = 443
        for ip in ips:
            found.pop((app, ip), None)
            found[(app, ip)] = {"name": app, "ip": ip, "port": port, "proto": "log", "host": host}
    return list(found.values())[-cap:]


# ------------------------------------------------------------------ GeoIP
class Geo:
    def __init__(self, mmdb=None, asn_mmdb=None):
        self.cache = {}
        self.retry_at = 0.0
        self.dirty = False
        self.reader = self.asn = None
        self.mode = "ip-api.com"
        try:
            with open(GEO_CACHE, encoding="utf-8") as f:
                self.cache = json.load(f)
        except Exception:
            pass
        if mmdb:
            try:
                import maxminddb
                self.reader = maxminddb.open_database(mmdb)
                if asn_mmdb:
                    self.asn = maxminddb.open_database(asn_mmdb)
                self.mode = "mmdb offline"
            except Exception as e:
                raise SystemExit("Gagal buka --mmdb (%s). pip install maxminddb" % e)

    def has(self, ip):
        return ip in self.cache

    def get(self, ip):
        return self.cache.get(ip)

    def clear(self):
        self.cache.clear()
        self.dirty = False
        try:
            os.remove(GEO_CACHE)
        except OSError:
            pass

    def resolve(self, ips):
        ips = list(ips)[:100]
        if self.reader:
            for ip in ips:
                try:
                    d = self.reader.get(ip) or {}
                    loc = d.get("location") or {}
                    if loc.get("latitude") is None:
                        self.cache[ip] = None
                        continue
                    sub = (d.get("subdivisions") or [{}])[0]
                    info = {"lat": loc["latitude"], "lon": loc["longitude"],
                            "city": ((d.get("city") or {}).get("names") or {}).get("en", ""),
                            "country": ((d.get("country") or {}).get("names") or {}).get("en", "?"),
                            "countryCode": (d.get("country") or {}).get("iso_code", "??"),
                            "regionName": (sub.get("names") or {}).get("en", ""),
                            "zip": (d.get("postal") or {}).get("code", ""),
                            "timezone": loc.get("time_zone", ""), "isp": "", "org": "", "as": "",
                            "asname": "", "reverse": "", "mobile": False, "proxy": False, "hosting": False}
                    if self.asn:
                        a = self.asn.get(ip) or {}
                        info["as"] = "AS%s" % a.get("autonomous_system_number", "")
                        info["asname"] = a.get("autonomous_system_organization", "")
                        info["isp"] = info["asname"]
                    self.cache[ip] = info
                except Exception:
                    self.cache[ip] = None
            self.dirty = True
            return
        if time.time() < self.retry_at:
            return
        try:
            for d in http_json(GEO_BATCH, data=ips):
                self.cache[d.get("query")] = d if d.get("status") == "success" else None
            self.dirty = True
        except Exception:
            self.retry_at = time.time() + 12

    def save(self):
        if not self.dirty:
            return
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(GEO_CACHE, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in self.cache.items() if v}, f)
            self.dirty = False
        except OSError:
            pass


# ------------------------------------------------------------ widget bantu
class Smooth:
    """Roda mouse yang meluncur halus: tiap putaran menambah 'jarak target', lalu digeser
    bertahap dengan easing (~60 fps).
      step = piksel per putaran roda   ease = 0..1 (kecil = lebih lambat & halus)
      unit = 1 untuk widget Text (geser per piksel); untuk Canvas isi sama dengan yscrollincrement."""

    def __init__(self, w, step=36, ease=0.22, unit=1):
        self.w, self.step, self.ease, self.unit = w, step, ease, unit
        self.target = self.acc = 0.0
        self.run = False

    def __call__(self, e):
        d = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
        self.target += d * self.step
        if not self.run:
            self.run = True
            self.tick()
        return "break"

    def tick(self):
        t = self.target
        if abs(t) < 0.5:
            self.target = self.acc = 0.0
            self.run = False
            return
        move = t * self.ease if abs(t) > 3 else t
        self.target -= move
        self.acc += move / self.unit
        n = int(self.acc)                       # sisa pecahan dibawa ke langkah berikutnya
        if n:
            self.acc -= n
            try:
                self.w.yview_scroll(n, "pixels" if self.unit == 1 else "units")
            except tk.TclError:
                self.run = False
                return
        self.w.after(16, self.tick)


class ScrollFrame(tk.Frame if tk else object):
    """Frame yang bisa di-scroll (untuk tab FILTER dan SETELAN)."""

    def __init__(self, master):
        super().__init__(master, bd=0)
        self.cv = tk.Canvas(self, highlightthickness=0, bd=0, yscrollincrement=4)   # 1 unit = 4 px
        self._sm = Smooth(self.cv, step=36, ease=0.22, unit=4)
        self.sb = tk.Scrollbar(self, command=self.cv.yview, width=10)
        self.inner = tk.Frame(self.cv, bd=0)
        self.win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cv.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)

    def scroll(self, e):
        return self._sm(e)

    def finalize(self):
        def walk(w):
            if isinstance(w, tk.Listbox):
                def own(e, w=w):
                    d = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
                    w.yview_scroll(d * 2, "units")
                    return "break"
                for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
                    w.bind(ev, own)
            else:
                for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
                    w.bind(ev, self.scroll)
            for ch in w.winfo_children():
                walk(ch)
        walk(self.cv)
        walk(self.inner)


# ------------------------------------------------------------------ aplikasi
class App(tk.Tk if tk else object):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.title("TraceMap CYBER - Peta Trafik Jaringan Live")
        self.geometry("1400x800")
        self.minsize(760, 440)

        self.cfg_path = os.path.abspath(os.path.expanduser(args.config)) if args.config else CONFIG_PATH
        cfg, self.cfg_msg = load_config(self.cfg_path)
        iv = args.interval if args.interval is not None else 1.5
        self.S = dict(appcolor=True, glow=True, scan=False, grid=True, labels=False,
                      rdns=not args.no_rdns, show_local=False, speed=1.0, tail=6,
                      interval=iv, stale=max(4.0, iv * 2.5),
                      age_color=True, age_hold=3, age_fade=15, age_dying=50,
                      f_tcp=True, f_udp=True, f_v4=True, f_v6=True,
                      f_hosting=0, f_proxy=0, f_mobile=0, f_minage=0, f_ports="")
        self.defaults_S = dict(self.S)
        self.F = {"on": False}
        self.reg, self.vars, self.scales, self.crows = [], {}, {}, []
        self._save_job, self._quiet = None, True
        self.pause_at, self._rc_at = 0.0, 0.0
        self.saved_panel = None
        self.load_all(cfg)
        # argumen CLI yang diberikan eksplisit menimpa JSON
        if args.interval is not None:
            self.S["interval"] = args.interval
        if args.no_rdns:
            self.S["rdns"] = False
        if args.panel is None:
            args.panel = self.saved_panel or 440
        self.T = self.build_theme()

        self.q = queue.Queue()
        self.conns = {}
        self.rings = []
        self.home = args.home
        self.home_label = ""
        self.map_dirty = self.arc_dirty = True
        self.exact_at = None
        self.running = True
        self.paused = False
        self.src_label = args.source
        self.sel_ip = None
        self.sel_apps, self.sel_cc = set(), set()
        self.hidden_local = 0
        self.notice = ("", 0.0)

        self.geo = Geo(args.mmdb, args.asn_mmdb)
        self.pcache, self.hosts, self.pending = {}, {}, set()
        self.pool = ThreadPoolExecutor(6)
        self.uidmap, self.uid_at = {}, 0.0
        self.error = self.static_error = ""
        self.rethink_rows = None
        self.hist = collections.deque(maxlen=60)
        self._last_cnt = None
        self.line_app, self.line_ip = {}, {}
        self.ip_keys, self.app_names, self.cc_keys = [], [], []
        self.tag_cache = set()
        self.logw = None
        if args.log:
            new = not os.path.exists(args.log)
            self._logf = open(args.log, "a", newline="", encoding="utf-8")
            self.logw = csv.writer(self._logf)
            if new:
                self.logw.writerow(["time", "app", "proto", "ip", "port", "host", "country",
                                    "city", "isp", "as"])

        # view peta: [zoom, cx, cy] (cx,cy = titik tengah, koordinat ternormalisasi)
        self.view, self.tview = [1.0, 0.5, 0.5], [1.0, 0.5, 0.5]
        self.W = self.H = 0
        self._v = None
        self._drag = None
        self.mouse = None

        self.build_ui()
        self.reskin()
        self.rebuild_filter()
        self.bind_keys()
        self._quiet = False
        if self.cfg_msg:
            self.notify(self.cfg_msg)
        if not os.path.exists(self.cfg_path):
            self.save_cfg()

        threading.Thread(target=self.init_bg, daemon=True).start()
        threading.Thread(target=self.worker, daemon=True).start()
        self.after(40, self.tick)
        self.after(1000, self.refresh_panel)

    # ============================================================ UI builder
    def W_(self, w, role):
        self.reg.append((w, role))
        return w

    def lbl(self, parent, text, role="label", **kw):
        kw.setdefault("font", FONT)
        return self.W_(tk.Label(parent, text=text, anchor="w", justify="left", **kw), role)

    def btn(self, parent, text, cmd, **kw):
        w = tk.Button(parent, text=text, command=cmd, bd=0, font=FONT, cursor="hand2",
                      highlightthickness=1, padx=6, pady=2, **kw)
        return self.W_(w, "btn")

    def chk(self, parent, text, key):
        var = tk.BooleanVar(value=self.S[key])
        self.vars[key] = var

        def f():
            self.S[key] = var.get()
            self.on_setting(key)
        w = tk.Checkbutton(parent, text=text, variable=var, command=f, anchor="w", bd=0, font=FONT,
                           highlightthickness=0, cursor="hand2")
        return self.W_(w, "check")

    def scl(self, parent, text, key, lo, hi, res):
        box = tk.Frame(parent)
        self.W_(box, "panel")
        head = self.lbl(box, "", "label")
        head.pack(fill="x")
        fmt = "%.1f" if res < 1 else "%d"

        def show(v):
            head.config(text="%s: %s" % (text, fmt % float(v)))

        def f(v):
            self.S[key] = float(v) if res < 1 else int(float(v))
            show(v)
            self.on_setting(key)
        w = tk.Scale(box, from_=lo, to=hi, resolution=res, orient="horizontal", showvalue=False,
                     command=f, bd=0, highlightthickness=0, sliderrelief="flat", font=FONT,
                     sliderlength=18, width=12)
        w.pack(fill="x")
        w.set(self.S[key])
        show(self.S[key])
        self.W_(w, "scale")
        self.scales[key] = w
        return box

    def tri(self, parent, text, key):
        row = tk.Frame(parent)
        self.W_(row, "panel")
        self.lbl(row, text, width=16).pack(side="left")
        var = tk.StringVar(value="Semua")
        vals = ("Semua", "Hanya", "Sembunyikan")

        def f(v):
            self.S[key] = vals.index(v)
            self.on_setting(key)
        om = tk.OptionMenu(row, var, *vals, command=f)
        om.config(bd=0, highlightthickness=0, font=FONT, width=11, cursor="hand2")
        self.W_(om, "opt")
        om.pack(side="left")
        self.vars[key] = var
        return row

    def sect(self, parent, text):
        w = self.lbl(parent, "// " + text, "title", font=FONTB)
        w.pack(fill="x", padx=8, pady=(10, 2))

    def build_ui(self):
        self._fm, self._fmb = tkfont.Font(font=FONT), tkfont.Font(font=FONTB)
        self.dock, self.dock_hover, self._dockp, self._hud_wh = [], None, None, None
        self.panel_w = self.args.panel
        self.panels, self.scrollframes = {}, []
        self.open_pid, self.last_pid = None, "conn"
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        # kotak cari (kiri atas) disematkan di kanvas; posisinya diatur di draw_hud
        self.fvar = tk.StringVar()
        self.fvar.trace_add("write", lambda *a: self.rebuild_filter())
        self.entry = self.W_(tk.Entry(self.canvas, textvariable=self.fvar, bd=0, highlightthickness=0,
                                      font=("monospace", 10)), "entry")
        self.search_item = self.canvas.create_window(0, 0, window=self.entry, anchor="nw", state="hidden")

        # --- panel KONEKSI
        t1 = self.make_panel("conn", "KONEKSI", self.panel_w)
        self.status = self.lbl(t1, "Memulai...", "ok", font=FONTB, wraplength=self.panel_w - 50)
        self.status.pack(fill="x", padx=10, pady=(2, 4))
        self.text = self.W_(tk.Text(t1, bd=0, highlightthickness=0, font=FONT, wrap="none",
                                    cursor="arrow", state="disabled"), "text")
        sb = tk.Scrollbar(t1, command=self.text.yview, width=10)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True, padx=(6, 0), pady=4)
        self.text.bind("<Button-1>", self.on_text_click)
        sm = Smooth(self.text)
        for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.text.bind(ev, sm)

        # --- panel IP
        t2 = self.make_panel("ip", "DAFTAR IP", self.panel_w)
        self.ip_list = self.W_(tk.Listbox(t2, height=9, bd=0, highlightthickness=1, font=FONT,
                                          activestyle="none", exportselection=False), "list")
        self.ip_list.pack(fill="x", padx=6, pady=(6, 2))
        self.ip_list.bind("<<ListboxSelect>>", self.on_ip_pick)
        bar = tk.Frame(t2)
        self.W_(bar, "panel")
        bar.pack(fill="x", padx=6, pady=2)
        for txt, cmd in (("Salin IP", self.copy_ip), ("Filter IP", self.filter_ip),
                         ("Fokus peta", self.focus_ip),
                         ("Batalkan", self.clear_ip)):
            self.btn(bar, txt, cmd).pack(side="left", padx=(0, 4))
        self.detail = self.W_(tk.Text(t2, bd=0, highlightthickness=0, font=FONT, wrap="word",
                                      cursor="arrow", state="disabled"), "text")
        dsb = tk.Scrollbar(t2, command=self.detail.yview, width=10)
        self.detail.configure(yscrollcommand=dsb.set)
        sm = Smooth(self.detail)
        for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.detail.bind(ev, sm)
        dsb.pack(side="right", fill="y")
        self.detail.pack(fill="both", expand=True, padx=(6, 0), pady=4)

        # --- panel FILTER
        sf, inn = self.scroll_panel("filter", "FILTER", 360)
        self.sect(inn, "SINTAKS CARI (kotak pencarian)")
        self.lbl(inn, "app: ip: host: country: city: region:\nisp: as: port: proto: ver: flag:\n"
                      "awali - atau ! untuk menolak", "mute").pack(fill="x", padx=8)
        self.sect(inn, "PROTOKOL & VERSI IP")
        r = tk.Frame(inn); self.W_(r, "panel"); r.pack(fill="x", padx=8)
        for t, k in (("TCP", "f_tcp"), ("UDP", "f_udp"), ("IPv4", "f_v4"), ("IPv6", "f_v6")):
            self.chk(r, t, k).pack(side="left", padx=2)
        self.sect(inn, "PORT TUJUAN")
        self.pvar = tk.StringVar()
        self.pvar.trace_add("write", lambda *a: (self.S.__setitem__("f_ports", self.pvar.get()),
                                                 self.rebuild_filter()))
        pe = self.W_(tk.Entry(inn, textvariable=self.pvar, bd=0, highlightthickness=1, font=FONT), "entry")
        pe.pack(fill="x", padx=8, ipady=3)
        self.lbl(inn, "contoh: 443, 80, 8000-9000", "mute").pack(fill="x", padx=8)
        self.sect(inn, "JENIS ALAMAT")
        self.tri(inn, "Hosting/CDN", "f_hosting").pack(fill="x", padx=8, pady=1)
        self.tri(inn, "Proxy/VPN", "f_proxy").pack(fill="x", padx=8, pady=1)
        self.tri(inn, "Seluler", "f_mobile").pack(fill="x", padx=8, pady=1)
        self.scl(inn, "Umur koneksi minimal (detik)", "f_minage", 0, 300, 1).pack(fill="x", padx=8, pady=4)
        self.sect(inn, "APLIKASI (pilih satu/lebih)")
        self.app_lb = self.W_(tk.Listbox(inn, height=6, selectmode="multiple", exportselection=False,
                                         bd=0, highlightthickness=1, font=FONT, activestyle="none"), "list")
        self.app_lb.pack(fill="x", padx=8)
        self.app_lb.bind("<<ListboxSelect>>", self.on_app_pick)
        self.sect(inn, "NEGARA (pilih satu/lebih)")
        self.cc_lb = self.W_(tk.Listbox(inn, height=6, selectmode="multiple", exportselection=False,
                                        bd=0, highlightthickness=1, font=FONT, activestyle="none"), "list")
        self.cc_lb.pack(fill="x", padx=8)
        self.cc_lb.bind("<<ListboxSelect>>", self.on_cc_pick)
        self.btn(inn, "Reset semua filter", self.reset_filters).pack(padx=8, pady=10, anchor="w")
        sf.finalize()

        # --- panel TEMA
        sg, inn = self.scroll_panel("theme", "TEMA", 360)
        wrap = 290
        self.sect(inn, "TEMA WARNA")
        self.theme_var = tk.StringVar(value=self.theme_name)
        r = tk.Frame(inn); self.W_(r, "panel"); r.pack(fill="x", padx=8)
        for i, name in enumerate(list(ACCENTS) + ["Custom"]):
            rb = tk.Radiobutton(r, text=name, value=name, variable=self.theme_var, bd=0, font=FONT,
                                highlightthickness=0, command=lambda: self.set_theme(self.theme_var.get()),
                                cursor="hand2")
            self.W_(rb, "check")
            rb.grid(row=i // 3, column=i % 3, sticky="w", padx=2)
        self.sect(inn, "KUSTOMISASI TEMA")
        self.lbl(inn, "Klik kotak warna atau ketik hex (#rrggbb) + Enter.", "mute",
                 wraplength=wrap).pack(fill="x", padx=8)
        for key, text, optional in THEME_KEYS:
            self.color_row(inn, text, lambda k=key: self.T[k],
                           lambda v, k=key: self.set_theme_color(k, v), optional)
        self.btn(inn, "Reset tema", self.reset_theme).pack(padx=8, pady=(6, 8), anchor="w")
        sg.finalize()

        # --- panel WARNA TRAFIK
        sg, inn = self.scroll_panel("traffic", "WARNA TRAFIK", 360)
        self.sect(inn, "UMUR KONEKSI")
        self.chk(inn, "Warna garis/titik sesuai umur koneksi", "age_color").pack(fill="x", padx=8)
        for key, text in AGE_LABELS:
            self.color_row(inn, text, lambda k=key: self.AC[k], lambda v, k=key: self.set_age_color(k, v))
        self.age_prev = tk.Canvas(inn, height=12, highlightthickness=0, bd=0)
        self.W_(self.age_prev, "panel")
        self.age_prev.pack(fill="x", padx=8, pady=(4, 2))
        self.age_prev.bind("<Configure>", lambda e: self.draw_age_preview())
        self.scl(inn, "Tetap hijau selama (detik)", "age_hold", 0, 60, 1).pack(fill="x", padx=8, pady=2)
        self.scl(inn, "Hijau -> cyan selama (detik)", "age_fade", 1, 120, 1).pack(fill="x", padx=8, pady=2)
        self.scl(inn, "Mulai memerah (% batas putus)", "age_dying", 10, 95, 1).pack(fill="x", padx=8, pady=2)
        self.lbl(inn, "Merah muncul bila koneksi tak terlihat lagi di scan, penuh saat mencapai "
                      "'Koneksi dianggap putus' (panel SETELAN), lalu garis dihapus.", "mute",
                 wraplength=wrap).pack(fill="x", padx=8, pady=(2, 0))
        self.btn(inn, "Reset warna trafik", self.reset_age).pack(padx=8, pady=(6, 8), anchor="w")
        sg.finalize()

        # --- panel SETELAN
        sg, inn = self.scroll_panel("settings", "SETELAN", 380)
        self.sect(inn, "TAMPILAN PETA")
        for t, k in (("Warna garis per aplikasi", "appcolor"),
                     ("Efek glow garis", "glow"),
                     ("Scanline cyber", "scan"), ("Grid lintang/bujur", "grid"),
                     ("Label kota di titik tujuan", "labels")):
            self.chk(inn, t, k).pack(fill="x", padx=8)
        self.scl(inn, "Kecepatan animasi", "speed", 0.2, 3.0, 0.1).pack(fill="x", padx=8, pady=2)
        self.scl(inn, "Panjang ekor cahaya", "tail", 0, 12, 1).pack(fill="x", padx=8, pady=2)
        self.sect(inn, "DATA")
        self.scl(inn, "Interval scan (detik)", "interval", 0.5, 10, 0.5).pack(fill="x", padx=8, pady=2)
        self.scl(inn, "Koneksi dianggap putus (detik)", "stale", 2, 60, 1).pack(fill="x", padx=8, pady=2)
        self.chk(inn, "Reverse DNS (nama host)", "rdns").pack(fill="x", padx=8)
        self.chk(inn, "Tampilkan IP lokal (hanya di daftar)", "show_local").pack(fill="x", padx=8)
        self.sect(inn, "AKSI")
        for txt, cmd in (("Jeda / Lanjut  (Spasi)", self.toggle_pause),
                         ("Reset zoom peta", self.reset_view),
                         ("Simpan snapshot CSV", self.save_snapshot),
                         ("Hapus cache geolokasi", self.clear_geo)):
            self.btn(inn, txt, cmd).pack(padx=8, pady=3, anchor="w")
        self.sect(inn, "PENGATURAN (JSON)")
        self.lbl(inn, "Tersimpan otomatis di:\n" + self.cfg_path, "mute",
                 wraplength=wrap).pack(fill="x", padx=8)
        for txt, cmd in (("Simpan sekarang", self.save_now),
                         ("Muat ulang dari JSON", self.reload_cfg),
                         ("Reset semua ke default", self.reset_all)):
            self.btn(inn, txt, cmd).pack(padx=8, pady=3, anchor="w")
        self.info_lbl = self.lbl(inn, "", "mute", wraplength=wrap)
        self.info_lbl.pack(fill="x", padx=8, pady=(10, 4))
        sg.finalize()

        c = self.canvas
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<Motion>", self.on_motion)
        c.bind("<Leave>", self.on_leave)
        c.bind("<Double-Button-1>",
               lambda e: None if self.dock_at(e.x, e.y) else self.zoom_at(e.x, e.y, 2.0))
        for ev in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            c.bind(ev, self.on_wheel)
        self._full = False
        if self.args.fullscreen:
            self.toggle_fullscreen()

    def bind_keys(self):
        self.bind("<Escape>", lambda e: self.close_panel() if self.open_pid else self.close())
        self.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.protocol("WM_DELETE_WINDOW", self.close)

        def guard(fn):
            def h(e):
                try:
                    if isinstance(self.focus_get(), (tk.Entry, tk.Text)):
                        return
                except KeyError:
                    pass
                fn()
                return "break"
            return h
        self.bind("<space>", guard(self.toggle_pause))
        self.bind("<Tab>", guard(self.toggle_panel))
        for k in ("<plus>", "<equal>"):
            self.bind(k, guard(lambda: self.zoom_at(self.W / 2, self.H / 2, 1.4)))
        self.bind("<minus>", guard(lambda: self.zoom_at(self.W / 2, self.H / 2, 1 / 1.4)))
        self.bind("<Key-0>", guard(self.reset_view))
        for k, dx, dy in (("<Left>", 60, 0), ("<Right>", -60, 0), ("<Up>", 0, 60), ("<Down>", 0, -60)):
            self.bind(k, guard(lambda dx=dx, dy=dy: self.pan_by(dx, dy)))

    # ============================================================== tema
    def reskin(self):
        T, H = self.T, hexc
        bg, panel, p2, acc = H(T["bg"]), H(T["panel"]), H(T["panel2"]), H(T["acc"])
        self.configure(bg=bg)
        self.canvas.configure(bg=bg)
        for w, role in self.reg:
            try:
                if role == "bg":
                    w.configure(bg=bg)
                elif role == "panel":
                    w.configure(bg=panel)
                elif role == "label":
                    w.configure(bg=panel, fg=H(T["text"]))
                elif role == "title":
                    w.configure(bg=panel, fg=acc)
                elif role == "mute":
                    w.configure(bg=panel, fg=H(T["mute"]))
                elif role == "ok":
                    w.configure(bg=panel, fg=H(T["ok"]))
                elif role == "check":
                    w.configure(bg=panel, fg=H(T["text"]), selectcolor=bg, activebackground=panel,
                                activeforeground=acc)
                elif role == "btn":
                    w.configure(bg=p2, fg=acc, activebackground=acc, activeforeground=bg,
                                highlightbackground=H(T["dim"]), highlightcolor=acc)
                elif role == "entry":
                    w.configure(bg=bg, fg=H(T["text"]), insertbackground=acc,
                                highlightbackground=H(T["dim"]), highlightcolor=acc)
                elif role == "scale":
                    w.configure(bg=H(T["edge"]), fg=H(T["text"]), troughcolor=H(T["faint"]), activebackground=acc)
                elif role == "list":
                    w.configure(bg=bg, fg=H(T["text"]), selectbackground=H(T["dim"]),
                                selectforeground=H(T["hi"]), highlightbackground=H(T["dim"]),
                                highlightcolor=acc)
                elif role == "text":
                    w.configure(bg=panel, fg=H(T["text"]), selectbackground=H(T["dim"]))
                elif role == "opt":
                    w.configure(bg=p2, fg=acc, activebackground=H(T["dim"]), activeforeground=H(T["hi"]),
                                highlightbackground=panel)
                    w["menu"].configure(bg=p2, fg=acc, activebackground=acc, activeforeground=bg, bd=0)
            except tk.TclError:
                pass
        for sf in self.scrollframes:
            sf.sb.configure(bg=p2, troughcolor=bg, activebackground=acc)
        try:
            st = ttk.Style()
            st.theme_use("clam")
            st.configure("Cy.TNotebook", background=panel, borderwidth=0, tabmargins=(2, 2, 2, 0))
            st.configure("Cy.TNotebook.Tab", background=p2, foreground=H(T["mute"]), padding=(8, 3),
                         borderwidth=0, font=FONTB)
            st.map("Cy.TNotebook.Tab", background=[("selected", bg)], foreground=[("selected", acc)])
        except tk.TclError:
            pass
        self.text.tag_configure("dim", foreground=H(T["mute"]))
        self.text.tag_configure("host", foreground=H(mix(T["acc"], T["hi"], .35)))
        self.text.tag_configure("sel", foreground=H(T["warn"]))
        self.detail.tag_configure("k", foreground=H(T["mute"]))
        self.detail.tag_configure("v", foreground=H(T["text"]))
        self.detail.tag_configure("h", foreground=acc, font=FONTB)
        self.detail.tag_configure("warn", foreground=H(T["warn"]))
        self.detail.tag_configure("bad", foreground=H(T["bad"]))
        self.map_dirty = self.arc_dirty = True
        self.sync_colors()

    def build_theme(self):
        if self.theme_name in ACCENTS:
            return make_theme(ACCENTS[self.theme_name])
        c = self.custom
        return make_theme(c["acc"], c["bg"], c["text"], c["land"], c["edge"])

    def apply_theme(self):
        self.T = self.build_theme()
        self.reskin()
        self.draw_hud()
        self.mark_dirty()

    def set_theme(self, name):
        self.theme_name = name
        self.apply_theme()

    def set_theme_color(self, key, rgb):
        """Ubah satu warna tema. Bila sedang memakai preset, preset disalin dulu ke 'Custom'."""
        if self.theme_name != "Custom":
            if rgb is None:
                return
            T = self.T
            self.custom = {"acc": as_rgb(T["acc"]), "bg": as_rgb(T["bg"]),
                           "text": None, "land": None, "edge": None}
            self.theme_name = "Custom"
            self.theme_var.set("Custom")
        self.custom[key] = as_rgb(rgb) if rgb is not None else None
        self.apply_theme()

    def reset_theme(self):
        self.theme_name, self.custom = "Cyan", dict(DEFAULT_CUSTOM)
        self.theme_var.set("Cyan")
        self.apply_theme()
        self.notify("Tema di-reset")

    def set_age_color(self, key, rgb):
        self.AC[key] = as_rgb(rgb)
        self.recolor(True)
        self.sync_colors()
        self.draw_hud()
        self.mark_dirty()

    def reset_age(self):
        self.AC = dict(AGE_DEFAULT)
        for k in ("age_hold", "age_fade", "age_dying"):
            self.scales[k].set(self.defaults_S[k])
        self.recolor(True)
        self.sync_colors()
        self.draw_hud()
        self.mark_dirty()
        self.notify("Warna trafik di-reset")

    def color_row(self, parent, text, get, put, optional=False):
        """Satu baris: label + kotak warna (klik = pemilih warna) + kolom hex (+ tombol auto)."""
        row = tk.Frame(parent)
        self.W_(row, "panel")
        row.pack(fill="x", padx=8, pady=1)
        self.lbl(row, text, width=13).pack(side="left")
        var = tk.StringVar()
        sw = tk.Button(row, width=3, bd=0, cursor="hand2", highlightthickness=1, relief="flat")
        sw.pack(side="left", padx=(0, 4))
        ent = tk.Entry(row, textvariable=var, width=9, font=FONT, bd=0, highlightthickness=1)
        self.W_(ent, "entry")
        ent.pack(side="left")

        def sync():
            hx = hexc(get())
            var.set(hx)
            sw.configure(bg=hx, activebackground=hx, highlightbackground=hexc(self.T["dim"]),
                         highlightcolor=hexc(self.T["acc"]))

        def pick():
            if colorchooser is None:
                self.notify("Pemilih warna tidak tersedia, ketik hex")
                return
            try:
                res = colorchooser.askcolor(color=hexc(get()), parent=self, title=text)
            except tk.TclError:
                return
            rgb = parse_hex(res[1]) if res and res[1] else None
            if rgb is not None:
                put(rgb)

        def commit(_e=None):
            rgb = parse_hex(var.get())
            if rgb is None:
                self.notify("Warna tidak valid (contoh: #00eeff)")
                sync()
            elif hexc(rgb) != hexc(get()):
                put(rgb)

        sw.configure(command=pick)
        ent.bind("<Return>", commit)
        ent.bind("<FocusOut>", commit)
        if optional:
            self.btn(row, "auto", lambda: put(None), width=4).pack(side="left", padx=4)
        self.crows.append(sync)
        sync()

    def sync_colors(self):
        for fn in self.crows:
            fn()
        try:
            self.entry.configure(bg=hexc(mix(self.T["bg"], self.T["acc"], .045)))
        except (tk.TclError, AttributeError):
            pass
        self.draw_age_preview()

    def draw_age_preview(self):
        cv = getattr(self, "age_prev", None)
        if cv is None:
            return
        cv.delete("all")
        w, n, A = max(cv.winfo_width(), 60), 48, self.AC
        for i in range(n):
            t = i / (n - 1.0)
            rgb = mix(A["new"], A["mid"], smooth(t * 2)) if t < .5 else mix(A["mid"], A["dead"], smooth((t - .5) * 2))
            x0 = i * w / n
            cv.create_rectangle(x0, 0, x0 + w / n + 1, 12, fill=hexc(rgb), outline="")

    # ======================================================= setelan (JSON)
    def load_all(self, cfg):
        """Reset ke default lalu timpa dengan isi JSON (divalidasi; nilai buruk diabaikan)."""
        for k, v in self.defaults_S.items():
            if not k.startswith("f_"):
                self.S[k] = v
        sv = cfg.get("settings")
        sv = sv if isinstance(sv, dict) else {}
        for k, d in self.defaults_S.items():
            if k.startswith("f_") or k not in sv:
                continue
            v = sv[k]
            if isinstance(d, bool):
                if isinstance(v, bool):
                    self.S[k] = v
            elif isinstance(d, (int, float)):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    lo, hi = SETTING_RANGES.get(k, (None, None))
                    if lo is not None:
                        v = max(lo, min(hi, v))
                    self.S[k] = int(round(v)) if isinstance(d, int) else float(v)
        th = cfg.get("theme")
        th = th if isinstance(th, dict) else {}
        cu = th.get("custom")
        cu = cu if isinstance(cu, dict) else {}
        self.custom = {"acc": as_rgb(cu.get("acc")) or DEFAULT_CUSTOM["acc"],
                       "bg": as_rgb(cu.get("bg")) or DEFAULT_CUSTOM["bg"],
                       "text": as_rgb(cu.get("text")), "land": as_rgb(cu.get("land")),
                       "edge": as_rgb(cu.get("edge"))}
        name = th.get("name")
        self.theme_name = name if isinstance(name, str) and (name in ACCENTS or name == "Custom") else "Cyan"
        ac = cfg.get("age_colors")
        ac = ac if isinstance(ac, dict) else {}
        self.AC = {k: as_rgb(ac.get(k)) or AGE_DEFAULT[k] for k in AGE_DEFAULT}
        ui = cfg.get("ui")
        pw = ui.get("panel_width") if isinstance(ui, dict) else None
        self.saved_panel = int(pw) if isinstance(pw, (int, float)) and not isinstance(pw, bool) \
            and 270 <= pw <= 1500 else None

    def build_config(self):
        rgb = lambda v: None if v is None else [int(round(x)) for x in v]
        w = self.panel_w
        return {"version": CONFIG_VERSION,
                "settings": {k: v for k, v in self.S.items() if not k.startswith("f_")},
                "theme": {"name": self.theme_name,
                          "custom": {k: rgb(v) for k, v in self.custom.items()}},
                "age_colors": {k: rgb(v) for k, v in self.AC.items()},
                "ui": {"panel_width": int(w)}}

    def mark_dirty(self):
        """Jadwalkan simpan otomatis (ditunda 0,8 dtk agar geser slider tidak menulis berkali-kali)."""
        if self._quiet or self._save_job is not None:
            return
        self._save_job = self.after(800, self._autosave)

    def _autosave(self):
        self._save_job = None
        err = self.save_cfg()
        if err:
            self.notify("Gagal simpan setelan: " + err[:70])

    def save_cfg(self):
        """Tulis JSON secara atomik. Mengembalikan string error ('' = sukses)."""
        if self._save_job is not None:
            try:
                self.after_cancel(self._save_job)
            except tk.TclError:
                pass
            self._save_job = None
        try:
            save_config(self.cfg_path, self.build_config())
            return ""
        except Exception as e:
            return "%s: %s" % (e.__class__.__name__, e)

    def save_now(self):
        err = self.save_cfg()
        self.notify("Gagal simpan: " + err[:70] if err else "Setelan disimpan")

    def refresh_widgets(self):
        """Samakan semua kontrol di tab SETELAN dengan nilai S / tema / warna umur."""
        self._quiet = True
        try:
            for k, var in self.vars.items():
                if isinstance(var, tk.BooleanVar) and k in self.S and not k.startswith("f_"):
                    var.set(self.S[k])
            for k, w in self.scales.items():
                w.set(self.S[k])
            self.theme_var.set(self.theme_name)
        finally:
            self._quiet = False
        self.T = self.build_theme()
        self.reskin()
        self.recolor(True)
        self.arc_dirty = self.map_dirty = True
        self.draw_hud()

    def reload_cfg(self):
        if not os.path.exists(self.cfg_path):
            self.notify("File setelan belum ada")
            return
        cfg, msg = load_config(self.cfg_path)
        if msg:
            self.notify(msg)
            return
        self.load_all(cfg)
        self.refresh_widgets()
        self.notify("Setelan dimuat dari JSON")

    def reset_all(self):
        self.load_all({})
        self.refresh_widgets()
        self.mark_dirty()
        self.notify("Semua setelan dikembalikan ke default")

    # ============================================================ kontrol
    def close(self):
        self.running = False
        self.geo.save()
        self.save_cfg()
        self.pool.shutdown(wait=False, cancel_futures=True)
        if self.logw:
            self._logf.close()
        self.destroy()

    def toggle_fullscreen(self):
        self._full = not self._full
        self.attributes("-fullscreen", self._full)

    # ================================================== panel mengambang
    def make_panel(self, pid, title, width):
        """Buat panel mengambang (header + tombol tutup). Mengembalikan frame isi."""
        outer = self.W_(tk.Frame(self.canvas, bd=0), "panel")
        head = self.W_(tk.Frame(outer, bd=0), "panel")
        head.pack(fill="x")
        self.lbl(head, title, "title", font=FONTB).pack(side="left", padx=(10, 0), pady=(8, 4))
        xb = tk.Button(head, text="\u00d7", bd=0, font=("monospace", 13, "bold"), cursor="hand2",
                       highlightthickness=0, padx=8, pady=0, command=lambda: self.close_panel(pid))
        self.W_(xb, "btn")
        xb.pack(side="right", padx=6, pady=(6, 2))
        body = self.W_(tk.Frame(outer, bd=0), "panel")
        body.pack(fill="both", expand=True)
        item = self.canvas.create_window(0, 0, window=outer, anchor="nw", state="hidden")
        self.panels[pid] = {"item": item, "w": width, "geom": None}
        return body

    def scroll_panel(self, pid, title, width):
        body = self.make_panel(pid, title, width)
        sf = ScrollFrame(body)
        sf.pack(fill="both", expand=True)
        self.W_(sf, "panel"); self.W_(sf.cv, "panel"); self.W_(sf.inner, "panel")
        self.scrollframes.append(sf)
        self.panels[pid]["sf"] = sf
        return sf, sf.inner

    def open_panel(self, pid):
        self.open_pid = self.last_pid = pid
        self.draw_hud()

    def close_panel(self, pid=None):
        self.open_pid = None
        self.draw_hud()

    def open_tab(self, pid):
        """Ikon dock: buka panel itu; klik lagi pada panel yang sedang terbuka = tutup."""
        if self.open_pid == pid:
            self.close_panel()
        else:
            self.open_panel(pid)

    def toggle_panel(self):
        if self.open_pid:
            self.close_panel()
        else:
            self.open_panel(self.last_pid)

    def toggle_pause(self):
        self.paused = not self.paused
        now = time.time()
        if self.paused:
            self.pause_at = now
        else:
            dt = now - self.pause_at
            for c in self.conns.values():
                c["last"] = now
                c["first"] += dt          # umur koneksi membeku selama jeda
        self.draw_hud()

    def notify(self, text):
        self.notice = (text, time.time())
        self.draw_hud()

    def on_setting(self, key=None):
        if key and key.startswith("f_"):
            self.rebuild_filter()
        elif key in ("grid", "scan"):
            self.map_dirty = True
        elif key in ("glow", "labels", "appcolor", "age_color"):
            self.arc_dirty = True
        if key and key.startswith("age_") and not self._quiet:
            self.recolor(True)
            self.draw_hud()
        self.mark_dirty()

    def reset_filters(self):
        self.fvar.set("")
        self.pvar.set("")
        self.sel_apps.clear()
        self.sel_cc.clear()
        for k in ("f_tcp", "f_udp", "f_v4", "f_v6"):
            self.S[k] = True
            self.vars[k].set(True)
        for k in ("f_hosting", "f_proxy", "f_mobile"):
            self.S[k] = 0
            self.vars[k].set("Semua")
        self.S["f_minage"] = 0
        self.rebuild_filter()
        self.notify("Filter di-reset")

    def clear_geo(self):
        self.geo.clear()
        for c in self.conns.values():
            c["geo"], c["pts"] = None, None
        self.arc_dirty = True
        self.notify("Cache geolokasi dihapus")

    def save_snapshot(self):
        path = os.path.expanduser("~/tracemap_snapshot_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["app", "proto", "ip", "port", "host", "country", "region", "city", "isp",
                            "org", "as", "hosting", "proxy", "mobile", "age_s"])
                for c in self.conns.values():
                    if not self.visible(c):
                        continue
                    g = c["geo"] or {}
                    w.writerow([c["name"], c["proto"], c["ip"], c["port"], c["host"], g.get("country", ""),
                                g.get("regionName", ""), g.get("city", ""), g.get("isp", ""), g.get("org", ""),
                                g.get("as", ""), g.get("hosting", ""), g.get("proxy", ""),
                                g.get("mobile", ""), int(time.time() - c["first"])])
            self.notify("Snapshot: " + path)
        except OSError as e:
            self.notify("Gagal simpan: %s" % e)

    # ============================================================== filter
    def rebuild_filter(self):
        S = self.S
        terms = []
        for tok in self.fvar.get().split():
            neg = False
            if tok[0] in "-!" and len(tok) > 1:
                neg, tok = True, tok[1:]
            k, v = "", tok
            if ":" in tok:
                kk, vv = tok.split(":", 1)
                if kk.lower() in SEARCH_KEYS and vv:
                    k, v = kk.lower(), vv
            terms.append((neg, k, v.lower()))
        protos = {"log"}
        if S["f_tcp"]:
            protos.add("tcp")
        if S["f_udp"]:
            protos.add("udp")
        vers = set()
        if S["f_v4"]:
            vers.add(4)
        if S["f_v6"]:
            vers.add(6)
        F = {"terms": terms, "protos": protos, "vers": vers, "ports": parse_ports(S["f_ports"]),
             "apps": set(self.sel_apps), "cc": set(self.sel_cc), "hosting": S["f_hosting"],
             "proxy": S["f_proxy"], "mobile": S["f_mobile"], "minage": S["f_minage"]}
        F["on"] = bool(terms or F["ports"] or F["apps"] or F["cc"] or len(protos) < 3 or len(vers) < 2
                       or F["hosting"] or F["proxy"] or F["mobile"] or F["minage"])
        self.F = F
        self.arc_dirty = True

    def term_ok(self, c, g, k, v):
        if k == "":
            return v in c["hay"]
        if k == "port":
            return any(lo <= c["port"] <= hi for lo, hi in parse_ports(v))
        if k == "flag":
            return bool(g.get(v)) if v in ("hosting", "proxy", "mobile") else False
        if k == "ver":
            return str(c["ver"]) == v.lstrip("v")
        if k == "app":
            h = c["name"]
        elif k == "ip":
            h = c["ip"]
        elif k == "host":
            h = c["host"]
        elif k in ("country", "cc"):
            h = "%s %s" % (g.get("country", ""), g.get("countryCode", ""))
        elif k == "city":
            h = g.get("city", "")
        elif k == "region":
            h = g.get("regionName", "")
        elif k == "isp":
            h = "%s %s" % (g.get("isp", ""), g.get("org", ""))
        elif k in ("as", "asn"):
            h = "%s %s" % (g.get("as", ""), g.get("asname", ""))
        elif k == "proto":
            h = c["proto"]
        else:
            h = ""
        return v in str(h).lower()

    def visible(self, c):
        F = self.F
        if not F["on"]:
            return True
        if c["proto"] not in F["protos"] or c["ver"] not in F["vers"]:
            return False
        if F["apps"] and c["name"] not in F["apps"]:
            return False
        if F["ports"] and not any(lo <= c["port"] <= hi for lo, hi in F["ports"]):
            return False
        g = c["geo"] or {}
        if F["cc"] and g.get("countryCode") not in F["cc"]:
            return False
        for key in ("hosting", "proxy", "mobile"):
            mode = F[key]
            if mode == 1 and not g.get(key):
                return False
            if mode == 2 and g.get(key):
                return False
        if F["minage"] and time.time() - c["first"] < F["minage"]:
            return False
        for neg, k, v in F["terms"]:
            if self.term_ok(c, g, k, v) == neg:
                return False
        return True

    def on_app_pick(self, _=None):
        self.sel_apps = {self.app_names[i] for i in self.app_lb.curselection() if i < len(self.app_names)}
        self.rebuild_filter()

    def on_cc_pick(self, _=None):
        self.sel_cc = {self.cc_keys[i][0] for i in self.cc_lb.curselection() if i < len(self.cc_keys)}
        self.rebuild_filter()

    # ======================================================== pilih IP
    def select_ip(self, ip, goto=True):
        self.sel_ip = ip
        self.update_detail()
        if goto:
            self.open_panel("ip")

    def on_ip_pick(self, _=None):
        sel = self.ip_list.curselection()
        if sel and sel[0] < len(self.ip_keys):
            self.select_ip(self.ip_keys[sel[0]], goto=False)

    def copy_ip(self):
        if self.sel_ip:
            self.clipboard_clear()
            self.clipboard_append(self.sel_ip)
            self.notify("IP disalin: " + self.sel_ip)

    def filter_ip(self):
        if self.sel_ip:
            self.fvar.set("ip:" + self.sel_ip)

    def focus_ip(self):
        for c in self.conns.values():
            if c["ip"] == self.sel_ip and c["geo"]:
                nx, ny = proj(c["geo"]["lon"], c["geo"]["lat"])
                z = 6.0
                cx, cy = self.clamp(z, nx, ny)
                self.tview = [z, cx, cy]
                return

    def clear_ip(self):
        self.sel_ip = None
        self.ip_list.selection_clear(0, "end")
        self.update_detail()
        self.arc_dirty = True

    # ======================================================== zoom / pan
    def basef(self):
        return max(100.0, min(self.W - 20.0, (self.H - 30.0) * 2.0))

    def clamp(self, z, cx, cy):
        S = self.basef() * z
        hx, hy = (self.W / 2.0) / S, self.H / S
        cx = 0.5 if hx >= 0.5 else min(max(cx, hx), 1 - hx)
        cy = 0.5 if hy >= 0.5 else min(max(cy, hy), 1 - hy)
        return cx, cy

    def sync_view(self, force=False):
        W = max(self.canvas.winfo_width(), 200)
        H = max(self.canvas.winfo_height(), 120)
        if (W, H) != (self.W, self.H):
            self.W, self.H = W, H
            self.exact_at = time.time() + 0.12
            self.arc_dirty = True
            force = True
        if force or self._v is None:
            z, cx, cy = self.view
            cx, cy = self.clamp(z, cx, cy)
            self.view = [z, cx, cy]
            tz, tcx, tcy = self.tview
            self.tview = [tz] + list(self.clamp(tz, tcx, tcy))
            self._v = (W / 2.0, H / 2.0, self.basef() * z, cx, cy)

    def xy(self, nx, ny):
        W2, H2, S, cx, cy = self._v
        return W2 + (nx - cx) * S, H2 + (ny - cy) * S * 0.5

    def unproj(self, x, y):
        W2, H2, S, cx, cy = self._v
        nx, ny = cx + (x - W2) / S, cy + (y - H2) / (S * 0.5)
        return nx * 360.0 - 180.0, 90.0 - ny * 180.0

    def set_view(self, z, cx, cy):
        z = min(max(z, ZMIN), ZMAX)
        cx, cy = self.clamp(z, cx, cy)
        W2, H2, S0, ocx, ocy = self._v
        self.view = [z, cx, cy]
        self.sync_view(force=True)
        S1 = self._v[2]
        r = S1 / S0
        if abs(r - 1) > 1e-9 or abs(ocx - cx) > 1e-9 or abs(ocy - cy) > 1e-9:
            self.canvas.scale("map", 0, 0, r, r)
            self.canvas.move("map", W2 * (1 - r) + (ocx - cx) * S1, H2 * (1 - r) + (ocy - cy) * S1 * 0.5)
            self.arc_dirty = True
            self.exact_at = time.time() + 0.25
            self.update_coord()

    def zoom_at(self, mx, my, f):
        tz, tcx, tcy = self.tview
        base = self.basef()
        nz = min(max(tz * f, ZMIN), ZMAX)
        S0, S1 = base * tz, base * nz
        nx = tcx + (mx - self.W / 2.0) / S0
        ny = tcy + (my - self.H / 2.0) / (S0 * 0.5)
        ncx = nx - (mx - self.W / 2.0) / S1
        ncy = ny - (my - self.H / 2.0) / (S1 * 0.5)
        self.tview = [nz] + list(self.clamp(nz, ncx, ncy))

    def pan_by(self, dx, dy):
        z, cx, cy = self.view
        S = self.basef() * z
        self.set_view(z, cx - dx / S, cy - dy / (S * 0.5))
        self.tview = list(self.view)

    def reset_view(self):
        self.tview = [1.0, 0.5, 0.5]

    def anim_view(self):
        z, cx, cy = self.view
        tz, tcx, tcy = self.tview
        if abs(z - tz) < 1e-4 * z and abs(cx - tcx) < 1e-6 and abs(cy - tcy) < 1e-6:
            if self.view != self.tview:
                self.set_view(tz, tcx, tcy)
            return
        k = 0.35
        self.set_view(z * (tz / z) ** k, cx + (tcx - cx) * k, cy + (tcy - cy) * k)

    def on_wheel(self, e):
        up = getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0
        self.zoom_at(e.x, e.y, 1.3 if up else 1 / 1.3)

    def on_press(self, e):
        b = self.dock_at(e.x, e.y)
        if b:                                   # klik di ikon dock: jangan mulai geser peta
            self._dockp, self._drag = b[4], None
            return
        self._dockp = None
        self._drag = [e.x, e.y, e.x, e.y, False]

    def on_drag(self, e):
        d = self._drag
        if not d:
            return
        if not d[4] and abs(e.x - d[0]) + abs(e.y - d[1]) > 4:
            d[4] = True
            self.canvas.config(cursor="fleur")
            self.canvas.delete("tip")
        if d[4]:
            self.pan_by(e.x - d[2], e.y - d[3])
            d[2], d[3] = e.x, e.y

    def on_release(self, e):
        if self._dockp:
            bid, self._dockp = self._dockp, None
            b = self.dock_at(e.x, e.y)
            if b and b[4] == bid:
                b[5]()
                self.draw_hud()
            return
        d, self._drag = self._drag, None
        self.canvas.config(cursor="crosshair")
        if d and not d[4]:
            near = self.endpoint_at(e.x, e.y)
            if near:
                self.select_ip(near[0]["ip"])

    def on_leave(self, _):
        self.canvas.delete("tip")
        self.mouse = None
        if self.dock_hover:
            self.dock_hover = None
            self.draw_hud()
        self.update_coord()

    def endpoint_at(self, x, y, r=12):
        out = []
        for c in self.conns.values():
            if c["pts"] and self.visible(c):
                ex, ey = self.xy(*c["pts"][-1])
                if (ex - x) ** 2 + (ey - y) ** 2 <= r * r:
                    out.append(c)
        return out

    def on_text_click(self, e):
        ln = int(self.text.index("@%d,%d" % (e.x, e.y)).split(".")[0])
        if ln in self.line_app:
            name = self.line_app[ln]
            self.sel_apps = set() if self.sel_apps == {name} else {name}
            self.rebuild_filter()
            self.fill_filter_lists(force=True)
        elif ln in self.line_ip:
            self.select_ip(self.line_ip[ln])

    # --------------------------------------------------------- thread latar
    def init_bg(self):
        try:
            if not os.path.exists(MAP_CACHE):
                os.makedirs(CACHE_DIR, exist_ok=True)
                req = urllib.request.Request(MAP_URL, headers={"User-Agent": "tracemap/3.0"})
                with urllib.request.urlopen(req, timeout=12) as r, open(MAP_CACHE, "wb") as f:
                    f.write(r.read())
            with open(MAP_CACHE, encoding="utf-8") as f:
                gj = json.load(f)
            rings = []
            for ft in gj.get("features", []):
                geom = ft.get("geometry") or {}
                polys = [geom["coordinates"]] if geom.get("type") == "Polygon" else \
                    geom["coordinates"] if geom.get("type") == "MultiPolygon" else []
                for poly in polys:
                    if poly:
                        pts = [proj(lo, la) for lo, la in poly[0]]
                        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                        rings.append((pts, min(xs), min(ys), max(xs), max(ys)))
            self.rings = rings
            self.map_dirty = True
        except Exception as e:
            self.static_error = "Peta dunia gagal dimuat (%s); pakai grid." % e.__class__.__name__
        if self.home is None:
            try:
                d = http_json(GEO_SELF)
                if d.get("status") == "success":
                    self.home = (d["lat"], d["lon"])
                    self.home_label = "%s, %s (%s)" % (d.get("city", "?"), d.get("country", "?"), d.get("query", "?"))
            except Exception:
                self.static_error = "Lokasi asal tak terdeteksi; pakai --home LAT,LON."
        else:
            self.home_label = "%.2f, %.2f (manual)" % self.home
        for c in list(self.conns.values()):
            c["pts"] = None
        self.arc_dirty = True

    def pname(self, pid):
        if pid is None:
            return "(sistem/root)"
        if pid not in self.pcache:
            try:
                self.pcache[pid] = psutil.Process(pid).name()
            except Exception:
                self.pcache[pid] = "?"
        return self.pcache[pid]

    def load_uidmap(self, adb):
        if time.time() - self.uid_at < 60 and self.uidmap:
            return self.uidmap
        self.uid_at = time.time()
        cmds = [["adb"] + (["-s", self.args.adb_serial] if self.args.adb_serial else []) +
                ["shell", "pm list packages -U"]] if adb else \
               [["pm", "list", "packages", "-U"], ["cmd", "package", "list", "packages", "-U"]]
        for cmd in cmds:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            except Exception:
                continue
            m = {}
            for line in r.stdout.splitlines():
                mm = re.match(r"package:(\S+)\s+uid:(\d+)", line.strip())
                if mm:
                    m.setdefault(int(mm.group(2)) % 100000, mm.group(1))
            if m:
                self.uidmap = m
                break
        return self.uidmap

    def src_psutil(self):
        out = []
        for c in psutil.net_connections(kind="inet"):
            if c.status == "ESTABLISHED" and c.raddr:
                out.append({"name": self.pname(c.pid), "ip": c.raddr.ip, "port": c.raddr.port,
                            "proto": "tcp", "host": ""})
        return out

    def src_proc(self, adb=False):
        return parse_proc(read_proc(adb, self.args.adb_serial), self.load_uidmap(adb))

    def src_rethink(self):
        if self.rethink_rows is None:
            self.rethink_rows = parse_rethink(self.args.rethink)
            if not self.rethink_rows:
                raise RuntimeError("Tidak ada IP publik terbaca dari file log.")
        return self.rethink_rows

    def collect(self):
        mode = self.args.source
        if mode == "rethink":
            self.src_label = "rethink log"
            return self.src_rethink()
        if mode == "adb":
            self.src_label = "adb"
            return self.src_proc(adb=True)
        if mode == "proc":
            self.src_label = "/proc/net"
            return self.src_proc()
        if mode == "psutil":
            self.src_label = "psutil"
            return self.src_psutil()
        first_err = None
        if psutil:
            try:
                r = self.src_psutil()
                if r:
                    self.src_label = "psutil"
                    return r
            except Exception as e:
                first_err = e
        try:
            self.src_label = "/proc/net"
            return self.src_proc()
        except Exception as e:
            if first_err is None and psutil:
                return []
            raise e

    def worker(self):
        while self.running:
            t0 = time.time()
            if self.paused:
                time.sleep(0.3)
                continue
            snap, need, hidden = [], set(), 0
            try:
                raw = self.collect()
                self.error = ""
            except PermissionError:
                raw = []
                self.error = "Android memblokir /proc/net. Pakai --source adb, root, atau --rethink FILE."
            except Exception as e:
                raw = []
                self.error = "%s: %s" % (e.__class__.__name__, str(e)[:110])
            for s in raw:
                ip = s["ip"]
                if not is_public(ip):
                    if not self.S["show_local"]:
                        hidden += 1
                        continue
                    snap.append({"name": s["name"], "ip": ip, "port": s["port"], "proto": s["proto"],
                                 "geo": None, "host": "", "local": True})
                    continue
                if not self.geo.has(ip):
                    need.add(ip)
                if s.get("host") and ip not in self.hosts:
                    self.hosts[ip] = s["host"]
                if self.S["rdns"] and ip not in self.hosts and ip not in self.pending:
                    self.pending.add(ip)
                    self.pool.submit(self._rdns_job, ip)
                g = self.geo.get(ip)
                snap.append({"name": s["name"], "ip": ip, "port": s["port"], "proto": s["proto"],
                             "geo": g, "host": self.hosts.get(ip) or (g or {}).get("reverse", ""),
                             "local": False})
            self.hidden_local = hidden
            if need:
                self.geo.resolve(need)
                self.geo.save()
            self.q.put(snap)
            time.sleep(max(0.1, self.S["interval"] - (time.time() - t0)))

    def _rdns_job(self, ip):
        try:
            self.hosts[ip] = socket.gethostbyaddr(ip)[0]
        except Exception:
            self.hosts[ip] = ""

    # ------------------------------------------------------------- data
    def update_hay(self, c):
        g = c["geo"] or {}
        c["hay"] = " ".join(str(x) for x in (
            c["name"], c["ip"], c["host"], c["proto"], c["port"], g.get("country", ""),
            g.get("countryCode", ""), g.get("regionName", ""), g.get("city", ""), g.get("isp", ""),
            g.get("org", ""), g.get("as", ""), g.get("asname", ""))).lower()

    def apply(self, snap):
        now = time.time()
        for s in snap:
            key = (s["name"], s["ip"], s["port"], s["proto"])
            c = self.conns.get(key)
            if c is None:
                c = {"name": s["name"], "ip": s["ip"], "port": s["port"], "proto": s["proto"],
                     "ver": 6 if ":" in s["ip"] else 4, "local": s["local"], "color": color_for(s["name"]),
                     "geo": None, "host": "", "pts": None, "seed": random.random(), "first": now,
                     "flash": 0.0, "logged": False, "hay": ""}
                self.conns[key] = c
                self.update_hay(c)
                self.arc_dirty = True
            c["last"] = now
            changed = False
            if s["geo"] and not c["geo"]:
                c["geo"] = s["geo"]
                changed = True
                self.arc_dirty = True
            if s["host"] and s["host"] != c["host"]:
                c["host"] = s["host"]
                changed = True
            if changed:
                self.update_hay(c)
            if self.logw and c["geo"] and not c["logged"]:
                g = c["geo"]
                self.logw.writerow([datetime.now().isoformat(timespec="seconds"), c["name"], c["proto"],
                                    c["ip"], c["port"], c["host"], g.get("country", ""),
                                    g.get("city", ""), g.get("isp", ""), g.get("as", "")])
                self._logf.flush()
                c["logged"] = True

    def expire(self):
        now = time.time()
        dead = [k for k, c in self.conns.items() if now - c["last"] > self.S["stale"]]
        for k in dead:
            del self.conns[k]
        if dead:
            self.arc_dirty = True

    def ensure_pts(self, c):
        if c["pts"] is None and c["geo"] and self.home:
            c["pts"] = make_arc(self.home[1], self.home[0], c["geo"]["lon"], c["geo"]["lat"])
            c["flash"] = time.time()
        return c["pts"]

    def ref_now(self):
        return self.pause_at if self.paused else time.time()

    def age_rgb(self, c, ref):
        """Hijau (baru) -> cyan (lama) berdasarkan umur; lalu -> merah saat koneksi mulai 'mati'
        (lama tak terlihat di scan). Semua transisi memakai easing halus."""
        S, A = self.S, self.AC
        t = (ref - c["first"] - S["age_hold"]) / max(0.1, float(S["age_fade"]))
        rgb = mix(A["new"], A["mid"], smooth(t))
        stale = max(0.5, float(S["stale"]))
        start = min(max(stale * S["age_dying"] / 100.0, S["interval"] * 1.3), stale * 0.9)
        d = (ref - c["last"] - start) / max(0.1, stale - start)
        if d > 0:
            rgb = mix(rgb, A["dead"], smooth(d))
        return rgb

    def col(self, c):
        if self.S["age_color"]:
            rgb = c.get("rgb")
            if rgb is None:
                rgb = c["rgb"] = self.age_rgb(c, self.ref_now())
            return rgb
        return c["color"] if self.S["appcolor"] else self.T["acc"]

    def recolor(self, force=False):
        """Perbarui warna umur tiap koneksi; item di kanvas hanya di-itemconfigure bila warnanya
        benar-benar berubah (murah, tidak perlu menggambar ulang semua garis)."""
        if not self.S["age_color"] or not self.conns:
            return
        now = time.time()
        if not force and now - self._rc_at < 0.2:
            return
        self._rc_at = now
        ref, cv, bg = self.ref_now(), self.canvas, self.T["bg"]
        for c in self.conns.values():
            rgb = self.age_rgb(c, ref)
            c["rgb"] = rgb
            hx = hexc(rgb)
            it = c.get("_it")
            if not it or hx == c.get("_hx"):
                continue
            c["_hx"] = hx
            glow_id, line_id, ring_id, core_id = it
            if glow_id:
                cv.itemconfigure(glow_id, fill=hexc(mix(bg, rgb, .14)))
            cv.itemconfigure(line_id, fill=hexc(mix(bg, rgb, .5)))
            cv.itemconfigure(ring_id, outline=hexc(mix(bg, rgb, .35)))
            cv.itemconfigure(core_id, fill=hx)

    # ------------------------------------------------------------ gambar
    def draw_map(self):
        self.map_dirty = False
        self.sync_view()
        cv, T, W, H = self.canvas, self.T, self.W, self.H
        cv.delete("map", "scan")
        W2, H2, S, cx, cy = self._v
        if self.S["grid"]:
            for i in range(-180, 181, 30):
                x1, y1 = self.xy((i + 180) / 360.0, 0)
                x2, y2 = self.xy((i + 180) / 360.0, 1)
                cv.create_line(x1, y1, x2, y2, fill=hexc(T["grid"]), tags="map")
            for i in range(-90, 91, 30):
                x1, y1 = self.xy(0, (90 - i) / 180.0)
                x2, y2 = self.xy(1, (90 - i) / 180.0)
                cv.create_line(x1, y1, x2, y2, fill=hexc(T["grid"]), tags="map")
        fx, fy = self.xy(0, 0)
        gx, gy = self.xy(1, 1)
        cv.create_rectangle(fx, fy, gx, gy, outline=hexc(T["dim"]), tags="map")
        land, edge = hexc(T["land"]), hexc(T["edge"])
        for pts, x0, y0, x1, y1 in self.rings:
            ax, ay = self.xy(x0, y0)
            bx, by = self.xy(x1, y1)
            if bx < -W or ax > 2 * W or by < -H or ay > 2 * H:
                continue
            flat = []
            for nx, ny in pts:
                flat.append(W2 + (nx - cx) * S)
                flat.append(H2 + (ny - cy) * S * 0.5)
            if len(flat) >= 6:
                cv.create_polygon(flat, fill=land, outline=edge, tags="map")
        if self.S["scan"]:
            col = hexc(mix(T["bg"], T["acc"], .06))
            for y in range(0, H, 4):
                cv.create_line(0, y, W, y, fill=col, tags="scan")
        cv.tag_lower("scan")
        cv.tag_lower("map")

    def draw_arcs(self):
        self.arc_dirty = False
        cv, T = self.canvas, self.T
        cv.delete("arc")
        labels = {}
        for c in self.conns.values():
            c["_it"] = None
        for c in self.conns.values():
            if not self.visible(c):
                continue
            pts = self.ensure_pts(c)
            if not pts:
                continue
            flat = []
            for nx, ny in pts:
                x, y = self.xy(nx, ny)
                flat += [x, y]
            col = self.col(c)
            dash = (3, 3) if c["proto"] == "udp" else None
            glow_id = None
            if self.S["glow"]:
                glow_id = cv.create_line(flat, fill=hexc(mix(T["bg"], col, .14)), width=5, smooth=True, tags="arc")
            line_id = cv.create_line(flat, fill=hexc(mix(T["bg"], col, .5)), width=1, smooth=True, dash=dash, tags="arc")
            ex, ey = flat[-2], flat[-1]
            ring_id = cv.create_oval(ex - 6, ey - 6, ex + 6, ey + 6, outline=hexc(mix(T["bg"], col, .35)), tags="arc")
            core_id = cv.create_oval(ex - 2.5, ey - 2.5, ex + 2.5, ey + 2.5, fill=hexc(col), outline="", tags="arc")
            c["_it"], c["_hx"] = (glow_id, line_id, ring_id, core_id), hexc(col)
            if self.S["labels"]:
                k = (int(ex / 8), int(ey / 8))
                if k not in labels:
                    labels[k] = 1
                    g = c["geo"]
                    cv.create_text(ex + 8, ey - 8, text="%s · %s" % (g.get("city") or g.get("countryCode", "?"), c["name"]),
                                   anchor="sw", fill=hexc(mix(T["acc"], T["bg"], .25)),
                                   font=("monospace", 8), tags="arc")

    def draw_dots(self, now):
        cv, T = self.canvas, self.T
        cv.delete("dot")
        S = self.S
        tail = int(S["tail"])
        sel_done = False
        for c in self.conns.values():
            pts = c["pts"]
            if not pts or not self.visible(c):
                continue
            col = self.col(c)
            phase = (now * 0.35 * S["speed"] + c["seed"]) % 1.0
            head = int(phase * (len(pts) - 1))
            for k in range(tail + 1):
                i = head - k * 2
                if i < 0:
                    break
                x, y = self.xy(*pts[i])
                r = max(1.0, 3.2 - k * 0.3)
                cc = mix(T["bg"], T["hi"] if k == 0 else col, max(0.1, 1 - k * 0.1))
                cv.create_oval(x - r, y - r, x + r, y + r, fill=hexc(cc), outline="", tags="dot")
            age = now - c["flash"]
            ex, ey = self.xy(*pts[-1])
            if age < 1.4:
                r = 4 + age * 26
                cv.create_oval(ex - r, ey - r, ex + r, ey + r,
                               outline=hexc(mix(col, T["bg"], age / 1.4)), width=2, tags="dot")
            if c["ip"] == self.sel_ip and not sel_done:
                sel_done = True
                a0, r = now * 2.0, 12
                cv.create_oval(ex - r, ey - r, ex + r, ey + r, outline=hexc(T["acc"]), dash=(4, 3), tags="dot")
                for k in range(4):
                    a = a0 + k * math.pi / 2
                    cv.create_line(ex + math.cos(a) * r, ey + math.sin(a) * r,
                                   ex + math.cos(a) * (r + 8), ey + math.sin(a) * (r + 8),
                                   fill=hexc(T["acc"]), width=2, tags="dot")
        if self.home:
            hx, hy = self.xy(*proj(self.home[1], self.home[0]))
            p = (now * 0.8) % 1.0
            r = 5 + p * 16
            cv.create_oval(hx - r, hy - r, hx + r, hy + r, outline=hexc(mix(T["hi"], T["bg"], p)), tags="dot")
            cv.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, fill=hexc(T["hi"]), outline="", tags="dot")

    def update_coord(self):
        cv = self.canvas
        cv.delete("coord")
        if self._v is None:
            return
        txt = "ZOOM x%.1f" % self.view[0]
        if self.mouse:
            lon, lat = self.unproj(*self.mouse)
            if -180 <= lon <= 180 and -90 <= lat <= 90:
                txt += "   LAT %.2f  LON %.2f" % (lat, lon)
        cv.create_text(self.W - 16, self.H - 12, text=txt, anchor="se", font=FONTB,
                       fill=hexc(self.T["acc"]), tags="coord")

    # ====================================================== HUD gaya "kaca"
    def rrect(self, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
               x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.canvas.create_polygon(pts, smooth=True, tags="hud", **kw)

    def glass(self, x0, y0, x1, y1, r=12):
        """Panel 'kaca': badan gelap + lingkaran cahaya lembut di tepi (efek tepian buram)."""
        T = self.T
        r = min(r, (y1 - y0) / 2.0, (x1 - x0) / 2.0)
        for grow, f in ((7, .035), (5, .055), (3, .08), (1, .11)):
            self.rrect(x0 - grow, y0 - grow, x1 + grow, y1 + grow, r + grow,
                       fill=hexc(mix(T["bg"], T["acc"], f)), outline="")
        self.rrect(x0, y0, x1, y1, r, fill=hexc(mix(T["bg"], T["acc"], .045)),
                   outline=hexc(mix(T["bg"], T["acc"], .34)))

    def icon(self, name, cx, cy, col):
        cv = self.canvas
        ln = dict(fill=col, width=2, capstyle="round", joinstyle="round", tags="hud")
        ov = dict(outline=col, fill="", width=2, tags="hud")
        if name in ("plus", "minus"):
            cv.create_line(cx - 7, cy, cx + 7, cy, **ln)
            if name == "plus":
                cv.create_line(cx, cy - 7, cx, cy + 7, **ln)
        elif name == "reset":
            cv.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, **ov)
            for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                cv.create_line(cx + dx * 6, cy + dy * 6, cx + dx * 10, cy + dy * 10, **ln)
        elif name == "panel":
            cv.create_rectangle(cx - 9, cy - 7, cx + 9, cy + 7, **ov)
            cv.create_line(cx + 2, cy - 7, cx + 2, cy + 7, **ln)
        elif name == "conn":
            for dy in (-6, 0, 6):
                cv.create_oval(cx - 9, cy + dy - 1.5, cx - 6, cy + dy + 1.5, fill=col, outline="", tags="hud")
                cv.create_line(cx - 3, cy + dy, cx + 9, cy + dy, **ln)
        elif name == "ip":
            cv.create_oval(cx - 8, cy - 8, cx + 8, cy + 8, **ov)
            cv.create_oval(cx - 3.5, cy - 8, cx + 3.5, cy + 8, **ov)
            cv.create_line(cx - 8, cy, cx + 8, cy, **ln)
        elif name == "filter":
            cv.create_polygon(cx - 9, cy - 7, cx + 9, cy - 7, cx + 2, cy + 1, cx + 2, cy + 8,
                              cx - 2, cy + 6, cx - 2, cy + 1, **ov)
        elif name == "gear":
            for k in range(8):
                a = k * math.pi / 4
                cv.create_line(cx + math.cos(a) * 6, cy + math.sin(a) * 6,
                               cx + math.cos(a) * 9.5, cy + math.sin(a) * 9.5,
                               fill=col, width=3, tags="hud")
            cv.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, **ov)
            cv.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill=col, outline="", tags="hud")
        elif name == "palette":      # ikon kuas (id "palette" dipertahankan agar daftar dock tidak berubah)
            cv.create_line(cx + 9, cy - 9, cx + 1, cy - 1, **ln)                  # gagang
            cv.create_polygon(cx + 1, cy - 1, cx + 4, cy + 2, cx - 2, cy + 8,
                              cx - 9, cy + 9, cx - 8, cy + 2, **ov)               # kepala kuas
        elif name == "pulse":
            cv.create_line(cx - 10, cy, cx - 5, cy, cx - 2, cy - 7, cx + 2, cy + 7, cx + 5, cy, cx + 10, cy, **ln)
        elif name == "search":
            cv.create_oval(cx - 7, cy - 7, cx + 3, cy + 3, **ov)
            cv.create_line(cx + 4, cy + 4, cx + 8, cy + 8, **ln)
        elif name == "pause":
            for dx in (-5, 2):
                cv.create_rectangle(cx + dx, cy - 7, cx + dx + 4, cy + 7, fill=col, outline="", tags="hud")
        elif name == "play":
            cv.create_polygon(cx - 5, cy - 8, cx + 8, cy, cx - 5, cy + 8, fill=col, outline="", tags="hud")
        elif name == "full":
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                cv.create_line(cx + sx * 4, cy + sy * 9, cx + sx * 9, cy + sy * 9,
                               cx + sx * 9, cy + sy * 4, **ln)

    def dbtn(self, bid, icon, cmd, label, x0, y0, x1, y1, active=False, tip="left"):
        T = self.T
        hov = self.dock_hover == bid
        if active or hov:
            self.rrect(x0, y0, x1, y1, 10, fill=hexc(mix(T["bg"], T["acc"], .30 if active else .16)), outline="")
        col = hexc(T["acc"] if active else (T["hi"] if hov else T["text"]))
        self.icon(icon, (x0 + x1) / 2.0, (y0 + y1) / 2.0, col)
        self.dock.append((x0, y0, x1, y1, bid, cmd, label, tip))

    def dock_at(self, x, y):
        for b in self.dock:
            if b[0] <= x <= b[2] and b[1] <= y <= b[3]:
                return b
        return None

    def chip(self, x, y, text, fg, font=None, h=24, anchor="w"):
        """Panel kaca kecil berisi teks; (x, y) = pojok kiri-atas. Mengembalikan lebar."""
        fm = self._fmb if font is FONTB else self._fm
        w = fm.measure(text) + 22
        self.glass(x, y, x + w, y + h, h / 2.0)
        self.canvas.create_text(x + 11, y + h / 2.0, anchor="w", text=text, fill=hexc(fg),
                                font=font or FONT, tags="hud")
        return w

    def draw_hud(self):
        cv, T = self.canvas, self.T
        # Ukur isi panel gulir SEBELUM menghapus item HUD. update_idletasks() di antara delete dan
        # gambar ulang membuat kanvas sempat tampil tanpa ikon (kedip).
        sfp = self.panels[self.open_pid].get("sf") if self.open_pid else None
        if sfp:
            sfp.inner.update_idletasks()
        cv.delete("hud")
        self.dock = []
        W, H = max(cv.winfo_width(), 200), max(cv.winfo_height(), 120)
        acc = hexc(T["acc"])
        L = 22
        for (x, y, sx, sy) in ((6, 6, 1, 1), (W - 6, 6, -1, 1), (6, H - 6, 1, -1), (W - 6, H - 6, -1, -1)):
            cv.create_line(x, y + sy * L, x, y, x + sx * L, y, fill=acc, width=2, tags="hud")

        # ---- tata letak: dock kiri (Koneksi, Setelan) | dock kanan (IP, Filter, Tema, Warna trafik)
        bs, pad, gap = 34, 5, 2
        dw = bs + 2 * pad
        op = self.open_pid
        left_op = op in LEFT_PANELS
        lx0, ly0 = 14, 14
        lx1 = lx0 + dw
        rx1 = W - 14
        rx0 = rx1 - dw
        ry0 = 14

        # geometri pop-up yang terbuka (kiri untuk Koneksi/Setelan, kanan untuk yang lain)
        pg = None
        if op:
            p = self.panels[op]
            cap = int(max(180, min(520, H - 14 - 84)))
            sf = p.get("sf")
            if sf:                                   # panel scroll: tinggi mengikuti isi
                ph_ = int(max(180, min(cap, sf.inner.winfo_reqheight() + 58)))
            else:
                ph_ = cap
            if left_op:
                gx0 = lx1 + 12
                pw_ = int(max(240, min(p["w"], rx0 - 12 - gx0)))
            else:
                pw_ = int(max(240, min(p["w"], rx0 - 12 - (lx1 + 12))))
                gx0 = rx0 - 12 - pw_
            pg = (gx0, 14, pw_, ph_)

        # zona bebas di tengah atas (judul / cari / status / notifikasi menghindari pop-up)
        fl, fr = lx1 + 14, rx0 - 14
        if pg:
            if left_op:
                fl = pg[0] + pg[2] + 14
            else:
                fr = pg[0] - 14
        cx = (fl + fr) / 2.0
        zone = fr - fl

        title = "TRACEMAP // sumber: %s | geo: %s" % (self.src_label, self.geo.mode)
        tw = self._fmb.measure(title) + 22
        if zone >= tw:
            self.chip(cx - tw / 2.0, 12, title, T["acc"], FONTB, 26)
        if zone >= 170:
            sw = max(170, min(300, zone))
            sx = cx - sw / 2.0
            self.glass(sx, 48, sx + sw, 76, 14)
            self.icon("search", sx + 17, 62, hexc(T["mute"]))
            cv.coords(self.search_item, sx + 32, 51)
            cv.itemconfigure(self.search_item, width=sw - 42, height=22, state="normal")
        else:
            cv.itemconfigure(self.search_item, state="hidden")
        chips = [text for on, text in ((self.paused, "|| JEDA"), (self.F["on"], "FILTER AKTIF")) if on]
        if chips:
            ws = [self._fmb.measure(t_) + 22 for t_ in chips]
            x = cx - (sum(ws) + 12 * (len(ws) - 1)) / 2.0
            for t_, w_ in zip(chips, ws):
                self.chip(x, 88, t_, T["warn"], FONTB)
                x += w_ + 12

        msg, t = self.notice
        if msg and time.time() - t < 5:
            mw = self._fm.measure(msg) + 30
            mx, my = cx - mw / 2.0, H - 34 - 42 - 26 - 28
            self.glass(mx, my, mx + mw, my + 28, 14)
            cv.create_text(cx, my + 14, text=msg, fill=hexc(T["ok"]), font=FONT, tags="hud")

        # ---- dock ikon: satu ikon = satu panel mengambang
        def draw_dock(items, x0, y0, tip):
            y1 = y0 + 2 * pad + len(items) * bs + (len(items) - 1) * gap
            self.glass(x0, y0, x0 + dw, y1, 16)
            y = y0 + pad
            for pid, ic, label in items:
                self.dbtn(pid, ic, (lambda p_=pid: self.open_tab(p_)), label,
                          x0 + pad, y, x0 + pad + bs, y + bs, op == pid, tip)
                y += bs + gap
            return y1

        ly1 = draw_dock((("conn", "conn", "Koneksi"), ("settings", "gear", "Setelan")), lx0, ly0, "right")
        ry1 = draw_dock((("ip", "ip", "Daftar IP"), ("filter", "filter", "Filter"),
                         ("theme", "palette", "Tema"), ("traffic", "pulse", "Warna trafik")),
                        rx0, ry0, "left")

        zitems = (("zin", "plus", lambda: self.zoom_at(self.W / 2.0, self.H / 2.0, 1.6), "Perbesar  (+)"),
                  ("zout", "minus", lambda: self.zoom_at(self.W / 2.0, self.H / 2.0, 1 / 1.6), "Perkecil  (-)"),
                  ("zrst", "reset", self.reset_view, "Reset zoom  (0)"))
        zh = 2 * pad + len(zitems) * bs + (len(zitems) - 1) * gap
        zx0, zy0 = rx0, ry1 + 14                   # zoom: di bawah dock kanan
        if zy0 + zh > H - 84:                      # layar pendek: pindah ke bawah dock kiri
            zx0, zy0 = lx0, ly1 + 14
        self.glass(zx0, zy0, zx0 + dw, zy0 + zh, 16)
        y = zy0 + pad
        for bid, ic, cmd, label in zitems:
            self.dbtn(bid, ic, cmd, label, zx0 + pad, y, zx0 + pad + bs, y + bs, False,
                      "left" if zx0 == rx0 else "right")
            y += bs + gap

        # ---- pop-up yang sedang terbuka (tepi kaca buram)
        for pid, p in self.panels.items():
            if pid != op:
                cv.itemconfigure(p["item"], state="hidden")
                p["geom"] = None
        if pg:
            p = self.panels[op]
            gx0, gy0, pw_, ph_ = pg
            self.glass(gx0, gy0, gx0 + pw_, gy0 + ph_, 14)
            if pg != p["geom"]:
                cv.coords(p["item"], gx0 + 6, gy0 + 6)
                cv.itemconfigure(p["item"], width=pw_ - 12, height=ph_ - 12)
                p["geom"] = pg
            cv.itemconfigure(p["item"], state="normal")

        # ---- tengah bawah: bar log trafik (jeda | kecepatan | grafik | legenda | layar penuh)
        bw, bh = min(W - 28, 580), 42
        bx0 = (W - bw) / 2.0
        bx1 = bx0 + bw
        by1 = H - 34
        by0 = by1 - bh
        self.glass(bx0, by0, bx1, by1, 18)
        self.dbtn("pause", "play" if self.paused else "pause", self.toggle_pause,
                  "Lanjut  (Spasi)" if self.paused else "Jeda  (Spasi)",
                  bx0 + 6, by0 + 4, bx0 + 6 + bs, by1 - 4, self.paused, "up")
        self.dbtn("full", "full", self.toggle_fullscreen, "Layar penuh  (F11)",
                  bx1 - 6 - bs, by0 + 4, bx1 - 6, by1 - 4, self._full, "up")
        tx = bx0 + 6 + bs + 12
        cy = (by0 + by1) / 2.0
        gx1 = bx1 - 6 - bs - 12
        if self.S["age_color"]:
            labs = (("baru", "new"), ("lama", "mid"), ("mati", "dead"))
            lw = sum(7 * len(l) + 24 for l, _ in labs)
            if gx1 - (tx + 110) - lw >= 90:         # legenda hanya bila ruang cukup
                xr = gx1
                for lab, key in reversed(labs):
                    w = 7 * len(lab) + 24
                    cv.create_oval(xr - w, cy - 4, xr - w + 8, cy + 4, fill=hexc(self.AC[key]),
                                   outline="", tags="hud")
                    cv.create_text(xr - w + 13, cy, anchor="w", text=lab, fill=hexc(T["mute"]),
                                   font=("monospace", 8), tags="hud")
                    xr -= w
                gx1 = xr - 8
        if self.hist:
            d, u = self.hist[-1]
            cv.create_text(tx, cy - 8, anchor="w", fill=hexc(T["down"]), font=FONT, text="v %s" % human(d), tags="hud")
            cv.create_text(tx, cy + 8, anchor="w", fill=hexc(T["up"]), font=FONT, text="^ %s" % human(u), tags="hud")
            sw = max(self._fm.measure("v %s" % human(d)), self._fm.measure("^ %s" % human(u))) + 14
            gx0, gy0, gy1 = tx + sw, by0 + 8, by1 - 8
            if gx1 - gx0 >= 50:
                peak = max(1.0, max(max(a, b) for a, b in self.hist))
                cv.create_line(gx0, gy1, gx1, gy1, fill=hexc(mix(T["bg"], T["acc"], .25)), tags="hud")
                for idx, colr in ((0, T["down"]), (1, T["up"])):
                    pts = []
                    for i, v in enumerate(self.hist):
                        pts += [gx0 + i * (gx1 - gx0) / 59.0, gy1 - v[idx] / peak * (gy1 - gy0)]
                    if len(self.hist) >= 2:
                        cv.create_line(pts, fill=hexc(colr), width=1.5, tags="hud")
        else:
            cv.create_text(tx, cy, anchor="w", fill=hexc(T["mute"]), font=FONT, text="menunggu data...", tags="hud")

        # ---- label ikon yang sedang disorot (muncul di sisi ikon)
        hb = next((b for b in self.dock if b[4] == self.dock_hover), None)
        if hb and not self.open_pid:       # panel terbuka menutupi label, jadi dilewati
            x0, y0, x1, y1, _bid, _cmd, label, tip = hb
            lw = self._fm.measure(label) + 22
            if tip == "up":
                lx0 = min(max((x0 + x1) / 2.0 - lw / 2.0, 10), W - lw - 10)
                ly0 = y0 - 40
            elif tip == "right":
                lx0, ly0 = x1 + 18, (y0 + y1) / 2.0 - 12
            else:
                lx0, ly0 = x0 - lw - 18, (y0 + y1) / 2.0 - 12
            self.glass(lx0, ly0, lx0 + lw, ly0 + 24, 12)
            cv.create_text(lx0 + 11, ly0 + 12, anchor="w", text=label, fill=hexc(T["text"]),
                           font=FONT, tags="hud")
        self.update_coord()

    def on_motion(self, e):
        self.mouse = (e.x, e.y)
        self.update_coord()
        if self._drag and self._drag[4]:
            return
        cv = self.canvas
        cv.delete("tip")
        hb = self.dock_at(e.x, e.y)
        hid = hb[4] if hb else None
        if hid != self.dock_hover:                 # sorot ikon dock di bawah kursor
            self.dock_hover = hid
            cv.config(cursor="hand2" if hid else "crosshair")
            self.draw_hud()
        if hb:
            return
        near = self.endpoint_at(e.x, e.y)
        if not near:
            return
        g = near[0]["geo"]
        flags = [n for n in ("hosting", "proxy", "mobile") if g.get(n)]
        lines = ["%s, %s, %s" % (g.get("city") or "?", g.get("regionName") or "?", g.get("country", "?")),
                 "%s  %s" % (g.get("as", ""), g.get("isp", "")),
                 ("[" + " ".join(f.upper() for f in flags) + "]") if flags else ""]
        lines = [x for x in lines if x.strip()]
        for c in near[:7]:
            lines.append("%s > %s:%d %s" % (c["name"], c["ip"], c["port"], c["host"]))
        if len(near) > 7:
            lines.append("+%d lagi" % (len(near) - 7))
        right = e.x > self.W - 380
        t = cv.create_text(e.x + (-14 if right else 14), e.y + 35, text="\n".join(lines),
                           anchor="ne" if right else "nw", fill=hexc(self.T["text"]),
                           font=FONT, tags="tip")
        bb = cv.bbox(t)
        r = cv.create_rectangle(bb[0] - 6, bb[1] - 4, bb[2] + 6, bb[3] + 4, fill=hexc(self.T["panel"]),
                                outline=hexc(self.col(near[0])), tags="tip")
        cv.tag_lower(r, t)

    def tick(self):
        if not self.running:
            return
        try:
            while True:
                snap = self.q.get_nowait()
                if not self.paused:
                    self.apply(snap)
        except queue.Empty:
            pass
        if not self.paused:
            self.expire()
        self.recolor()
        self.sync_view()
        self.anim_view()
        if self.exact_at and time.time() >= self.exact_at:
            self.exact_at = None
            self.map_dirty = True
        if self.map_dirty:
            self.draw_map()
            self.arc_dirty = True
        if self.arc_dirty:
            self.draw_arcs()
        self.draw_dots(time.time())
        cv = self.canvas
        wh = (cv.winfo_width(), cv.winfo_height())
        if wh != self._hud_wh:                     # ukuran berubah (panel dibuka/ditutup, dll)
            self._hud_wh = wh
            self.draw_hud()
        for tg in ("coord", "hud", "tip"):         # HUD selalu di atas garis & titik
            cv.tag_raise(tg)
        self.after(40, self.tick)

    # ------------------------------------------------------------- panel
    def settext(self, w, parts):
        y = w.yview()[0]
        w.config(state="normal")
        w.delete("1.0", "end")
        for t, tag in parts:
            if tag:
                w.insert("end", t, tag)
            else:
                w.insert("end", t)
        w.config(state="disabled")
        w.yview_moveto(y)

    def fill_filter_lists(self, force=False):
        names = sorted(set(c["name"] for c in self.conns.values()) | self.sel_apps)
        if force or names != self.app_names:
            self.app_names = names
            self.app_lb.delete(0, "end")
            for i, n in enumerate(names):
                self.app_lb.insert("end", n)
                if n in self.sel_apps:
                    self.app_lb.selection_set(i)
        cnt = collections.Counter()
        nm = {}
        for c in self.conns.values():
            g = c["geo"]
            if g:
                cc = g.get("countryCode", "??")
                cnt[cc] += 1
                nm[cc] = g.get("country", cc)
        keys = [(cc, "%s  %s (%d)" % (cc, nm.get(cc, cc), cnt.get(cc, 0)))
                for cc in sorted(set(cnt) | self.sel_cc)]
        if force or keys != self.cc_keys:
            self.cc_keys = keys
            self.cc_lb.delete(0, "end")
            for i, (cc, label) in enumerate(keys):
                self.cc_lb.insert("end", label)
                if cc in self.sel_cc:
                    self.cc_lb.selection_set(i)

    def update_detail(self):
        ip = self.sel_ip
        if not ip:
            self.settext(self.detail, [("Pilih IP dari daftar di atas, dari tab KONEKSI,\natau klik titik tujuan di peta.", "k")])
            return
        cs = [c for c in self.conns.values() if c["ip"] == ip]
        parts = [("%s\n" % ip, "h")]
        if not cs:
            parts.append(("\n(koneksi sudah putus)\n", "warn"))
            self.settext(self.detail, parts)
            return
        c0 = cs[0]
        g = c0["geo"] or {}

        def kv(k, v, tag="v"):
            if v not in ("", None):
                parts.append(("%-11s" % k, "k"))
                parts.append(("%s\n" % v, tag))
        kv("Versi", "IPv%d" % c0["ver"])
        if c0["local"]:
            kv("Jenis", "alamat lokal/privat (tanpa geolokasi)", "warn")
        else:
            kv("Host", c0["host"] or "(tidak ada reverse DNS)")
            if g:
                kv("Negara", "%s (%s)" % (g.get("country", ""), g.get("countryCode", "")))
                kv("Wilayah", g.get("regionName", ""))
                kv("Kota", ("%s %s" % (g.get("city", ""), g.get("zip", ""))).strip())
                kv("Koordinat", "%.4f, %.4f" % (g["lat"], g["lon"]))
                kv("Zona waktu", g.get("timezone", ""))
                if self.home:
                    d = haversine(self.home[0], self.home[1], g["lat"], g["lon"])
                    kv("Jarak", "%s km  (RTT teori min ~%.0f ms)" % (format(int(d), ","), d / 100.0 + 1))
                kv("ISP", g.get("isp", ""))
                kv("Organisasi", g.get("org", ""))
                kv("AS", ("%s  %s" % (g.get("as", ""), g.get("asname", ""))).strip())
                fl = [n for n in ("hosting", "proxy", "mobile") if g.get(n)]
                kv("Penanda", "  ".join(f.upper() for f in fl) if fl else "tidak ada",
                   "warn" if fl else "v")
            else:
                kv("Geolokasi", "sedang dicari...", "warn")
        parts.append(("\nKoneksi (%d):\n" % len(cs), "h"))
        for c in sorted(cs, key=lambda c: c["first"]):
            parts.append(("  %s " % c["proto"].upper(), "k"))
            parts.append(("%s :%d  umur %s\n" % (c["name"], c["port"], fmt_age(time.time() - c["first"])), "v"))
        self.settext(self.detail, parts)

    def refresh_panel(self):
        if not self.running:
            return
        cnt, now = net_counters(), time.time()
        if cnt and self._last_cnt:
            dt = max(0.2, now - self._last_cnt[0])
            self.hist.append((max(0, (cnt[0] - self._last_cnt[1]) / dt), max(0, (cnt[1] - self._last_cnt[2]) / dt)))
        if cnt:
            self._last_cnt = (now, cnt[0], cnt[1])

        vis = [c for c in self.conns.values() if self.visible(c)]
        groups, ccount = {}, collections.Counter()
        for c in vis:
            groups.setdefault(c["name"], []).append(c)
            if c["geo"]:
                ccount[c["geo"].get("countryCode") or c["geo"].get("country", "?")] += 1
        info = "Asal: %s\nKoneksi: %d/%d | App: %d | Negara: %d" % (
            self.home_label or "mendeteksi...", len(vis), len(self.conns), len(groups), len(ccount))
        if ccount:
            info += "\nTop: " + "  ".join("%s(%d)" % kv for kv in ccount.most_common(6))
        if self.hidden_local:
            info += "\nIP lokal disembunyikan: %d" % self.hidden_local
        err = self.error or self.static_error
        if err:
            info += "\n! " + err
        self.status.config(text=info)
        self.info_lbl.config(text="Sumber: %s\nGeo: %s\nWarna per app tetap RGB unik." % (self.src_label, self.geo.mode))

        # --- tab KONEKSI
        parts, self.line_app, self.line_ip, ln = [], {}, {}, 1
        for name, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            col = items[0]["color"]
            tag = "p_" + name
            if tag not in self.tag_cache:
                self.text.tag_configure(tag, foreground=hexc(col), font=("monospace", 10, "bold"))
                self.tag_cache.add(tag)
            mark = "> " if name in self.sel_apps else "* "
            parts.append(("%s%s  [%d]  rgb(%d,%d,%d)\n" % (mark, name, len(items), *col), tag))
            self.line_app[ln] = name
            ln += 1
            for c in sorted(items, key=lambda c: c["first"])[:8]:
                g = c["geo"]
                if c["local"]:
                    where = "lokal"
                else:
                    where = "%s, %s" % (g.get("city") or "?", g.get("country", "?")) if g else "mencari lokasi..."
                parts.append(("   %s %s:%d  %s\n" % (c["proto"].upper(), c["ip"], c["port"], where),
                              "sel" if c["ip"] == self.sel_ip else "dim"))
                self.line_ip[ln] = c["ip"]
                ln += 1
                extra = " · ".join(x for x in (c["host"], (g or {}).get("isp", "")) if x)
                if extra:
                    parts.append(("     -> %s\n" % extra, "host"))
                    self.line_ip[ln] = c["ip"]
                    ln += 1
            if len(items) > 8:
                parts.append(("   ... +%d lagi\n" % (len(items) - 8), "dim"))
                ln += 1
            parts.append(("\n", None))
            ln += 1
        self.settext(self.text, parts)

        # --- tab IP
        byip = collections.OrderedDict()
        for c in sorted(vis, key=lambda c: -(c["first"] and 1)):
            byip.setdefault(c["ip"], []).append(c)
        keys = sorted(byip, key=lambda ip: (-len(byip[ip]), ip))
        rows = []
        for ip in keys:
            g = byip[ip][0]["geo"] or {}
            rows.append("%-26s %-2s %2d %s" % (ip[:26], g.get("countryCode", "--"), len(byip[ip]),
                                                (g.get("isp") or g.get("org") or "")[:18]))
        if keys != self.ip_keys or rows != getattr(self, "_ip_rows", None):
            self.ip_keys, self._ip_rows = keys, rows
            self.ip_list.delete(0, "end")
            for i, r in enumerate(rows):
                self.ip_list.insert("end", r)
                if keys[i] == self.sel_ip:
                    self.ip_list.selection_set(i)
        self.update_detail()
        self.fill_filter_lists()
        self.draw_hud()
        self.after(1000, self.refresh_panel)


def parse_home(s):
    try:
        la, lo = s.split(",")
        return float(la), float(lo)
    except Exception:
        raise argparse.ArgumentTypeError("format: LAT,LON  contoh: -5.14,119.41")


def main():
    ap = argparse.ArgumentParser(description="TraceMap CYBER - peta trafik jaringan live")
    ap.add_argument("--source", choices=["auto", "psutil", "proc", "adb", "rethink"], default="auto")
    ap.add_argument("--rethink", metavar="FILE", help="file log RethinkDNS (csv/json/txt/zip)")
    ap.add_argument("--adb-serial", metavar="SERIAL", help="serial/host:port perangkat adb")
    ap.add_argument("--home", type=parse_home, default=None, help="lokasi asal LAT,LON")
    ap.add_argument("--mmdb", metavar="FILE", help="GeoLite2-City.mmdb (geolokasi offline)")
    ap.add_argument("--asn-mmdb", metavar="FILE", help="GeoLite2-ASN.mmdb (opsional, untuk AS/ISP offline)")
    ap.add_argument("--log", metavar="FILE", help="catat koneksi baru ke CSV")
    ap.add_argument("--no-rdns", action="store_true", help="matikan reverse DNS")
    ap.add_argument("--interval", type=float, default=None, help="detik antar scan (default 1.5 / dari JSON)")
    ap.add_argument("--panel", type=int, default=None, help="lebar panel Koneksi/IP (default 440 / dari JSON)")
    ap.add_argument("--config", metavar="FILE", help="file setelan JSON (default %s)" % CONFIG_PATH)
    ap.add_argument("--fullscreen", action="store_true")
    args = ap.parse_args()
    if args.rethink:
        args.source = "rethink"
    if args.source == "rethink" and not args.rethink:
        ap.error("--source rethink butuh --rethink FILE")
    if args.source == "psutil" and not psutil:
        ap.error("psutil belum terpasang: pip install psutil")
    if tk is None:
        sys.exit("Butuh tkinter (Termux: pkg install python-tkinter | Debian: apt install python3-tk)")
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        sys.exit("DISPLAY tidak ditemukan. Termux: jalankan `termux-x11 :0 &` lalu `export DISPLAY=:0`.")
    App(args).mainloop()


if __name__ == "__main__":
    main()
