# Website Peminjaman Komponen CRSP KMTETI

Proyek individu Komputasi Awan Week 12, Track C Serverless. CRSP (Capstone Resource Sharing Program) membantu mahasiswa DTETI memanfaatkan kembali modul, sensor, dan perangkat keras yang masih layak dari Capstone Project sebelumnya. Setiap transaksi mengacu pada satu unit fisik.

Rancangan awal memakai Amazon API Gateway HTTP API, AWS Lambda, dan Amazon DynamoDB. Pada akun AWS Academy Sandbox, pembuatan API Gateway ditolak, sehingga deployment Week 12 memakai **Lambda Function URL** sebagai pintu masuk HTTP. Kode Lambda dan kontrak API tidak berubah.

![Arsitektur deployment Week 12](docs/Arsitektur_Track_C.png)

Diagram menunjukkan deployment yang berjalan di AWS Academy Sandbox. Panah 1 sampai 4 mengikuti request lewat Function URL, operasi DynamoDB dengan izin `LabRole`, dan respons. Panah 5 sampai 8 menunjukkan EventBridge rule memicu Lambda Pengingat, akses tabel yang sama, publish ke SNS, dan email ringkasan ke pengurus. Rancangan ideal dengan API Gateway, EventBridge Scheduler, dan SES tersedia di [docs/Arsitektur_Ideal_Track_C.png](docs/Arsitektur_Ideal_Track_C.png). Ikon berasal dari [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/).

## Deployment Week 12

Diuji pada 26 November 2026 di AWS Academy Cloud Foundations Sandbox, Region `us-east-1`.

Alur request: **Browser → Lambda Function URL → Lambda `lab-loan-api-track-c` → DynamoDB `lab-loan-track-c`**.

Alur pengingat: **EventBridge rule → Lambda `lab-loan-reminder-track-c` → DynamoDB → SNS `crsp-pengingat-track-c` → email pengurus**.

| Layanan | Resource | Status |
| --- | --- | --- |
| AWS Lambda | `lab-loan-api-track-c`, Python 3.12, handler `loan_api.handler`, role `LabRole`, reserved concurrency 10 | Berjalan |
| Lambda Function URL | Auth type `NONE`, payload 2.0, menggantikan API Gateway | Berjalan |
| Amazon DynamoDB | `lab-loan-track-c`, partition key `pk` (String), On-demand | Berjalan |
| AWS CloudFormation | Stack `crsp-track-c-ddb` dari [template tabel](infra/dynamodb-cloudformation.yaml) | Dipakai sekali untuk membuat tabel |
| AWS Lambda (Pengingat) | `lab-loan-reminder-track-c`, handler `reminder_preview.handler`, `REMINDER_MODE=SNS` | Berjalan, mengirim satu ringkasan per transaksi yang mendekati tenggat |
| Amazon EventBridge | Rule `crsp-reminder-track-c`, `rate(5 minutes)`, target Lambda Pengingat | Diuji aktif: rule memicu Lambda, SNS terkirim 1, gagal 0. Kembali `DISABLED` setelah uji |
| Amazon SNS | Topic `crsp-pengingat-track-c`, langganan email pengurus | Berjalan, ringkasan diterima di email pengurus |
| Amazon CloudWatch | Log kedua fungsi dan metrik EventBridge, Lambda, SNS | Dipakai untuk diagnosis dan bukti |
| Amazon API Gateway | HTTP API dan REST API | Ditolak: `apigateway:POST`. Diganti Function URL |
| EventBridge Scheduler | Jadwal pengingat | Ditolak: `scheduler:CreateSchedule`. Diganti EventBridge rule |
| Amazon SES | Email per peminjam | Ditolak: `ses:SendEmail` dan `ses:CreateEmailIdentity`. Diganti SNS ke email pengurus |

Batas layanan pengganti yang perlu diketahui:

- **Function URL** tidak punya stage, custom domain, atau authorizer bawaan. Routing dan kode akses sudah ditangani Lambda. Throttling diganti reserved concurrency 10, sehingga request di atas batas dijawab HTTP 429.
- **SNS** hanya mengirim ke alamat yang sudah mengonfirmasi langganan, tidak ke alamat peminjam sembarang. Pengingat dikirim sebagai satu ringkasan ke pengurus, lalu pengurus menghubungi peminjam. Pengirim tampil sebagai AWS Notifications.
- **EventBridge rule** adalah fitur terjadwal versi lama dari EventBridge, tetapi tetap didukung dan memanggil Lambda lewat resource-based policy tanpa role tambahan.

Catatan penting dari deployment:

- Role login Sandbox (`voclabs`) tidak boleh menjalankan `dynamodb:CreateTable`. Buat tabel lewat CloudFormation dengan service role `LabRole`, yang memiliki izin DynamoDB.
- Function URL publik memerlukan **dua** statement pada resource-based policy Lambda. Tanpa statement kedua, setiap request mendapat HTTP 403.

~~~bash
aws lambda create-function-url-config --function-name lab-loan-api-track-c --auth-type NONE
aws lambda add-permission --function-name lab-loan-api-track-c \
  --statement-id FunctionURLAllowPublicAccess --action lambda:InvokeFunctionUrl \
  --principal '*' --function-url-auth-type NONE
aws lambda add-permission --function-name lab-loan-api-track-c \
  --statement-id FunctionURLInvokeAllowPublicAccess --action lambda:InvokeFunction \
  --principal '*' --invoked-via-function-url
~~~

`scripts/uji_http.py` lulus terhadap Function URL: katalog 200, tanpa kode akses 401, buat 201, pinjaman ganda 409, kembalikan 200, dan hapus 204.

### Memulihkan deployment setelah Start Lab

Sandbox menghapus seluruh resource saat sesi berakhir, sehingga URL berubah setiap kali deployment diulang. `scripts/pulihkan_aws.sh` membuat ulang semua resource di atas dan aman dijalankan berulang.

~~~bash
scripts/pulihkan_aws.sh kredensial   # tempel blok AWS CLI dari AWS Details, lalu Ctrl-D
scripts/pulihkan_aws.sh              # buat atau perbarui semua resource, lalu uji HTTP
scripts/pulihkan_aws.sh status       # cek resource dan URL
scripts/pulihkan_aws.sh simpan       # cadangkan isi tabel sebelum sesi habis
~~~

Kode akses, URL terakhir, email pengurus, dan cadangan tabel disimpan di `~/.config/crsp/` dengan izin 600, di luar repository. Isi `~/.config/crsp/email_pengurus` dengan email penerima pengingat. Setiap sesi baru membuat topic SNS baru, sehingga email konfirmasi langganan perlu diklik lagi. Cadangan hanya dipulihkan ke tabel yang masih kosong agar data yang lebih baru tidak tertimpa.

## Website petugas

Buka Function URL untuk melihat katalog publik dan status ketersediaan. Mahasiswa menggunakan kode unit untuk mengajukan peminjaman melalui kanal pengurus CRSP. Pengurus masuk dengan kode akses dan mencatat serah terima serta pengembalian.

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

1. Ikuti [panduan AWS Learner Lab](docs/PANDUAN_AWS.md) untuk menyiapkan DynamoDB, Lambda, dan HTTP API. Jika `CreateTable` atau API Gateway ditolak, pakai langkah pada bagian Deployment Week 12 di atas.
2. Jalankan `python scripts/kemas_lambda.py` untuk menghasilkan `dist/lambda-track-c.zip`. Upload ZIP tersebut ke Lambda Python 3.12 dengan handler `loan_api.handler`.
3. Gunakan [contoh event](event/get-peminjaman.json) pada fitur Lambda Test.
4. Gunakan `scripts/uji_http.py --url URL --region us-east-1` untuk menguji route dengan kode akses aplikasi. URL dapat berupa Invoke URL API Gateway atau Function URL. Skrip membaca `WEB_ACCESS_TOKEN` dari environment atau memintanya secara interaktif.
5. Gunakan [rancangan sistem](docs/RANCANGAN.md) untuk memahami model data, transaksi DynamoDB, dan pengembangan pengingat.

Untuk pengujian lokal tanpa AWS, pasang dependency dari `requirements-dev.txt` lalu jalankan `python -m unittest discover -s tests -v`. Tanpa `DDB_ENDPOINT_URL`, tes memakai Moto. Jika memiliki DynamoDB Local, set env tersebut ke URL lokal untuk menjalankan tes integrasi dan skenario request bersamaan pada database lokal.

Fungsi `reminder_preview.handler` menghitung kandidat dalam mode PREVIEW, mengirim satu ringkasan ke topic SNS dalam mode SNS, atau mengirim email per peminjam lewat SES dalam mode SEND. Mode SNS dan SEND menandai setiap transaksi agar pengingat tidak terkirim dua kali. Aktifkan Scheduler dan SES setelah memeriksa izin akun lab. Status pengingat ditampilkan di website. Jika email belum tersedia, dashboard menandai transaksi yang akan jatuh tempo tanpa Scheduler atau SES. Panduan AWS memuat pilihan Function URL dan scheduled rule bila layanan utama dibatasi.
