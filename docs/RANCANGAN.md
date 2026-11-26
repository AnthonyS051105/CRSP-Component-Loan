# Rancangan peminjaman komponen CRSP

Petugas mencatat satu unit fisik per transaksi. Kode seperti CRSP-ESP32-01 mengacu pada label satu unit. Petugas menyimpan identitas peminjam dan tenggat, lalu mencatat pengembalian setelah menerima barang. Unit tetap dipinjam ketika terlambat dan baru tersedia lagi setelah pengembalian dicatat.

Katalog CRSP menampilkan nama komponen, kategori, kode unit, asal dan tahun Capstone, kondisi, serta status ketersediaan. Metadata berasal dari JSON yang disertakan bersama Lambda. Pembacaan penanda pinjaman aktif di DynamoDB menentukan status Tersedia atau Dipinjam. Mahasiswa menggunakan kode dari katalog untuk mengajukan peminjaman melalui kanal pengurus. Pengurus mencatat transaksi saat serah terima.

## Service yang dibangun

**Website dan API Peminjaman.** Satu Lambda menyajikan halaman web dan menjalankan API. API Gateway memberi URL HTTPS, lalu DynamoDB menyimpan data. Pengingat pada dashboard dihitung dari tenggat tanpa layanan tambahan.

**Pengingat Pengembalian.** Lambda terpisah memeriksa kandidat dan dapat mengirim email lewat SES. EventBridge Scheduler menjadi pemicunya jika akun lab mengizinkan. Jika Scheduler ditolak, periksa izin EventBridge scheduled rule. Jika email tidak bisa digunakan, tampilkan pengingat melalui dashboard dengan layanan inti.

## Alur API dan penyimpanan

Website dan API berasal dari Invoke URL yang sama. API Gateway HTTP API meneruskan request ke Lambda melalui proxy payload versi 2.0. Lambda menyajikan halaman pada `GET /` dan katalog pada `GET /katalog`. Empat route CRUD transaksi memerlukan kode akses Bearer. Policy pada fungsi mengizinkan API Gateway untuk memanggilnya. Execution role Lambda mengizinkan operasi yang diperlukan pada tabel DynamoDB dan penulisan log di CloudWatch.

Satu entitas bisnis, `Peminjaman`, disimpan sebagai item `PINJAM#<uuid>`. Item internal `AKTIF#<kode>` menandai unit yang sedang dipinjam. Saat transaksi dibuat, catatan pinjaman dan penanda ditulis dalam satu transaksi. DynamoDB menolak pembuatan penanda jika kuncinya sudah ada. Saat barang kembali, catatan diperbarui dan penanda yang mengacu pada pinjaman tersebut dihapus dalam satu transaksi. Penanda tidak muncul pada daftar transaksi.

Versi internal menjaga perubahan bersamaan pada transaksi yang sama. Pembacaan daftar menggunakan Scan dengan pagination untuk skala demo. Perubahan dan pengembalian menargetkan satu ID. Timestamp disimpan dalam UTC dan status dihitung saat data dibaca.

## Alur pengingat

Saat diaktifkan, EventBridge Scheduler memanggil Lambda Pengingat setiap lima menit. Kandidat adalah peminjaman aktif dengan tenggat lebih dari sekarang dan paling lama 24 jam ke depan, serta belum dicatat pernah menerima pengingat. Paket menyediakan fungsi preview yang menampilkan jumlah kandidat tanpa mengubah transaksi. Fungsi tersebut dapat diuji langsung menggunakan Lambda Test.

Pengiriman memakai Amazon SES jika diizinkan oleh lab. Fungsi mengecek ulang kelayakan dan melakukan conditional claim sebelum mengirim. Setelah SES menerima permintaan, fungsi menyimpan timestamp untuk ditampilkan di website. Klaim tetap disimpan jika hasil pengiriman tidak diketahui.

## Membaca source code

| File | Yang perlu diperhatikan |
| --- | --- |
| `lambda_src/web_app.html` | Form, daftar, filter, dan status di browser. JavaScript melakukan request terhadap route API di origin yang sama. |
| `lambda_src/loan_api.py` | `handler` menangani error dan meneruskan event ke `route`. `read_body` membaca JSON dari API Gateway. `clean_values` mengubah kode ke huruf kapital, memvalidasi data, dan menormalisasi tenggat ke UTC. `public_loan` menghitung status serta membentuk respons tanpa atribut internal. |
| `lambda_src/loan_store.py` | `create` menyimpan transaksi beserta penanda aktif. `return_item` memperbarui transaksi dan melepas penanda pada satu transaksi DynamoDB. `revise` dan `delete` memeriksa versi item agar perubahan lama tidak menimpa perubahan yang lebih baru. |
| `lambda_src/reminder_preview.py` | `handler` membaca item transaksi dan menghitung kandidat dalam rentang 24 jam. Preview menunjukkan jumlah kandidat. Mode SEND memperbarui status di DynamoDB. |
| `scripts/uji_http.py` | Membuat data demo, mengirim kode akses melalui HTTPS, serta memeriksa kode respons dan isi data. Opsi `--simpan-bukti` menyisakan satu transaksi selesai untuk screenshot DynamoDB. |
| `infra/` | Definisi tabel dan contoh policy. Execution role mengatur tindakan Lambda terhadap DynamoDB. Role Scheduler mengontrol pemanggilan fungsi Pengingat. |

Contoh dari awal sampai akhir. Petugas mengirim POST untuk CRSP-ESP32-01. API Gateway meneruskan event ke Lambda. Lambda memvalidasi tenggat dan membuat UUID. DynamoDB menerima catatan pinjaman dan penanda aktif sekaligus. POST kedua dengan kode yang sama mendapat 409. Setelah petugas mengirim PATCH dengan `{"kembalikan": true}`, transaksi tetap tersimpan sebagai riwayat dan penanda aktif dilepas. POST berikutnya untuk CRSP-ESP32-01 dapat berhasil.
