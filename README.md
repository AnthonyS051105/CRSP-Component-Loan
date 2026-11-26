# Website Peminjaman Komponen CRSP KMTETI

Proyek individu Komputasi Awan Week 12. Track C memakai Amazon API Gateway HTTP API, AWS Lambda, dan Amazon DynamoDB. CRSP (Capstone Resource Sharing Program) membantu mahasiswa DTETI memanfaatkan kembali modul, sensor, dan perangkat keras yang masih layak dari Capstone Project sebelumnya. Setiap transaksi mengacu pada satu unit fisik.

![Arsitektur peminjaman dan rencana pengingat](docs/Arsitektur_Track_C.png)

Panah 1 sampai 4 mengikuti request, operasi database, dan respons. Panah 5 sampai 8 menunjukkan alur pemicu terjadwal, akses tabel yang sama, dan pengiriman email. Ikon berasal dari [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/).

## Website petugas

Buka Invoke URL untuk melihat katalog publik dan status ketersediaan. Mahasiswa menggunakan kode unit untuk mengajukan peminjaman melalui kanal pengurus CRSP. Pengurus masuk dengan kode akses dan mencatat serah terima serta pengembalian.

Route `GET /` menyajikan halaman dan `GET /katalog` menampilkan katalog serta membaca penanda pinjaman aktif dari DynamoDB. Hanya empat route transaksi yang memerlukan kode akses. Nama, email, dan riwayat peminjam tersedia di dashboard pengurus.

Katalog pada `lambda_src/katalog_crsp.json` berisi data contoh. Sebelum menggunakannya dengan inventaris CRSP, ganti isi JSON dengan unit yang telah diverifikasi pengurus. Gunakan satu kode unik huruf kapital untuk setiap unit, pertahankan kode unit yang sudah memiliki riwayat, lalu kemas dan unggah ulang Lambda. Tandai `dataContoh` menjadi `false` setelah data nyata siap.

## Empat endpoint CRUD

| Operasi | Endpoint | Fungsi |
| --- | --- | --- |
| Create | `POST /peminjaman` | Mencatat transaksi dan mengembalikan HTTP 201. Unit yang masih dipinjam menghasilkan 409. |
| Read | `GET /peminjaman` | Membaca daftar dengan filter opsional `kodeKomponen` dan `status`. |
| Update | `PATCH /peminjaman/{id}` | Mengubah nama, alamat email, atau tenggat. Isi body dengan `{"kembalikan": true}` untuk mencatat pengembalian. |
| Delete | `DELETE /peminjaman/{id}` | Menghapus transaksi yang sudah selesai. Respons sukses 204. |

Kirim `kodeKomponen`, `namaPeminjam`, `emailPeminjam`, dan `batasKembali` pada POST. Tenggat harus berada di masa depan dengan format ISO 8601 dan zona waktu, misalnya `2026-11-27T15:00:00+07:00`. Untuk GET, nilai status yang tersedia adalah `Aktif`, `Terlambat`, dan `Dikembalikan`.

## Menjalankan proyek

1. Ikuti [panduan AWS Learner Lab](docs/PANDUAN_AWS.md) untuk menyiapkan DynamoDB, Lambda, dan HTTP API.
2. Jalankan `python scripts/kemas_lambda.py` untuk menghasilkan `dist/lambda-track-c.zip`. Upload ZIP tersebut ke Lambda Python 3.12 dengan handler `loan_api.handler`.
3. Gunakan [contoh event](event/get-peminjaman.json) pada fitur Lambda Test.
4. Gunakan `scripts/uji_http.py` untuk menguji route HTTP API dengan kode akses aplikasi. Skrip meminta kode secara interaktif.
5. Gunakan [rancangan sistem](docs/RANCANGAN.md) untuk memahami model data, transaksi DynamoDB, dan pengembangan pengingat.

Untuk pengujian lokal tanpa AWS, pasang dependency dari `requirements-dev.txt` lalu jalankan `python -m unittest discover -s tests -v`. Tanpa `DDB_ENDPOINT_URL`, tes memakai Moto. Jika memiliki DynamoDB Local, set env tersebut ke URL lokal untuk menjalankan tes integrasi dan skenario request bersamaan pada database lokal.

Fungsi `reminder_preview.handler` menghitung kandidat dalam mode PREVIEW, atau mengirim email dan menyimpan status dalam mode SEND. Aktifkan Scheduler dan SES setelah memeriksa izin akun lab. Status pengingat ditampilkan di website. Jika email belum tersedia, dashboard menandai transaksi yang akan jatuh tempo tanpa Scheduler atau SES. Panduan AWS memuat pilihan Function URL dan scheduled rule bila layanan utama dibatasi.
