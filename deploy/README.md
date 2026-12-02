# HTTPS dan JWT Smart Parking

Caddy menerima HTTPS TLS 1.2/1.3 dan meneruskan permintaan melalui loopback ke Waitress. Pada profil aman, Waitress mendengarkan loopback dan Flask menolak permintaan yang tidak diteruskan sebagai HTTPS. Caddy mengarahkan HTTP port 80 ke HTTPS. Dashboard, `/status`, dan `/health` tetap dapat dibaca tanpa login sesuai cakupan prototipe. [Dokumentasi TLS Caddy](https://caddyserver.com/docs/caddyfile/directives/tls)

## 1. Siapkan kredensial dan Flask

Pasang Caddy dan dependensi Python. Jalankan perintah berikut dari direktori proyek pada PowerShell. Gunakan database yang dipasangkan dengan ESP32. Pertahankan nilai JWT secret yang sama saat restart melalui pengelola variabel lingkungan yang terlindungi. Perintah contoh menghasilkan kunci baru untuk pemasangan awal.

```powershell
python -m pip install -r requirements.txt
python -m ml.train --output instance/model-five
$env:PARKING_DB = "instance/parking-hardware-five.sqlite3"
$env:PARKING_MODEL = "instance/model-five/occupancy.joblib"
$env:PARKING_SECURE = "1"
$env:PARKING_JWT_SECRET = python -c "import secrets; print(secrets.token_urlsafe(48))"
python -m server.auth provision-device gate-01
python -m server.auth create-admin operator
python -m server.app
```

Salin keluaran `provision-device` ke `DEVICE_PROVISIONING_SECRET` di `secrets.h`. Perintah `create-admin` menanyakan kata sandi secara interaktif. Hash disimpan dengan Argon2id. Setelah lima percobaan gagal berturut-turut, percobaan berikutnya ditolak selama lima menit. Identitas yang tidak terdaftar dibatasi berdasarkan IP.

## 2. Jalankan Caddy

Pilih nama DNS yang dapat diresolusi ESP32 dan browser ke IP LAN laptop, dengan nama yang sama pada URL dan sertifikat. Ganti contoh di terminal kedua. Jika port Waitress diubah dari 5000, gunakan nilai `PARKING_PORT` yang sama di kedua terminal.

```powershell
$env:PARKING_TLS_SITE = "https://parking.example.test"
caddy run --config deploy/Caddyfile
```

CA publik untuk klien berada di `instance/caddy/pki/authorities/local/root.crt`. Impor CA tersebut ke penyimpanan CA tepercaya pada browser atau sistem uji dan salin seluruh blok PEM ke `SERVER_CA_PEM` di `secrets.h`. Isi `SERVER_ORIGIN` dengan URL HTTPS yang sama tanpa garis miring penutup. Folder `instance` juga menyimpan kunci privat Caddy, jadi bagikan hanya berkas CA publik. Buka dashboard melalui URL HTTPS tersebut. [Dokumentasi CA internal Caddy](https://caddyserver.com/docs/automatic-https#local-https)

## 3. Verifikasi perangkat

- Upload firmware dengan CA yang cocok dan jam ESP32 tersinkron melalui NTP. Firmware meminta JWT dari `POST /device/token` dan mengirimkannya sebagai `Authorization: Bearer` saat mengirim event atau heartbeat ke `POST /event`.
- JWT HS256 berlaku 15 menit. Firmware meminta JWT baru 30 detik sebelum kedaluwarsa. Setelah 401, firmware melepas token dan mencoba memperoleh token baru pada pengiriman berikutnya.
- Pastikan heartbeat menampilkan gerbang online dan lintasan masuk atau keluar mengubah kuota satu kali. Untuk menguji verifikasi sertifikat, gunakan CA uji lain atau ganti nama host dengan alias berbeda yang menunjuk ke server yang sama. Koneksi TLS harus gagal dan status di dashboard harus kedaluwarsa. Pasang kembali konfigurasi yang benar setelah pengujian.
- Untuk mencabut perangkat, jalankan `python -m server.auth revoke-device gate-01` dengan `PARKING_DB` yang sama. Token aktif perangkat langsung ditolak pada permintaan berikutnya. Jalankan provisioning ulang untuk mengaktifkan kembali dengan rahasia baru.

| Endpoint | Akses |
| --- | --- |
| `POST /device/token` | JSON dengan `device_id` dan `provisioning_secret`. |
| `POST /login` | JSON dengan `username` dan `password`. |
| `POST /event` | JWT perangkat dengan identitas yang sama dengan `device_id` di JSON. Token hilang, tidak valid, kedaluwarsa atau dicabut mendapat 401. Peran atau identitas perangkat yang salah mendapat 403. |

Endpoint token mengembalikan `access_token`, `token_type`, dan `expires_in`. JWT admin saat ini tersedia untuk autentikasi operator. Provisioning dan pencabutan perangkat dijalankan melalui CLI lokal. Server tidak menyediakan kontrol palang lewat API.

## Hosting di Cloudvea

Pilih Flask dan root repo. Gunakan Python 3.12, install command
`python -m pip install -r requirements.txt`, start command `python -m server.app`,
dan kosongkan build command. Gunakan port 5000 atau port pilihan Cloudvea.
Server mendengarkan di `0.0.0.0` pada port yang diberikan melalui `PORT`.

- Isi `PARKING_SECURE=1` dan simpan `PARKING_JWT_SECRET` (minimal 32 karakter)
  sebagai secret yang stabil antar-deploy.
- Isi `PARKING_TRUSTED_PROXY` dengan IP peer proxy yang langsung terhubung ke
  Waitress. Konfirmasi IP tersebut dan bahwa proxy menetapkan
  `X-Forwarded-Proto` dan mengelola `X-Forwarded-For` sebelum deploy.
- Gunakan `/ready` untuk health check internal. Endpoint ini memeriksa akses
  SQLite tanpa memerlukan TLS atau perangkat online. Endpoint dashboard dan API
  tetap memerlukan HTTPS pada profil aman.
- Jika Cloudvea mendukung volume persisten, mount volume ke `/data`, beri proses
  aplikasi akses tulis, lalu set `PARKING_DB=/data/parking.sqlite3`. Gunakan
  database uji untuk memverifikasi HTTPS dari ESP32 dan persistensi setelah
  redeploy sebelum memindahkan database asli atau mengganti URL di ESP32.
