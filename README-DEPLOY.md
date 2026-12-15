# Kamus Arab–Indonesia — Deploy Gratis di Render

## Isi
- `index.html`: antarmuka kamus
- `server.py`: Flask API perantara ke Qaamus
- `requirements.txt`: dependensi Python termasuk Gunicorn
- `render.yaml`: konfigurasi deploy Render

## Deploy
1. Ekstrak ZIP ini.
2. Upload ketiga file utama dan `render.yaml` ke sebuah repository GitHub.
3. Masuk ke https://render.com lalu pilih New > Blueprint.
4. Hubungkan repository GitHub tersebut.
5. Render akan membaca `render.yaml`; pilih deploy.
6. Setelah deploy selesai, buka URL `https://<nama-service>.onrender.com`.

## Catatan
- Paket ini menjalankan Flask melalui Gunicorn.
- Free Web Service Render tidur setelah 15 menit tanpa trafik; permintaan berikutnya dapat memerlukan sekitar satu menit untuk bangun.
- Cache `cache.json` disimpan di filesystem sementara, sehingga bisa hilang ketika service restart, redeploy, atau sleep.
- Uji endpoint dengan membuka `/api/cari?q=saya&hal=1`.
- Periksa izin penggunaan dan ketentuan Qaamus sebelum melayani banyak permintaan atau mendistribusikan hasil ekstraksi.
