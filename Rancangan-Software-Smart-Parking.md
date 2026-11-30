# Rancangan Perangkat Lunak Smart Parking Kampus UINSA

Rancangan implementasi dan pengujian ini mengacu pada SRS Smart Parking berbasis IoT dan Machine Learning v1.0, revisi 17 November 2026. Prototipe memiliki empat slot, satu jalur masuk, satu jalur keluar, dan satu palang servo bersama.

## 1. Arsitektur sistem

ESP32 mengelola palang dan kuota lokal. Flask menyimpan catatan kendaraan, menghitung prediksi, dan menyajikan dashboard. Browser pengguna dan petugas membaca satu sumber informasi lewat API Flask.

```mermaid
flowchart LR
    IR["Sensor IR masuk dan keluar"] --> ESP["ESP32 · kontrol gerbang dan jurnal lokal"]
    ESP --> HW["Servo, LCD 16×2, LED"]
    ESP -->|POST event dan heartbeat| TLS["Reverse proxy HTTPS"]
    WEB["Browser pengendara dan petugas"] -->|"GET / dan polling /status"| TLS
    TLS --> FLASK["Waitress + Flask · API dan dashboard"]
    FLASK --> DB[("SQLite · event, status, akun")]
    FLASK --> ML["Inferensi Random Forest"]
    DB --> TRAIN["Pelatihan offline · pandas dan scikit-learn"]
    TRAIN -->|Model dan metadata| ML
```

| Komponen | Tanggung jawab |
| --- | --- |
| Firmware Arduino C/C++ | Deteksi sensor, pembukaan palang, kuota lokal, LCD/LED, jurnal event, antrean kirim dan reconnect WiFi. |
| Flask + SQLite | Validasi dan otorisasi API, deduplikasi, transaksi pencatatan event, salinan status perangkat dan pemeriksaan kesehatan. |
| Modul prediksi Python | Membentuk fitur yang sama saat pelatihan dan inferensi, melatih model offline, memuat artefak dan menghasilkan probabilitas. |
| Dashboard HTML, JavaScript, Tailwind CSS | Membaca status setiap dua detik dan menyajikan informasi dalam satu halaman responsif. |
| Reverse proxy + Waitress | Mengakhiri TLS pada port 443 dan meneruskan permintaan ke Waitress yang hanya mendengarkan di loopback. Waitress melayani koneksi WSGI pada Windows dan Ubuntu. [Dokumentasi Flask tentang Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/) |

### Keputusan atas bagian SRS yang berbeda

| Bagian SRS | Keputusan rancangan |
| --- | --- |
| Bab 2.5 dan 3.4 memakai HTTP, sementara QR-6 sampai QR-8 mewajibkan pengamanan | HTTP pada LAN uji terisolasi menjadi profil integrasi awal. Profil penerimaan Bab 5 memakai HTTPS, JWT dan konfigurasi rahasia terpisah. Port 80 pada profil penerimaan menolak permintaan atau mengarahkan ke HTTPS. |
| Bab 3.4 menyebut `/data`, sedangkan UC-01 memakai `/status` | Flask `GET /status` menjadi kontrak utama dashboard. ESP32 dapat menyediakan `GET /` dan `GET /data` baca-saja pada profil uji lokal. Layanan HTTP lokal ESP32 dinonaktifkan pada profil penerimaan. |
| UC-04 dan UC-05 menyebut jalur masuk dan keluar, sedangkan pinout mencantumkan satu servo | Satu servo melayani dua arah pada prototipe. Satu siklus palang hanya memproses satu kendaraan. Bila dua permintaan siap bersamaan, jalur keluar diprioritaskan. |
| UC-04 dan UC-05 menahan palang dua detik, sementara QR-1 membatasi latensi dashboard | Pertahankan waktu buka dua detik dengan pewaktu `millis()` dan state machine. Pembacaan sensor, tampilan lokal, serta tugas jaringan berjalan selama palang terbuka. Kuota dikomit saat siklus tutup dimulai sesuai urutan use case. |
| Bab 2.4 menyebut CDN, sedangkan QR-10 mengusulkan aset lokal | Sajikan CSS hasil build Tailwind dan font dari server Flask agar dashboard berfungsi di LAN kampus tanpa internet. |
| SRS menetapkan empat slot dan QR-11 meminta kapasitas dapat dikonfigurasi | Empat menjadi nilai bawaan. Firmware, Flask, pipeline pelatihan dan dashboard memakai parameter kapasitas yang sama. |

## 2. Firmware gerbang

### Pemetaan perangkat

| Komponen | Pin / pengaturan | Perilaku |
| --- | --- | --- |
| IR masuk FC-51 | GPIO18, aktif LOW | Minta akses masuk saat objek terdeteksi. |
| IR keluar FC-51 | GPIO19, aktif LOW | Minta akses keluar saat objek terdeteksi. |
| Servo | GPIO25 | 0° buka, 90° tutup. |
| LED hijau | GPIO26 | Menyala selama tersedia slot dan siklus masuk sedang tidak aktif. |
| LED merah | GPIO27 | Menyala ketika parkir penuh atau selama siklus masuk. |
| LCD 16×2 I2C | GPIO21 SDA, GPIO22 SCL, alamat 0x27 | Baris 1 `Sisa Slot: X/4`. Baris 2 `Status: BUKA`, `Status: TUTUP`, atau `Parkir Penuh!` selama penolakan masuk. |

Saat perakitan, gunakan GND bersama, resistor 220–330 Ω pada setiap LED, catu servo terpisah dan jalur sinyal yang kompatibel dengan logika 3,3 V ESP32. Gunakan pengalih level I2C bila backpack LCD menarik jalur SDA/SCL ke 5 V. Kalibrasikan kedua FC-51 dengan mobil miniatur dan uji ketahanan pembacaan saat objek diam. Serial 115200 baud mencatat status jaringan serta kesalahan I2C. Inisialisasi ulang bus bila LCD gagal merespons.

### Siklus palang

| Keadaan | Pemicu | Tindakan |
| --- | --- | --- |
| Tutup | IR masuk aktif stabil dan kuota tersedia | Mulai siklus masuk, buka servo, nyalakan LED merah dan mulai pewaktu 2.000 ms. |
| Tutup | IR masuk aktif stabil dan kuota habis | Pertahankan palang tertutup dan tampilkan `Parkir Penuh!`. Tidak ada event kendaraan. |
| Tutup | IR keluar aktif stabil | Mulai siklus keluar dan buka servo selama 2.000 ms. |
| Buka | Waktu buka selesai | Perintahkan servo menutup. Tambah okupansi untuk masuk atau kurangi untuk keluar. Simpan kuota dan event dalam satu pembaruan jurnal, perbarui LCD/LED, lalu masukkan event ke antrean kirim. |
| Buka untuk keluar | Waktu habis dan okupansi sudah nol | Tutup palang, pertahankan kuota, catat anomali sensor secara lokal. Pembacaan ini tidak masuk riwayat kendaraan ML. |

Satu deteksi diterima setelah sinyal LOW stabil selama interval debounce yang dapat dikalibrasi. Sensor perlu kembali HIGH stabil untuk memicu kendaraan berikutnya. Selama palang sibuk, satu permintaan yang masih menunggu dapat dilayani setelah palang tutup jika sensornya masih aktif. SRS mengasumsikan mobil miniatur melintas satu per satu. Uji dengan mobil yang berhenti di depan sensor dan dengan kedua sensor aktif bersamaan.

### Pengiriman dan pemulihan koneksi

- Tugas jaringan terpisah dari loop sensor dan memakai timeout. ESP32 mengirim heartbeat setiap 10 detik dan segera ketika status palang berubah. Heartbeat menyertakan status palang, kuota lokal, nomor urut event terakhir dan kondisi jurnal. Gunakan pasangan `boot_seq` yang naik dan disimpan pada setiap restart, serta `heartbeat_seq` yang naik selama boot tersebut. Simpan hanya snapshot terbaru di antrean kirim. Saat pulih dari putus koneksi, kirim snapshot baru sebelum replay agar server mengetahui kuota yang perlu dikejar.
- Firmware memakai jurnal lokal persisten untuk okupansi dan event yang belum mendapat ACK. Setiap event kendaraan memperoleh `event_id` unik dan nomor urut yang terus naik setelah restart. Penyimpanan perlu memastikan kuota dan penambahan event tercatat sebagai satu unit. Uji pemutusan daya saat menulis jurnal dan sebelum ACK. [Dokumentasi Espressif tentang penyimpanan NVS](https://docs.espressif.com/projects/arduino-esp32/en/latest/tutorials/preferences.html)
- Kirim event kendaraan menurut urutan jurnal. Pada timeout, putus koneksi atau kegagalan sementara dari server, sambungkan ulang WiFi dan lakukan paling banyak tiga pengiriman ulang per rangkaian percobaan dengan ID yang sama. Setelahnya, pertahankan event dan mulai percobaan baru setelah koneksi pulih atau jeda upaya pengiriman berakhir. Hapus dari antrean setelah memperoleh ACK. Kesalahan autentikasi memicu pembaruan token. Jika jurnal penuh atau rusak, atau event terdepan ditolak permanen, laporkan gangguan melalui heartbeat dan LCD, tahan masuk, dan tetap layani keluar. Riwayat pada periode tersebut ditandai tidak lengkap.
- Saat mulai pertama kali, petugas menghitung kendaraan dan menyamakan baseline yang tersimpan pada ESP32 dan server. Saat restart, perangkat memulihkan jurnal. Simpan penanda sebelum servo dibuka dan hapus penanda bersama commit akhir siklus. Jika penanda masih ada saat restart, hasil lintasan fisik belum dapat dipastikan. Ketika terjadi kondisi itu, kesalahan jurnal atau selisih hitungan, petugas hentikan lintasan selama rekonsiliasi, arsipkan antrean bermasalah, hitung kendaraan secara fisik, dan catat baseline bertanggal serta nomor urut terakhir yang disepakati pada kedua sisi. Pilih nomor urut sekurang-kurangnya setinggi nomor yang pernah dialokasikan agar kiriman lama dapat ditolak dan event berikutnya memakai nomor setelah baseline. Operasi normal dilanjutkan setelah heartbeat mengonfirmasi keduanya sinkron.

## 3. API Flask dan penyimpanan

### Kontrak REST

| Metode dan rute | Akses pada profil penerimaan | Respons |
| --- | --- | --- |
| `GET /` | Pengguna LAN | Halaman HTML dashboard. |
| `GET /status` | Pengguna LAN | JSON kapasitas, okupansi, kuota, status palang, kebaruan data perangkat dan prediksi. |
| `POST /event` | JWT peran `device` | Menerima `masuk`, `keluar`, atau `heartbeat`. Mengembalikan 200 untuk pesan yang diterima, termasuk kiriman ulang event yang identik. |
| `GET /health` | Pemantau layanan LAN | 200 jika penyimpanan, model dan koneksi perangkat sehat. Fase pemanasan terjadwal boleh berstatus 200. Kembalikan 503 jika penyimpanan gagal, model tidak dapat dimuat, atau perangkat tidak segar atau tidak sinkron pada jam operasional. |
| `POST /login` | Pengelola dengan kredensial | Terima `username` dan `password`, lalu kembalikan JWT dan `expires_in` dalam detik. |
| `POST /device/token` | Kredensial perangkat yang diprovisi | Terima `device_id` dan `provisioning_secret` melalui HTTPS, lalu terbitkan JWT perangkat berumur pendek. |
| `GET /data` di ESP32 | Profil uji lokal | JSON ringan berisi `available`, `occupied`, `gate`, dan `occupied_slots`. Array terakhir berisi nomor kotak indikator, misalnya `[1,2]` untuk dua slot terisi. |

Contoh event masuk, setelah palang mulai menutup. `occurred_at` menggunakan waktu UTC dari ESP32 yang sudah tersinkron. Flask menambahkan `received_at` dan memakai waktu penerimaan untuk memantau koneksi. Jika jam ESP32 belum sinkron, kirim `occurred_at: null`, simpan event untuk pemulihan kuota dan tandai jendela fitur terkait sebagai tidak valid.

```json
{
  "type": "masuk",
  "device_id": "gate-01",
  "event_id": "gate-01-000042",
  "event_seq": 42,
  "occurred_at": "2026-11-30T03:14:00Z",
  "available": 2,
  "gate": "Closed"
}
```

Contoh heartbeat. `event_seq` menunjuk event kendaraan terakhir pada firmware. `journal_state` bernilai `ok` atau `fault`. Heartbeat dapat dikirim ketika sensor menggerakkan palang.

```json
{
  "type": "heartbeat",
  "device_id": "gate-01",
  "event_seq": 42,
  "boot_seq": 3,
  "heartbeat_seq": 18,
  "journal_state": "ok",
  "occurred_at": "2026-11-30T03:14:10Z",
  "available": 2,
  "gate": "Closed"
}
```

Contoh ACK event. `duplicate` bernilai `true` pada pengiriman ulang event yang identik. Untuk ACK heartbeat, `event_id` bernilai `null`.

```json
{"accepted": true, "event_id": "gate-01-000042", "duplicate": false}
```

Contoh respons `GET /health` saat sistem beroperasi normal.

```json
{"status":"ok","storage":"ok","device":"online","model":"ready"}
```

Contoh `GET /status` dengan angka ilustrasi. Waktu prediksi dan status perangkat menggunakan UTC pada API dan WIB pada UI.

```json
{
  "capacity": 4,
  "occupied": 2,
  "available": 2,
  "gate": "Closed",
  "last_event_seq": 42,
  "device": {
    "state": "online",
    "last_seen_at": "2026-11-30T03:14:10Z"
  },
  "prediction": {
    "state": "ready",
    "category": "hampir_penuh",
    "probabilities": {"tersedia": 0.16, "hampir_penuh": 0.63, "penuh": 0.21},
    "horizon_minutes": 30,
    "updated_at": "2026-11-30T03:14:00Z",
    "target_at": "2026-11-30T03:44:00Z"
  }
}
```

Saat belum ada baseline perangkat, kuota dan status palang bernilai `null` dan `device.state` bernilai `awaiting_device`. Setelah lebih dari 30 detik tanpa kontak, gunakan `stale` dengan snapshot terakhir dan waktu penerimaannya. Gunakan `out_of_sync` jika snapshot menunjukkan nomor urut belum tersusul atau kuota berbeda pada nomor urut yang sama. Jika model hilang, belum melalui pemanasan, riwayat tidak utuh, atau perangkat bermasalah, gunakan `prediction.state = "unavailable"` dengan `reason` dan nilai prediksi `null`. Cegah cache pada status yang dipolling.

### Validasi, transaksi dan tabel

1. Terima JSON dengan tipe event yang dikenali, kuota integer 0 sampai kapasitas, nilai palang `Open` atau `Closed`, identitas perangkat sesuai token, serta nomor urut yang valid. JSON rusak atau field tidak valid menerima 400. Media type selain JSON menerima 415. Gunakan bentuk kesalahan seperti `{"error":{"code":"invalid_event","message":"Jenis event tidak dikenal"}}`.
2. Periksa duplikat sebelum memeriksa urutan. ID dan payload identik mengembalikan ACK tanpa menghitung ulang kuota. Gunakan 409 untuk ID yang dipakai dengan payload berbeda, lompatan nomor urut, atau kuota yang tidak konsisten dengan arah event dan baseline.
3. Tulis event dan status perangkat dalam satu transaksi. Gunakan penyimpanan SQLite dengan WAL dan indeks waktu kejadian. Lepas transaksi sebelum inferensi. Setelah commit, hitung prediksi sebelum mengirim ACK untuk event normal. Publikasikan hasil jika versi okupansi masih berlaku dan waktu evaluasinya lebih baru daripada hasil yang tersimpan. Selama inferensi, API hanya memasangkan okupansi dengan prediksi dari versi yang sama. Jika inferensi gagal, event tetap mendapat ACK dan API status melaporkan prediksi belum tersedia.
4. Setiap pesan yang diterima memperbarui `last_seen_at` berdasarkan jam server. Hanya heartbeat dengan pasangan urutan lebih baru yang dapat mengganti snapshot palang dan kondisi jurnal. Heartbeat menyimpan snapshot kuota pembanding tanpa menambah baris riwayat kendaraan atau mengubah kuota terkonfirmasi. Event backlog memperbarui kuota menurut urutan. Jika nomor event pada heartbeat lebih tinggi, status tetap `out_of_sync` sampai replay mencapai nomor tersebut dan kuota hasil replay sesuai dengan snapshot. Penanda gangguan atau ketidaksesuaian pada nomor urut yang sama memerlukan rekonsiliasi petugas.

| Tabel | Kolom dan aturan utama |
| --- | --- |
| `vehicle_events` | `device_id`, `event_id`, `event_seq`, `type`, `occurred_at`, `received_at`, `occupied_after`, `time_quality`. Unik pada pasangan perangkat dengan ID event dan pada pasangan perangkat dengan nomor urut. Indeks `occurred_at`. |
| `gate_state` | `device_id` sebagai kunci, `occupied`, `last_event_seq`, `last_seen_at`, status serta waktu observasi palang, dan pasangan urutan, kondisi jurnal, nomor event serta kuota dari heartbeat terakhir. |
| `occupancy_baselines` | `device_id`, `effective_at`, `occupied`, `event_seq`, `reason`. Mencatat awal operasi dan rekonsiliasi lapangan. |
| `observation_gaps` | `device_id`, awal dan akhir interval yang diragukan, alasan, dan status verifikasi. Tutup celah jika replay membuktikan urutan lengkap, waktu valid dan kuota sesuai. |
| `users`, `devices`, `login_attempts` | Nama pengguna, peran, hash kata sandi, hash rahasia per perangkat, status pencabutan dan waktu berakhir penguncian login. |

Model dan snapshot prediksi berada di memori Flask. Satu proses dengan beberapa thread melayani dashboard dan menjalankan satu penjadwal prediksi. Setelah restart, muat status dari SQLite. Gunakan log berlevel INFO, WARNING dan ERROR dengan stempel waktu, ID korelasi event, durasi dan hasil pemrosesan. Rahasia, JWT dan kata sandi dikecualikan dari log. Data kendaraan terdiri dari arah, waktu dan jumlah.

## 4. Prediksi okupansi 30 menit

**Data.** Kumpulkan minimal tujuh hari operasi prototipe atau data simulasi berpola. Simpan baseline awal, cap waktu event valid, dan interval pengamatan yang diketahui. Ketika perangkat atau server putus, buka celah pengamatan sejak kontak terakhir. Replay dapat memulihkan interval jika tidak ada event hilang, jam perangkat valid dan snapshot akhirnya cocok. Waktu kejadian yang tidak diketahui, kerusakan jurnal atau rekonsiliasi menutup periode data valid hingga baseline berikutnya yang bisa diverifikasi. Buat sampel pada kisi waktu lima menit, termasuk interval tanpa kendaraan. Keluarkan sampel jika jendela fitur atau horizon label melintasi periode riwayat yang tidak lengkap. Laporkan hasil simulasi terpisah dari hasil data kendaraan miniatur.

| Masukan pada waktu `t` | Pembentukan |
| --- | --- |
| `hour`, `weekday` | Jam 0–23 dan hari 0–6 (Senin = 0) dalam zona `Asia/Jakarta`. |
| `occupied_now` | Okupansi sesudah semua event valid sampai `t`. |
| `entries_last_30m`, `exits_last_30m` | Jumlah event tiap arah dalam interval `(t − 30 menit, t]`. |
| Label | Hitung sisa slot sesudah semua event sampai `t + 30 menit`. |

| Kode kelas | Label dashboard | Sisa slot pada horizon |
| --- | --- | --- |
| `tersedia` | Tersedia | Dua atau lebih. |
| `hampir_penuh` | Hampir Penuh | Tepat satu. |
| `penuh` | Penuh | Nol. |

1. Urutkan sampel secara kronologis dan sisihkan 20% terakhir sebagai data uji. Dari bagian latih, buang sampel yang horizon labelnya mencapai atau melewati waktu pertama data uji. Bila memakai validasi silang untuk menyetel model, gunakan pembagian kronologis dengan jeda minimal satu horizon label. Data uji tetap disisihkan sampai evaluasi akhir. [Dokumentasi scikit-learn tentang TimeSeriesSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)
2. Latih `RandomForestClassifier` dengan seed tetap. Laporkan akurasi, precision, recall, F1 per kelas dan macro-F1, jumlah sampel per kelas serta confusion matrix. Sertakan pembanding yang mengasumsikan kategori sekarang akan bertahan 30 menit. QR-2 mensyaratkan akurasi minimal 80%, dengan target 90%. Jika kelas tertentu tidak muncul pada data latih atau data uji, laporkan keterbatasan cakupannya dan kumpulkan data tambahan.
3. Simpan model tepercaya dalam `.joblib` dan metadata yang berisi urutan fitur, daftar kelas, zona waktu, kapasitas, ambang kategori, horizon, versi scikit-learn, rentang data pelatihan dan hasil evaluasi. Flask memeriksa kecocokan konfigurasi dan versi sebelum memuat model. [Dokumentasi scikit-learn tentang penyimpanan model](https://scikit-learn.org/stable/model_persistence.html)
4. Hitung ulang prediksi setiap event kendaraan yang valid dan paling lambat setiap lima menit pada operasi normal. Pada setiap inferensi, gunakan jendela yang berakhir di waktu evaluasi, termasuk ketika event tertunda selesai dikirim. Petakan `predict_proba` menggunakan `classes_` dan kirim waktu pembaruan serta waktu target. Tampilkan **Prediksi belum tersedia** selama 30 menit pertama sejak Flask berjalan, atau selama jendela data belum lengkap, status perangkat tidak segar, atau artefak model gagal dimuat.

## 5. Dashboard dan panduan pembacaan

Ikuti hierarki contoh dashboard SRS. Header **Smart Parking Kampus UINSA** menampilkan status koneksi Flask. Ringkasan berisi **Total Slot**, **Slot Kosong**, **Slot Terisi** dan **Status Gerbang**. Angka slot kosong mendapat penekanan visual karena paling dibutuhkan pengendara. Panel berikutnya menampilkan empat kotak agregat dengan label **Kosong** atau **Terisi**, masing-masing hijau atau merah. Urutan kotak sekadar menunjukkan jumlah.

Panel **Prediksi Okupansi 30 Menit ke Depan** menampilkan kategori hasil model, probabilitas ketiga kelas, waktu pembaruan dan waktu target dalam WIB. Pada layar sempit, susun indikator kapasitas dan panel prediksi secara vertikal. Warna selalu disertai teks. Sampaikan perubahan status koneksi lewat status aksesibel dan hindari pembacaan ulang otomatis pada setiap polling yang hasilnya sama.

| Kondisi | Perilaku dashboard |
| --- | --- |
| Memuat data pertama | Tampilkan “Memuat status parkir…” dan tanda kosong untuk kuota. |
| Respons API berhasil dan ESP32 segar | Tampilkan “Server online”, ringkasan terbaru dan status prediksi yang tersedia. |
| Server merespons tetapi ESP32 berhenti mengirim data lebih dari 30 detik | Tampilkan “Data parkir tidak terbaru” dan waktu kontak terakhir. Tandai angka lama sebagai catatan terakhir. |
| ESP32 belum terlihat atau kuota belum sinkron | Tampilkan “Menunggu data gerbang” atau “Data gerbang sedang disinkronkan” sesuai status API. |
| Polling gagal atau timeout | Tampilkan “Koneksi ke Server Terputus”. Tandai snapshot lama dan pulihkan tampilan setelah respons valid kembali. |
| Data okupansi tersedia, prediksi belum siap | Tampilkan angka kuota bersama pesan “Prediksi belum tersedia”. |

Pengguna membuka URL Flask pada jaringan kampus melalui browser. JavaScript mengambil `GET /status` setiap dua detik dengan timeout dan maksimal satu permintaan aktif. Dashboard menampilkan status palang dari perangkat. Karena siklus buka berlangsung dua detik, pengujian status harus membedakan snapshot dari transisi fisik yang dapat terjadi di antara dua polling.

## 6. Konfigurasi, pengamanan dan operasi

- **Konfigurasi bersama.** Simpan di `config/parking.json` dengan kapasitas 4, horizon prediksi 30 menit, jendela fitur 30 menit, batas kategori 2/1/0 berdasarkan sisa slot, heartbeat 10 detik, stale 30 detik, polling 2 detik, refresh prediksi 5 menit, dan jam operasi 07.00–17.00 WIB. Gunakan daftar pin dan durasi servo dari konfigurasi firmware. Hasilkan konstanta firmware dari konfigurasi bersama saat build agar kapasitas dan interval konsisten. Simpan alamat server pada konfigurasi perangkat. Koordinasikan perubahan kapasitas dengan baseline baru atau migrasi terverifikasi, lalu latih ulang model dengan konfigurasi baru.
- **TLS.** Pada profil penerimaan gunakan HTTPS dengan TLS 1.2 sebagai minimum. Instal CA tepercaya pada ESP32 dan browser uji, dan gunakan nama atau IP yang cocok dengan sertifikat server. Sinkronkan jam perangkat sebelum validasi sertifikat dan JWT. Batasi port Waitress ke loopback. [Dokumentasi Flask tentang terminasi TLS melalui reverse proxy](https://flask.palletsprojects.com/en/stable/deploying/apache-httpd/)
- **Akses.** Validasi tanda tangan HS256, algoritma yang diizinkan, `exp`, `sub` dan peran JWT. Gunakan secret acak minimal 32 karakter dari variabel lingkungan. JWT akses pengguna dan perangkat berlaku maksimal 60 menit. Perangkat meminta token baru sebelum kedaluwarsa menggunakan kredensial unik hasil provisioning. Token tidak valid atau hilang menerima 401. Peran yang tidak sesuai menerima 403. Pencabutan perangkat diperiksa server pada setiap pengiriman event.
- **Kredensial.** Simpan hash kata sandi pengguna dengan Argon2id atau bcrypt. Setelah lima upaya login gagal berturut-turut, kunci akun sementara selama lima menit dan kembalikan 429 pada upaya saat terkunci. Simpan rahasia WiFi dan perangkat di `secrets.h` yang dikecualikan Git atau di NVS. Gunakan WiFi 2,4 GHz dengan WPA2-PSK atau lebih tinggi dan kata sandi minimal 12 karakter. Palang hanya menerima pemicu dari IR lokal. Pengelola menjalankan provisioning, pencabutan perangkat, dan perubahan konfigurasi lewat CLI lokal terbatas.
- **Pemulihan layanan.** Kelola proses Flask/Waitress dengan pemulihan otomatis melalui Windows Service atau systemd di Ubuntu. Pantau `/health` setiap 60 detik pada jam operasional. Cadangkan SQLite dengan mekanisme backup yang konsisten dan simpan konfigurasi serta metadata model bersama catatan rilis.

Struktur Git yang diusulkan untuk implementasi.

```text
firmware/       Arduino sketch, konfigurasi pin, contoh secrets.h tanpa nilai
server/         Flask, akses SQLite, autentikasi, skema, penjadwal
ml/             Pembentukan fitur bersama, pelatihan, evaluasi, inferensi
dashboard/      Template HTML, JavaScript, hasil build Tailwind, font lokal
config/         Konfigurasi dan contoh konfigurasi nonrahasia
tests/          Uji logika inti, kontrak API dan skrip pengukuran LAN
docs/           Panduan dashboard, instalasi/kalibrasi dan referensi REST API
requirements.txt
README.md
```

README implementasi mencatat cara instalasi Windows dan Ubuntu, Python 3.10 atau lebih baru, dependensi yang dipin, build Arduino IDE dengan versi board dan pustaka yang lulus uji, pengisian konfigurasi, pelatihan model, dan cara menjalankan server serta dashboard.

## 7. Keterlacakan kebutuhan dan penerimaan

| SRS | Bagian rancangan | Bukti penerimaan yang perlu dikumpulkan |
| --- | --- | --- |
| UC-01 | §3, §5 | Browser menampilkan angka dan prediksi terbaru setelah event, peringatan setelah server putus, lalu pulih saat server aktif. |
| UC-02 | §2, §3 | Uji pesan tidak valid, WiFi putus, ACK hilang, pengiriman ulang identik, heartbeat terlambat, replay, jurnal penuh, dan listrik putus saat palang terbuka atau saat commit. Kuota berubah sekali per event yang terverifikasi. Periksa rekonsiliasi saat terjadi selisih. |
| UC-03 | §3, §4 | Dataset dengan rentang pengamatan terdokumentasi, model Random Forest, hasil evaluasi kronologis, prediksi setelah event dan kondisi tanpa model atau tanpa sejarah yang cukup. |
| UC-04 | §2 | Kendaraan masuk diterima saat tersedia, palang membuka dua detik, kuota turun sekali. Saat penuh, palang tetap tutup dan pesan LCD muncul. |
| UC-05 | §2 | Kendaraan keluar saat penuh menambah kuota. Saat okupansi nol, palang tetap membuka untuk keluar dan kuota tetap di batas kapasitas. |
| UC-06 | §2 | LCD dan LED berubah pada siklus buka, tutup, penuh dan kembali tersedia. Putuskan LCD untuk menguji pemulihan I2C tanpa menghentikan kontrol gerbang. |
| QR-1 | §2–§5 | Ukur dari deteksi IR hingga angka dan prediksi berubah di browser pada LAN. Batas 5 detik, target 3 detik. Uji fase polling tepat setelah pembacaan sebelumnya. |
| QR-2 | §4 | Akurasi minimal 80%, target 90%, pada 20% data kronologis terakhir. Sertakan precision, recall, F1 dan confusion matrix. |
| QR-3 | §4 | Log menunjukkan prediksi diperbarui setiap kendaraan dan paling lambat lima menit saat tidak ada event dan jendela valid. |
| QR-4 | §3 | Minimal 100 permintaan per endpoint dari klien LAN. P95 `GET /status` ≤500 ms dan `POST /event` ≤3 detik. Untuk POST gunakan event masuk dan keluar baru bergantian ketika model siap, dan verifikasi bahwa versi prediksi sudah diterbitkan saat ACK diterima. |
| QR-5 | §1, §3, §5 | Sepuluh klien polling setiap dua detik selama lima menit sambil gerbang mengirim event. Nol 5xx, P95 status ≤500 ms dan event tetap diterima. Catat CPU dan RAM. |
| QR-6 | §6 | Verifikasi TLS 1.2+ saja, perilaku port 80 dan penolakan oleh ESP32 saat CA atau nama server salah. |
| QR-7 | §3, §6 | Uji 401 untuk token hilang, kedaluwarsa, tanda tangan tidak valid atau algoritma `none`. Uji 403 untuk peran salah, penguncian lima menit dan penyimpanan kata sandi dalam bentuk hash. |
| QR-8 | §2, §6 | Audit konfigurasi dan log, uji pencabutan per perangkat, verifikasi WPA2+ dan konfirmasi servo hanya bereaksi pada IR. |
| QR-9 | §2, §3 | Jalankan 100 siklus berurutan, dengan jendela valid dan model siap. Hitung minimal 95% berhasil. Dalam lima detik per siklus, cocokkan ACK, catatan event, kuota dan prediksi dashboard dengan nomor urut event yang diuji. |
| QR-10 | §3, §5, §6 | Uptime ≥95% selama minimal satu hari operasional 07.00–17.00 WIB. Periksa `/health` tiap 60 detik serta ketersediaan `/` dan `/status`. Hitung kegagalan layanan atau data tidak sinkron sebagai downtime. Uji pemulihan Flask ≤2 menit dan peringatan setelah lebih dari 30 detik tanpa pesan ESP32. |
| QR-11 | §3, §6 | Tinjau struktur Git, dokumentasi API dan log. Jalankan flake8, uji kapasitas alternatif lewat konfigurasi dan ukur target cakupan pytest ≥60%. |
| QR-12 | §5, §6 | Instal dan uji di Windows 10/11 dan Ubuntu 22.04 LTS dengan CPU. Kompilasi firmware di Arduino IDE. Uji lebar 360–1920 px pada Chrome, Edge, Firefox dan Safari, versi stabil serta satu versi sebelumnya. |

Dengan penahanan servo dua detik dan polling dua detik, sekitar satu detik tersisa untuk deteksi, jaringan, penyimpanan dan inferensi pada fase polling terburuk. Ambang API di QR-4 diukur terpisah dan belum menjamin QR-1. Ukur keduanya dalam pengujian integrasi.

### Urutan implementasi

1. **Gerbang lokal.** Siapkan sketch, uji sensor aktif LOW, servo, debounce, LCD/LED dan batas kuota menggunakan mobil miniatur.
2. **Pencatatan dan model.** Buat Flask, SQLite, simulator event dan pengiriman ESP32. Setelah log tersedia, jalankan pelatihan dan evaluasi Random Forest. Gunakan simulator untuk menguji API sebelum perangkat siap.
3. **Dashboard dan integrasi.** Hubungkan tampilan ke status aktual, uji putus sambungan dan pasang profil HTTPS/JWT. Jalankan pengukuran latensi dan akses bersamaan.
4. **Penerimaan.** Validasi perangkat, model, operasional harian, dan platform sesuai matriks. Simpan hasil pengujian bersama panduan pengguna dashboard, instalasi/kalibrasi, dan spesifikasi REST.
