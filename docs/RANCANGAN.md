# Rancangan peminjaman komponen CRSP

Petugas mencatat satu unit fisik per transaksi. Kode seperti CRSP-ESP32-01 mengacu pada label satu unit. Petugas menyimpan identitas peminjam dan tenggat, lalu mencatat pengembalian setelah menerima barang. Unit tetap dipinjam ketika terlambat dan baru tersedia lagi setelah pengembalian dicatat.

Katalog CRSP menampilkan nama komponen, kategori, kode unit, asal dan tahun Capstone, kondisi, serta status ketersediaan. Metadata berasal dari JSON yang disertakan bersama Lambda. Pembacaan penanda pinjaman aktif di DynamoDB menentukan status Tersedia atau Dipinjam. Mahasiswa menggunakan kode dari katalog untuk mengajukan peminjaman melalui kanal pengurus. Pengurus mencatat transaksi saat serah terima.

## Service yang dibangun

**Website dan API Peminjaman.** Satu Lambda menyajikan halaman web dan menjalankan API. Lambda Function URL memberi alamat HTTPS publik, lalu DynamoDB menyimpan data. Pengingat pada dashboard dihitung dari tenggat tanpa layanan tambahan.

**Pengingat Pengembalian.** Lambda terpisah memeriksa kandidat, lalu mengirim satu ringkasan ke topic SNS yang diteruskan ke email pengurus. EventBridge rule menjadi pemicunya setiap lima menit. Fungsi yang sama juga mendukung mode SES untuk mengirim email ke tiap peminjam jika akun lab mengizinkannya.

**Tahap berikutnya.** Frontend Next.js yang memakai API yang sama, lalu pemisahan layanan Katalog, Peminjaman, dan Pengingat menjadi fungsi terpisah.

## Rancangan ideal dan penyesuaian

Rancangan awal memakai API Gateway HTTP API, EventBridge Scheduler, dan Amazon SES. Ketiganya ditolak oleh AWS Academy Sandbox, sehingga diganti dengan layanan yang diizinkan.

| Rancangan ideal | Pengganti | Alasan |
| --- | --- | --- |
| API Gateway HTTP API | Lambda Function URL | Format event payload 2.0 sama, jadi kode tidak berubah. Throttling diganti reserved concurrency. |
| EventBridge Scheduler | EventBridge scheduled rule | Ekspresi `rate()` sama dan rule bisa memanggil Lambda lewat resource-based policy tanpa role baru. |
| Amazon SES | Amazon SNS | SNS diizinkan. Penerimanya harus mengonfirmasi langganan, jadi pengingat dikirim sebagai ringkasan ke pengurus. |

## Alur API dan penyimpanan

Website dan API berasal dari Function URL yang sama. Function URL meneruskan request ke Lambda dengan event payload versi 2.0. Lambda menyajikan halaman pada `GET /` dan katalog pada `GET /katalog`. Empat route CRUD transaksi memerlukan kode akses Bearer. Resource-based policy pada fungsi mengizinkan pemanggilan lewat Function URL. Execution role `LabRole` mengizinkan operasi yang diperlukan pada tabel DynamoDB dan penulisan log di CloudWatch.

Satu entitas bisnis, `Peminjaman`, disimpan sebagai item `PINJAM#<uuid>`. Item internal `AKTIF#<kode>` menandai unit yang sedang dipinjam. Saat transaksi dibuat, catatan pinjaman dan penanda ditulis dalam satu transaksi. DynamoDB menolak pembuatan penanda jika kuncinya sudah ada. Saat barang kembali, catatan diperbarui dan penanda yang mengacu pada pinjaman tersebut dihapus dalam satu transaksi. Penanda tidak muncul pada daftar transaksi.

Versi internal menjaga perubahan bersamaan pada transaksi yang sama. Pembacaan daftar menggunakan Scan dengan pagination untuk skala demo. Perubahan dan pengembalian menargetkan satu ID. Timestamp disimpan dalam UTC dan status dihitung saat data dibaca.

## Alur pengingat

EventBridge rule memanggil Lambda Pengingat setiap lima menit. Kandidat adalah peminjaman aktif dengan tenggat lebih dari sekarang dan paling lama 24 jam ke depan, serta belum dicatat pernah menerima pengingat. Mode `PREVIEW` hanya menampilkan jumlah kandidat tanpa mengubah transaksi, dan bisa diuji langsung dengan Lambda Test.

Pada mode `SNS`, fungsi mengecek ulang kelayakan dan melakukan conditional claim untuk setiap kandidat, lalu menerbitkan satu ringkasan ke topic SNS. Setelah SNS menerima pesan, fungsi menyimpan timestamp untuk ditampilkan di website. Jika SNS menolak permintaan, klaim dilepas agar pengiriman bisa dicoba lagi. Jika hasil publish tidak diketahui, klaim tetap disimpan agar pesan tidak terkirim dua kali. Mode `SEND` bekerja dengan cara yang sama, tetapi mengirim email per peminjam lewat Amazon SES.

## Membaca source code

| File | Yang perlu diperhatikan |
| --- | --- |
| `lambda_src/web_app.html` | Form, daftar, filter, dan status di browser. JavaScript melakukan request terhadap route API di origin yang sama. |
| `lambda_src/loan_api.py` | `handler` menangani error dan meneruskan event ke `route`. `read_body` membaca JSON dari event Function URL. `clean_values` mengubah kode ke huruf kapital, memvalidasi data, dan menormalisasi tenggat ke UTC. `public_loan` menghitung status serta membentuk respons tanpa atribut internal. |
| `lambda_src/loan_store.py` | `create` menyimpan transaksi beserta penanda aktif. `return_item` memperbarui transaksi dan melepas penanda pada satu transaksi DynamoDB. `revise` dan `delete` memeriksa versi item agar perubahan lama tidak menimpa perubahan yang lebih baru. |
| `lambda_src/reminder_preview.py` | `handler` membaca item transaksi dan menghitung kandidat dalam rentang 24 jam. Mode PREVIEW menunjukkan jumlah kandidat, mode SNS mengirim ringkasan ke topic SNS, dan mode SEND mengirim email lewat SES. Mode SNS dan SEND memperbarui status di DynamoDB. |
| `scripts/uji_http.py` | Membuat data demo, mengirim kode akses melalui HTTPS, serta memeriksa kode respons dan isi data. Opsi `--simpan-bukti` menyisakan satu transaksi selesai untuk screenshot DynamoDB. |
| `scripts/pulihkan_aws.sh` | Membuat ulang seluruh resource setelah Start Lab baru, termasuk tabel lewat CloudFormation, kedua Lambda, Function URL, rule, dan topic SNS. |
| `infra/` | Template CloudFormation untuk tabel dan contoh policy IAM. Execution role mengatur tindakan Lambda terhadap DynamoDB. |

Contoh dari awal sampai akhir. Petugas mengirim POST untuk CRSP-ESP32-01 ke Function URL. Lambda memvalidasi tenggat dan membuat UUID. DynamoDB menerima catatan pinjaman dan penanda aktif sekaligus. POST kedua dengan kode yang sama mendapat 409. Setelah petugas mengirim PATCH dengan `{"kembalikan": true}`, transaksi tetap tersimpan sebagai riwayat dan penanda aktif dilepas. POST berikutnya untuk CRSP-ESP32-01 dapat berhasil.
