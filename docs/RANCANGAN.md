# Rancangan peminjaman komponen laboratorium

Petugas mencatat satu unit fisik per transaksi. Kode seperti ESP32-003 mengacu pada label satu unit. Petugas menyimpan identitas peminjam dan tenggat, lalu mencatat pengembalian setelah menerima barang. Unit tetap dipinjam ketika terlambat dan baru tersedia lagi setelah pengembalian dicatat.

## Alur API dan penyimpanan

Klien menandatangani request HTTPS dengan AWS Signature Version 4. API Gateway HTTP API meneruskan request ke Lambda melalui proxy payload versi 2.0. Policy pada fungsi mengizinkan API Gateway untuk memanggilnya. Execution role Lambda mengizinkan operasi yang diperlukan pada tabel DynamoDB dan penulisan log di CloudWatch.

Satu entitas bisnis, `Peminjaman`, disimpan sebagai item `PINJAM#<uuid>`. Item internal `AKTIF#<kode>` menandai unit yang sedang dipinjam. Saat transaksi dibuat, catatan pinjaman dan penanda ditulis dalam satu transaksi. DynamoDB menolak pembuatan penanda jika kuncinya sudah ada. Saat barang kembali, catatan diperbarui dan penanda yang mengacu pada pinjaman tersebut dihapus dalam satu transaksi. Penanda tidak muncul pada daftar transaksi.

Versi internal menjaga perubahan bersamaan pada transaksi yang sama. Pembacaan daftar menggunakan Scan dengan pagination untuk skala demo. Perubahan dan pengembalian menargetkan satu ID. Timestamp disimpan dalam UTC dan status dihitung saat data dibaca.

## Alur pengingat

EventBridge Scheduler direncanakan memanggil Lambda Pengingat setiap lima menit. Kandidat adalah peminjaman aktif dengan tenggat lebih dari sekarang dan paling lama 24 jam ke depan, serta belum dicatat pernah menerima pengingat. Paket menyediakan fungsi preview yang menampilkan jumlah kandidat tanpa mengubah transaksi. Fungsi tersebut dapat diuji langsung menggunakan Lambda Test.

Rencana pengiriman menggunakan Amazon SES jika diizinkan oleh lab. Sebelum mengirim, fungsi perlu memeriksa ulang kelayakan dan melakukan conditional claim atas transaksi agar dua pemanggilan bersamaan tidak memproses kandidat yang sama. Setelah permintaan diterima oleh SES, simpan timestamp pengiriman. Jika hasil pengiriman tidak diketahui, jangan kirim ulang secara otomatis tanpa memeriksa hasilnya terlebih dahulu. Jadwal dan pengiriman email didokumentasikan sebagai pengembangan lanjutan.

## Membaca source code

| File | Yang perlu diperhatikan |
| --- | --- |
| `lambda_src/loan_api.py` | `handler` menangani error dan meneruskan event ke `route`. `read_body` membaca JSON dari API Gateway. `clean_values` mengubah kode ke huruf kapital, memvalidasi data, dan menormalisasi tenggat ke UTC. `public_loan` menghitung status serta membentuk respons tanpa atribut internal. |
| `lambda_src/loan_store.py` | `create` menyimpan transaksi beserta penanda aktif. `return_item` memperbarui transaksi dan melepas penanda pada satu transaksi DynamoDB. `revise` dan `delete` memeriksa versi item agar perubahan lama tidak menimpa perubahan yang lebih baru. |
| `lambda_src/reminder_preview.py` | `handler` membaca item transaksi dan menghitung kandidat dalam rentang 24 jam. Output menunjukkan jumlah kandidat dan rentang UTC. |
| `scripts/uji_http.py` | Membuat data demo, menandatangani request dengan SigV4, serta memeriksa kode respons dan isi data. Opsi `--simpan-bukti` menyisakan satu transaksi selesai untuk screenshot DynamoDB. |
| `infra/` | Definisi tabel dan contoh policy. Execution role mengatur tindakan Lambda terhadap DynamoDB. Policy pemanggil mengatur izin identitas yang mengirim request ke HTTP API. |

Contoh dari awal sampai akhir. Petugas mengirim POST untuk ESP32-003. API Gateway meneruskan event ke Lambda. Lambda memvalidasi tenggat dan membuat UUID. DynamoDB menerima catatan pinjaman dan penanda aktif sekaligus. POST kedua dengan kode yang sama mendapat 409. Setelah petugas mengirim PATCH dengan `{"kembalikan": true}`, transaksi tetap tersimpan sebagai riwayat dan penanda aktif dilepas. POST berikutnya untuk ESP32-003 dapat berhasil.
