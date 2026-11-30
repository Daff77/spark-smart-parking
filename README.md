# Smart Parking Kampus UINSA

Prototipe lokal Flask, SQLite, dashboard dan simulator sesuai tahap integrasi awal pada [rancangan](Rancangan-Software-Smart-Parking.md). Semua aset dashboard dilayani dari aplikasi.

## Mulai di Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m server.app
```

Di Ubuntu gunakan `.venv/bin/python` setelah membuat lingkungan virtual. Buka [dashboard lokal](http://127.0.0.1:5000) di browser. Di terminal kedua, jalankan:

```powershell
.\.venv\Scripts\python simulator.py
```

Dari database kosong, urutan bawaan mengisi empat slot, menolak percobaan masuk kelima, lalu mengosongkan kembali. Untuk menahan keadaan tertentu, gunakan `python simulator.py --events masuk masuk`. Jalankan `python simulator.py --heartbeat-only` agar gerbang tetap aktif tanpa kendaraan. Setelah pengiriman berhenti selama 30 detik, dashboard menampilkan peringatan data lama. Menghentikan server menyebabkan peringatan koneksi terputus.

Jalankan satu simulator pada satu waktu. SQLite tersimpan di `instance/parking.sqlite3` dan digunakan lagi saat server restart. Untuk demo independen, set `PARKING_DB` ke path database baru sebelum memulai server. Gunakan database baru untuk menguji perubahan kapasitas di `config/parking.json`.

## Antarmuka lokal

| Metode dan rute | Hasil |
| --- | --- |
| `GET /` | Dashboard dengan polling setiap dua detik. |
| `GET /status` | Kuota, status gerbang, nomor urut, kebaruan perangkat dan kesiapan prediksi. |
| `GET /health` | 200 jika gerbang segar dan sinkron, 503 jika gerbang belum terlihat, tertinggal, atau penyimpanan gagal. Status model dicantumkan terpisah. |
| `POST /event` | Terima `masuk`, `keluar`, atau `heartbeat` melalui JSON. 200 untuk event valid atau replay identik, 400 untuk JSON/field invalid, 409 untuk konflik urutan/kuota, 413 untuk muatan terlalu besar, dan 415 untuk media type lain. |

Gunakan contoh JSON pada rancangan. Untuk database baru, kirim heartbeat bernomor event 0 dengan kuota awal dan jurnal berstatus `ok`. Basis data hanya mencatat event kendaraan sebagai riwayat. Status palang berasal dari heartbeat.

## Cakupan saat ini

Server membuka HTTP pada loopback secara bawaan untuk simulator lokal. Firmware ESP32 memakai profil HTTPS/JWT. Rekonsiliasi operator masih belum terintegrasi. CSS lokal memakai stylesheet proyek dan mengikuti tema sistem.

## Sambungkan ESP32

Ikuti [panduan HTTPS/JWT](deploy/README.md) dan [panduan firmware dan pinout](firmware/README.md). Gunakan database khusus perangkat agar baseline, urutan event, dan sesi heartbeat terpisah dari simulator.


## Prediksi Random Forest

Latih model sebelum memulai Flask atau mulai ulang Flask setelah pelatihan.

```powershell
python -m ml.train
```

Pelatihan menggunakan 28 hari pola kendaraan simulasi yang dapat direproduksi. Model tersimpan di `instance/model/occupancy.joblib` dan laporan di `instance/model/evaluation.json`. Laporan mencakup akurasi, precision, recall, F1 per kelas, confusion matrix, dan pembanding yang memakai kategori saat ini. Pengujian memakai 20% sampel terakhir menurut waktu. Sampel latih yang labelnya mencapai periode uji dikeluarkan. Gunakan hanya artefak joblib dari pelatihan tepercaya.

Mode biasa menunggu jendela riwayat lengkap setelah Flask dan gerbang tersambung. Untuk demo cepat di PowerShell, hentikan server lama lalu jalankan:

```powershell
$env:PARKING_SIMULATION_DEMO = "1"
python -m server.app
```

Jalankan simulator di terminal kedua. Panel langsung menampilkan prediksi, probabilitas masing-masing kelas, dan waktu target begitu status gerbang sinkron. Demo memakai hitungan event yang tersedia tanpa menunggu 30 menit dan memberi label eksplisit di dashboard. Hapus variabel dengan `Remove-Item Env:PARKING_SIMULATION_DEMO` untuk kembali ke mode biasa. Jalankan `python simulator.py --heartbeat-only` untuk mempertahankan koneksi setelah skenario kendaraan selesai.

Hasil uji bawaan mencapai akurasi 92,43% dan macro-F1 84,78% pada 1.611 sampel sintetis. Pembanding mencapai 91,06%. Laporkan ulang metrik setelah pengumpulan riwayat kendaraan yang sesungguhnya.
