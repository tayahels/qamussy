"""Server perantara kamus: mengambil hasil dari Qaamus.com (sumber: Kamus Al-Munawwir).

Cara pakai:
    pip install -r requirements.txt
    python server.py                 # lalu buka http://127.0.0.1:5000
    python server.py --test makan    # uji parser di terminal (Indonesia -> Arab)
    python server.py --test كتاب     # uji parser (Arab -> Indonesia)
"""
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from flask import Flask, Response, abort, jsonify, request, send_from_directory, stream_with_context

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


PDF_DIR = HERE / "pdf"
# ID file Google Drive (bagikan "Siapa saja yang memiliki link"). Server mengunduhnya SEKALI
# ke pdf/<jenis>.pdf, lalu menyajikannya dari disk (mendukung Range). Cocok untuk file puluhan MB.
# Kalau file pdf/<jenis>.pdf sudah ada, file itu yang dipakai dan Drive tidak disentuh.
PDF_DRIVE = {"arab-indonesia": "1uebtwab2VOHJWSdRb-2py-282MRYB2Xe"}
# Alternatif: tautan unduh langsung layanan lain (mis. Dropbox ?dl=1), diteruskan tanpa disimpan.
PDF_SUMBER = {"arab-indonesia": ""}
PDF_ADA = {"indonesia-arab", "arab-indonesia"}
_pdf_lock = threading.Lock()


def pastikan_lokal(jenis):
    """True bila pdf/<jenis>.pdf tersedia (mengunduh dari Drive sekali bila perlu)."""
    tujuan = PDF_DIR / f"{jenis}.pdf"
    if tujuan.exists() and tujuan.stat().st_size > 100_000:
        return True
    id_file = PDF_DRIVE.get(jenis)
    if not id_file:
        return False
    with _pdf_lock:
        if tujuan.exists() and tujuan.stat().st_size > 100_000:
            return True
        PDF_DIR.mkdir(exist_ok=True)
        sementara = tujuan.with_suffix(".part")
        r = requests.get("https://drive.usercontent.google.com/download",
                         params={"id": id_file, "export": "download", "confirm": "t"},
                         headers={"User-Agent": UA}, stream=True, timeout=60)
        try:
            r.raise_for_status()
            pertama = True
            with open(sementara, "wb") as f:
                for potong in r.iter_content(1 << 20):
                    if pertama:
                        if not potong.startswith(b"%PDF"):
                            raise ValueError("Respons Drive bukan PDF (periksa pengaturan berbagi atau kuota unduhan).")
                        pertama = False
                    f.write(potong)
            sementara.replace(tujuan)
        finally:
            r.close()
            if sementara.exists():
                sementara.unlink()
    return True


@app.get("/pdf/<jenis>.pdf")
def pdf(jenis):
    if jenis not in PDF_ADA:
        abort(404)
    try:
        if pastikan_lokal(jenis):
            return send_from_directory(PDF_DIR, f"{jenis}.pdf", conditional=True)
    except (requests.RequestException, ValueError, OSError) as e:
        app.logger.error("Gagal menyiapkan PDF %s: %s", jenis, e)
        abort(502)

    url = PDF_SUMBER.get(jenis)
    if not url:
        abort(404)
    # Server mengambil PDF dari layanan luar lalu meneruskannya ke browser (tanpa masalah CORS).
    h = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if "Range" in request.headers:
        h["Range"] = request.headers["Range"]
    try:
        up = requests.get(url, headers=h, stream=True, timeout=20)
    except requests.RequestException:
        abort(502)
    if up.status_code not in (200, 206):
        up.close()
        abort(502)
    kepala = {"Content-Type": "application/pdf"}
    for k in ("Content-Length", "Content-Range", "Accept-Ranges"):
        if k in up.headers:
            kepala[k] = up.headers[k]
    return Response(stream_with_context(up.iter_content(65536)),
                    status=up.status_code, headers=kepala)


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
    # Harakat dibuang agar pencarian "كِتَاب" dan "كتاب" sama
    kata = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", q) if arah == "arab-indonesia" else q
    try:
        data = ambil(arah, kata, hal)
    except requests.RequestException as e:
        return jsonify(error=f"Gagal mengambil data dari Qaamus: {e}"), 502
    return jsonify(arah=arah, q=q, hal=hal, **data)


def _pemanasan():
    """Unduh PDF di latar belakang saat server start, agar pembaca pertama tidak menunggu."""
    try:
        pastikan_lokal("arab-indonesia")
    except Exception as e:
        app.logger.warning("Pemanasan PDF gagal: %s", e)


if os.environ.get("PDF_WARMUP", "1") == "1" and "--test" not in sys.argv:
    threading.Thread(target=_pemanasan, daemon=True).start()


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--test":
        kata = sys.argv[2]
        arah = "arab-indonesia" if ARAB.search(kata) else "indonesia-arab"
        print(json.dumps(ambil(arah, kata, 1), ensure_ascii=False, indent=2))
    else:
        app.run(host="127.0.0.1", port=5000)
