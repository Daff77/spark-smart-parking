# Firmware ESP32 Smart Parking

Sketch `SmartParking/SmartParking.ino` memakai ESP32 DevKit berbasis ESP-WROOM-32, dua sensor IR aktif LOW, satu servo bersama, satu LCD I2C dan dua LED.

## Uji meja tanpa servo dan tanpa LCD

`ENABLE_SERVO` dan `ENABLE_LCD` di `SmartParking/parking_config.h` bernilai `false` untuk rakitan saat ini. GPIO25, GPIO21, dan GPIO22 dibiarkan kosong. Firmware menjalankan siklus gerbang virtual dua detik dan melewati inisialisasi servo serta seluruh komunikasi LCD. Setelah periferal fisik dipasang, ubah flag yang relevan menjadi `true` dan upload ulang.

Sensor menghitung satu deteksi setelah sinyal LOW stabil selama 35 ms. Setelah itu, jauhkan benda hingga sensor membaca HIGH terus-menerus selama satu detik sebelum memicu sensor yang sama lagi. Syarat satu detik juga berlaku setelah boot agar sensor yang tertutup sejak awal tidak membuat event.

1. Jalankan Flask dan Caddy sesuai [panduan HTTPS/JWT](../deploy/README.md). Gunakan database perangkat yang terpisah dari simulator. Salin kredensial ke `SmartParking/secrets.h` dan pastikan nama host HTTPS dapat diresolusi oleh ESP32.
2. Sambungkan ESP32 dengan kabel USB data. Jalankan perintah di bawah dari **root proyek**. Ganti `COM7` dengan port ESP32 yang muncul pada `board list`.

```powershell
arduino-cli board list
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/SmartParking
arduino-cli upload -p COM7 --fqbn esp32:esp32:esp32 firmware/SmartParking
arduino-cli monitor -p COM7 --config baudrate=115200
```

3. Setelah boot, cari `[WiFi] Terhubung`, `[TLS] Jam sinkron` dan `[Flask] Heartbeat OK`. Pada pemasangan pertama, tunggu juga `Baseline diterima Flask`. Dengan parkir kosong dan baseline berhasil, dashboard menampilkan empat slot kosong dan LED hijau menyala. LED merah menyala selama firmware menunggu baseline awal.
4. Jauhkan benda dari kedua sensor hingga `[IR raw] masuk=HIGH keluar=HIGH`. Dekatkan benda ke sensor masuk. Sensor masuk berubah menjadi LOW, LED merah menyala selama siklus, dan setelah sekitar dua detik log menunjukkan `[Kuota] MASUK sisa 4 -> 3`. Setelah ACK Flask, dashboard menampilkan tiga slot kosong. LED hijau menyala kembali.
5. Angkat benda sampai sensor masuk kembali HIGH. Dekatkan benda ke sensor keluar. Log menunjukkan `[Kuota] KELUAR sisa 3 -> 4` dan dashboard kembali menampilkan empat slot kosong. LED tetap hijau selama siklus keluar selama masih ada slot. Status Buka/Tutup pada dashboard menunjukkan siklus virtual.

Jika `board list` hanya menampilkan port Bluetooth, cek kabel USB data dan port yang muncul saat ESP32 dicabut lalu dipasang kembali. Jika Wi-Fi tersambung tetapi belum ada heartbeat, periksa urutan log NTP, nama DNS, CA, kredensial, dan apakah Caddy dapat dijangkau dari LAN. Uji pertama 4 → 3 → 4 memakai baseline kosong. Perangkat yang sudah pernah digunakan memulihkan kuota tersimpan saat restart.

## Pemasangan

| Komponen | Sambungan |
| --- | --- |
| Sensor IR masuk | OUT ke GPIO18 |
| Sensor IR keluar | OUT ke GPIO19 |
| Servo | Sinyal ke GPIO25. Kalibrasi 0° buka dan 90° tutup dengan palang miniatur. |
| LED hijau | GPIO26 melalui resistor 220–330 Ω |
| LED merah | GPIO27 melalui resistor 220–330 Ω |
| LCD 16×2 I2C | SDA ke GPIO21 dan SCL ke GPIO22. Alamat bawaan 0x27. |

Gunakan GND bersama. Servo memakai catu terpisah sesuai spesifikasinya. Pastikan keluaran digital IR kompatibel dengan 3,3 V ESP32 dan gunakan pengalih level pada SDA/SCL jika backpack LCD menarik jalur ke 5 V. Setel sensitivitas FC-51 agar setiap mobil menghasilkan satu interval LOW yang stabil.

## Build dan upload

1. Di Arduino IDE, pasang board **esp32 by Espressif Systems 3.3.5** dan pustaka **ESP32Servo 3.0.9**, **LiquidCrystal I2C 1.1.2**, serta **ArduinoJson 7.4.2**. Pilih **ESP32 Dev Module** dan port USB perangkat.
2. Pada folder `SmartParking`, salin `secrets.example.h` menjadi `secrets.h`. Isi SSID dan kata sandi Wi-Fi 2,4 GHz WPA2 atau lebih tinggi, URL dasar HTTPS, rahasia provisioning perangkat, CA server dalam format PEM, dan server NTP yang dapat dijangkau dari LAN. File ini dikecualikan dari Git.
3. Cocokkan `DEVICE_ID`, `CAPACITY`, dan interval heartbeat di `parking_config.h` dengan `config/parking.json`. Mulai operasi pertama dengan parkir kosong atau sesuaikan `INITIAL_AVAILABLE` dengan hitungan fisik saat database dan NVS masih baru.
4. Jalankan server dengan konfigurasi [HTTPS/JWT](../deploy/README.md). Laptop dan ESP32 harus dapat saling menjangkau pada LAN yang sama. Izin firewall, jika diperlukan, dibatasi pada jaringan privat uji dan port HTTPS Caddy.
5. Upload sketch dan buka Serial Monitor di **115200 baud**. Tunggu pesan `Baseline diterima Flask` pada pemasangan pertama. Dashboard akan menampilkan kuota setelah heartbeat awal. Firmware menunggu sinkronisasi jam sebelum TLS. Jika kendaraan dicatat saat jam belum sinkron setelah restart, event tetap masuk antrean dengan `occurred_at: null` dan Flask memulai ulang jendela observasi untuk prediksi.

ESP32 mengirim heartbeat berkala setiap 10 detik dan ketika status palang berubah. Event kendaraan dikirim setelah servo mulai ditutup. Jurnal NVS menyimpan kuota, nomor urut, penanda siklus, dan hingga 32 event tertunda. Retry memakai ID yang sama. Setelah server mengakui event, firmware menghapusnya dari antrean. Saat jurnal bermasalah, akses masuk ditahan dan jalur keluar tetap dilayani. Pertahankan database Flask dan NVS sebagai satu pasangan. Pemulihan setelah selisih hitungan memerlukan pengecekan kuota fisik dan baseline terkoordinasi.

## Uji prototipe

1. Pada parkir kosong, pastikan LCD menampilkan empat slot dan LED hijau menyala setelah baseline diterima.
2. Aktifkan sensor masuk menggunakan mobil miniatur. Palang membuka sekitar dua detik, LED merah menyala selama siklus, dan kuota dashboard turun satu setelah palang menutup. Tahan mobil di sensor untuk memastikan hitungan tetap satu.
3. Ulangi sampai penuh. Percobaan masuk berikutnya harus tetap ditutup dengan pesan `Parkir Penuh!`.
4. Aktivasi sensor keluar. Palang membuka dan kuota naik satu. Pada okupansi nol, keluaran sensor masih membuka palang dan kuota tetap empat.
5. Lepas jaringan selama lebih dari 30 detik. Dashboard harus menandai data lama. Coba satu siklus saat putus, sambungkan kembali, lalu cocokkan kuota LCD dan dashboard. Ulangi dengan restart perangkat setelah siklus selesai tetapi sebelum pengiriman.
6. Uji putus daya saat palang terbuka. Saat boot ulang, firmware harus menandai gangguan jurnal sampai petugas mengecek ulang hitungan fisik.
