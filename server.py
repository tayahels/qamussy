"""Server perantara kamus: mengambil hasil dari Qaamus.com (sumber: Kamus Al-Munawwir).

Cara pakai:
    pip install -r requirements.txt
    python server.py                 # lalu buka http://127.0.0.1:5000
    python server.py --test makan    # uji parser di terminal (Indonesia -> Arab)
    python server.py --test كتاب     # uji parser (Arab -> Indonesia)
"""
import json
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, send_from_directory

BASE = "https://www.qaamus.com"
HERE = Path(__file__).parent
CACHE_FILE = HERE / "cache.json"
CACHE_TTL = 7 * 24 * 3600      # simpan hasil 7 hari agar tidak membebani Qaamus
MIN_GAP = 1.5                  # jeda minimal (detik) antar permintaan ke Qaamus
UA = "KamusTugas/1.0 (proyek tugas kuliah; permintaan sedikit, ada cache)"
ARAB = re.compile(r"[\u0600-\u06FF]")

app = Flask(__name__, static_folder=None)
_lock = threading.Lock()
_last_call = 0.0
_cache = {}
if CACHE_FILE.exists():
    try:
        _cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        _cache = {}


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    hasil = {"tepat": None, "terkait": [], "total_halaman": 1}

    # Blok "Terjemah yang tepat": dibaca dari teks halaman agar tahan perubahan tag
    baris = [b for b in soup.get_text("\n", strip=True).split("\n") if b]
    mulai = next((i for i, b in enumerate(baris) if "terjemah yang tepat" in b.lower()), None)
    if mulai is not None:
        akhir = next((i for i in range(mulai + 1, len(baris))
                      if "terjemah yang berhubungan" in baris[i].lower()), len(baris))
        blok = baris[mulai + 1:akhir]
        idx = next((i for i, b in enumerate(blok) if b.lower().startswith("data diambil")), None)
        isi = blok[:idx] if idx is not None else blok
        sumber, halaman = "", ""
        if idx is not None:
            teks_sumber = " ".join(blok[idx:])
            m = re.search(r"dari\s+(.+?)\s+pada halaman\s*(\d+)", teks_sumber, re.I)
            if m:
                sumber, halaman = m.group(1).strip(), m.group(2)
            else:
                sumber = teks_sumber
        if isi:
            hasil["tepat"] = {
                "teks": isi[0],
                "latin": isi[1] if len(isi) > 1 else "",
                "sumber": sumber,
                "halaman": halaman,
            }

    # Tabel "Terjemah yang berhubungan": dua kolom, bahasa dideteksi dari huruf Arab
    tabel = soup.find("table")
    if tabel:
        for tr in tabel.find_all("tr"):
            td = tr.find_all("td")
            if len(td) < 2:
                continue
            a, b = td[0].get_text(" ", strip=True), td[1].get_text(" ", strip=True)
            if ARAB.search(a) and not ARAB.search(b):
                a, b = b, a
            hasil["terkait"].append({"id": a, "ar": b})

    # Jumlah halaman hasil dari tautan paginasi
    angka = [int(m.group(1)) for a in soup.find_all("a", href=True)
             if (m := re.search(r"/(?:indonesia-arab|arab-indonesia)/[^/]+/(\d+)$", a["href"]))]
    if angka:
        hasil["total_halaman"] = max(angka)
    return hasil


def ambil(arah, kata, hal):
    global _last_call
    kunci = f"{arah}|{kata}|{hal}"
    item = _cache.get(kunci)
    if item and time.time() - item["t"] < CACHE_TTL:
        return item["data"]
    with _lock:
        jeda = MIN_GAP - (time.time() - _last_call)
        if jeda > 0:
            time.sleep(jeda)
        url = f"{BASE}/{arah}/{quote_plus(kata)}/{hal}"
        r = requests.get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=10)
        _last_call = time.time()
    r.raise_for_status()
    data = parse(r.text)
    _cache[kunci] = {"t": time.time(), "data": data}
    try:
        CACHE_FILE.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data


@app.get("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.get("/api/cari")
def cari():
    q = request.args.get("q", "").strip()
    try:
        hal = min(max(int(request.args.get("hal", 1)), 1), 100)
    except ValueError:
        hal = 1
    if not q or len(q) > 60:
        return jsonify(error="Kata kosong atau terlalu panjang (maks. 60 karakter)."), 400
    arah = "arab-indonesia" if ARAB.search(q) else "indonesia-arab"
    try:
        data = ambil(arah, q, hal)
    except requests.RequestException as e:
        return jsonify(error=f"Gagal mengambil data dari Qaamus: {e}"), 502
    return jsonify(arah=arah, q=q, hal=hal, **data)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--test":
        kata = sys.argv[2]
        arah = "arab-indonesia" if ARAB.search(kata) else "indonesia-arab"
        print(json.dumps(ambil(arah, kata, 1), ensure_ascii=False, indent=2))
    else:
        app.run(host="127.0.0.1", port=5000)
