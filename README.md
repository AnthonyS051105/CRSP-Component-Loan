# Website Peminjaman Komponen CRSP KMTETI

Proyek individu Komputasi Awan (final Week 14), Track C Serverless. CRSP (Capstone Resource Sharing Program) membantu mahasiswa DTETI memanfaatkan kembali modul, sensor, dan perangkat keras yang masih layak dari Capstone Project sebelumnya. Setiap transaksi mengacu pada satu unit fisik.

Rancangan awal memakai Amazon API Gateway HTTP API, AWS Lambda, dan Amazon DynamoDB. Pada akun AWS Academy Cloud Foundations Sandbox, pembuatan API Gateway ditolak, sehingga deployment memakai **Lambda Function URL** sebagai pintu masuk HTTP. Kode Lambda dan kontrak API tidak berubah.

![Arsitektur deployment final](docs/Arsitektur_Track_C.png)

Diagram menunjukkan deployment yang berjalan di AWS Academy Cloud Foundations Sandbox. Panah 1 sampai 4 mengikuti request lewat Function URL, operasi DynamoDB dengan izin `LabRole`, dan respons. Panah 5 sampai 8 menunjukkan EventBridge rule memicu Lambda Pengingat, akses tabel yang sama, publish ke SNS, dan email ringkasan ke pengurus. Rancangan ideal dengan API Gateway, EventBridge Scheduler, dan SES tersedia di [docs/Arsitektur_Ideal_Track_C.png](docs/Arsitektur_Ideal_Track_C.png). Ikon berasal dari [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/).

## Deployment final

Pertama di-deploy pada 26 November 2026 (Week 12), lalu di-deploy ulang dan diuji menyeluruh pada 10 Desember 2026 (Week 14) di AWS Academy Cloud Foundations Sandbox, Region `us-east-1`. Bukti mentah ada di [docs/bukti/](docs/bukti/) dan dirangkum di [Bukti pengujian](docs/BUKTI_PENGUJIAN.md).

Alur request: **Browser → Lambda Function URL → Lambda `lab-loan-api-track-c` → DynamoDB `lab-loan-track-c`**.

Alur pengingat: **EventBridge rule → Lambda `lab-loan-reminder-track-c` → DynamoDB → SNS `crsp-pengingat-track-c` → email pengurus**.

| Layanan | Resource | Status |
| --- | --- | --- |
| AWS Lambda | `lab-loan-api-track-c`, Python 3.12, memori 256 MB, handler `loan_api.handler`, role `LabRole`, reserved concurrency 10 | Berjalan |
| Lambda Function URL | Auth type `NONE`, payload 2.0, menggantikan API Gateway | Berjalan |
| Amazon DynamoDB | `lab-loan-track-c`, partition key `pk` (String), On-demand | Berjalan |
| AWS CloudFormation | Stack `crsp-track-c-ddb` dari [template tabel](infra/dynamodb-cloudformation.yaml) | Dipakai sekali untuk membuat tabel |
| AWS Lambda (Pengingat) | `lab-loan-reminder-track-c`, handler `reminder_preview.handler`, `REMINDER_MODE=SNS` | Berjalan, mengirim satu ringkasan per transaksi yang mendekati tenggat |
| Amazon EventBridge | Rule `crsp-reminder-track-c`, `rate(5 minutes)`, target Lambda Pengingat | Diuji aktif 10 Desember 2026: rule memicu Lambda dalam 25 detik dan ringkasan diterbitkan ke SNS. Kembali `DISABLED` setelah uji |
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

`scripts/uji_http.py` lulus 30 pemeriksaan terhadap Function URL ([log](docs/bukti/uji-http.log)): katalog 200, tanpa kode akses 401, buat 201, pinjaman ganda 409, input tidak valid 422, kembalikan 200, hapus 204, serta seluruh alur pengajuan mahasiswa dari kirim sampai disetujui dan dikembalikan. `scripts/uji_ketahanan.py` lulus uji persistence dan failure/recovery ([log](docs/bukti/uji-ketahanan.log)).

### Memulihkan deployment setelah Start Lab

Sandbox menghapus seluruh resource saat sesi berakhir, sehingga URL berubah setiap kali deployment diulang. `scripts/pulihkan_aws.sh` membuat ulang semua resource di atas dan aman dijalankan berulang.

~~~bash
scripts/pulihkan_aws.sh kredensial   # tempel blok AWS CLI dari AWS Details, lalu Ctrl-D
scripts/pulihkan_aws.sh              # buat atau perbarui semua resource, lalu uji HTTP
scripts/pulihkan_aws.sh status       # cek resource dan URL
scripts/pulihkan_aws.sh simpan       # cadangkan isi tabel sebelum sesi habis
~~~

Kode akses, URL terakhir, email pengurus, dan cadangan tabel disimpan di `~/.config/crsp/` dengan izin 600, di luar repository. Isi `~/.config/crsp/email_pengurus` dengan email penerima pengingat. Setiap sesi baru membuat topic SNS baru, sehingga email konfirmasi langganan perlu diklik lagi. Cadangan hanya dipulihkan ke tabel yang masih kosong agar data yang lebih baru tidak tertimpa. Bila Sandbox menolak penulisan langsung ke tabel, skrip melewati pemulihan dan data diisi lagi lewat website.

## Website

Satu halaman web yang dilayani Lambda lewat `GET /`, dengan empat bagian:

- **Katalog** (publik): hero dengan papan unit yang menampilkan ketersediaan langsung dari DynamoDB, pencarian, filter kategori, dan tombol Ajukan pinjam.
- **Ajukan peminjaman** (publik): mahasiswa mengisi nama, NIM, email, keperluan, dan lama pinjam. Setelah terkirim, mahasiswa mendapat ID pengajuan yang juga tersimpan di perangkatnya.
- **Status pengajuan** (publik): memantau Menunggu, Disetujui atau Ditolak, tenggat pengembalian, dan catatan pengurus lewat ID pengajuan.
- **Pengurus** (kode akses): antrean pengajuan untuk disetujui atau ditolak, tabel peminjaman (ubah, kembalikan, hapus), dan pencatatan peminjaman langsung.

Persetujuan membuat transaksi peminjaman dan penanda `AKTIF#<kode>` dalam satu transaksi DynamoDB, sehingga satu unit tidak bisa dipinjam dua orang sekaligus walaupun dua pengajuan masuk bersamaan. Font IBM Plex (lisensi OFL) disematkan langsung di halaman, sehingga Content-Security-Policy tetap membatasi semua sumber ke halaman itu sendiri.

Katalog pada `lambda_src/katalog_crsp.json` berisi data contoh. Sebelum menggunakannya dengan inventaris CRSP, ganti isi JSON dengan unit yang telah diverifikasi pengurus. Gunakan satu kode unik huruf kapital untuk setiap unit, pertahankan kode unit yang sudah memiliki riwayat, lalu kemas dan unggah ulang Lambda. Tandai `dataContoh` menjadi `false` setelah data nyata siap.

Untuk mencoba website di laptop: jalankan DynamoDB Local, lalu `DDB_ENDPOINT_URL=http://127.0.0.1:8000 WEB_ACCESS_TOKEN=<minimal 32 karakter> python scripts/jalankan_lokal.py` dan buka `http://127.0.0.1:8080/`.

## Endpoint API

Empat endpoint CRUD peminjaman:

| Operasi | Endpoint | Fungsi |
| --- | --- | --- |
| Create | `POST /peminjaman` | Mencatat transaksi dan mengembalikan HTTP 201. Unit yang masih dipinjam menghasilkan 409. |
| Read | `GET /peminjaman` | Membaca daftar dengan filter opsional `kodeKomponen` dan `status`. |
| Update | `PATCH /peminjaman/{id}` | Mengubah nama, alamat email, atau tenggat. Isi body dengan `{"kembalikan": true}` untuk mencatat pengembalian. |
| Delete | `DELETE /peminjaman/{id}` | Menghapus transaksi yang sudah selesai. Respons sukses 204. |

Kirim `kodeKomponen`, `namaPeminjam`, `emailPeminjam`, dan `batasKembali` pada POST. Tenggat harus berada di masa depan dengan format ISO 8601 dan zona waktu, misalnya `2026-11-27T15:00:00+07:00`. Untuk GET, nilai status yang tersedia adalah `Aktif`, `Terlambat`, dan `Dikembalikan`.

Alur pengajuan mahasiswa:

| Route | Akses | Fungsi |
| --- | --- | --- |
| `POST /pengajuan` | publik | Mahasiswa mengirim `kodeKomponen`, `namaPemohon`, `nim`, `emailPemohon`, `keperluan`, dan `durasiHari` (1 sampai 14). Respons 201 berisi ID pengajuan. 409 bila unit sedang dipinjam atau pemohon yang sama masih punya pengajuan menunggu untuk unit itu. |
| `GET /pengajuan/{id}` | publik, ID sebagai kunci | Status satu pengajuan beserta tenggat bila disetujui. Tidak memuat NIM atau email. |
| `GET /pengajuan` | kode akses | Daftar pengajuan lengkap, filter `status`. |
| `PATCH /pengajuan/{id}` | kode akses | `{"setujui": true}` (opsional `batasKembali`, `catatan`) membuat peminjaman. `{"tolak": true, "catatan": "..."}` menolak. 409 bila unit sudah diambil pengajuan lain. |
| `DELETE /pengajuan/{id}` | kode akses | Menghapus catatan pengajuan yang sudah diproses. |

Route publik tidak punya kode akses, sehingga perlindungannya adalah validasi input, pencegahan pengajuan ganda, dan reserved concurrency Lambda.

## Menjalankan proyek

1. Ikuti [panduan deployment](docs/PANDUAN_AWS.md) untuk menyiapkan DynamoDB, Lambda, Function URL, dan jalur pengingat. Semua langkahnya juga tersedia sebagai skrip `scripts/pulihkan_aws.sh`.
2. Jalankan `python scripts/kemas_lambda.py` untuk menghasilkan `dist/lambda-track-c.zip`. Upload ZIP tersebut ke Lambda Python 3.12 dengan handler `loan_api.handler`.
3. Gunakan [contoh event](event/get-peminjaman.json) pada fitur Lambda Test.
4. Gunakan `scripts/uji_http.py --url URL --region us-east-1` untuk menguji route dengan kode akses aplikasi. URL yang dipakai adalah Function URL. Skrip membaca `WEB_ACCESS_TOKEN` dari environment atau memintanya secara interaktif.
5. Gunakan [rancangan sistem](docs/RANCANGAN.md) untuk memahami model data, transaksi DynamoDB, dan pengembangan pengingat.

## Pengujian, demo, dan pengumpulan

- [Bukti pengujian](docs/BUKTI_PENGUJIAN.md): respons API, data di DynamoDB, persistence setelah restart, skenario failure dan recovery, kontrol keamanan, serta monitoring.
- `scripts/uji_ketahanan.py` menjalankan uji persistence (restart Lambda) dan failure/recovery (reserved concurrency 0 menghasilkan HTTP 429, lalu dipulihkan) pada deployment yang berjalan.
- [Naskah demo video](docs/DEMO.md) berdurasi 4 sampai 5 menit.

## Membersihkan resource

Setelah demo dan pengumpulan, hentikan resource berbayar. Cadangkan data lebih dulu bila masih diperlukan.

~~~bash
scripts/pulihkan_aws.sh simpan       # opsional: cadangkan isi tabel
scripts/pulihkan_aws.sh bersihkan    # hapus rule, Lambda, Function URL, topic SNS, stack dan tabel
scripts/pulihkan_aws.sh status       # pastikan semua sudah tidak ada
~~~

Sebelum mengumpulkan, pastikan repository dapat diakses penilai, `git grep -n -i -E "AKIA|aws_session_token"` tidak menemukan nilai kredensial, Function URL di dokumen sudah dihapus atau tidak aktif, dan resource sudah dibersihkan.

Untuk pengujian lokal tanpa AWS, pasang dependency dari `requirements-dev.txt` lalu jalankan `python -m unittest discover -s tests -v`. Tanpa `DDB_ENDPOINT_URL`, tes memakai Moto. Jika memiliki DynamoDB Local, set env tersebut ke URL lokal untuk menjalankan tes integrasi dan skenario request bersamaan pada database lokal.

Fungsi `reminder_preview.handler` menghitung kandidat dalam mode PREVIEW, mengirim satu ringkasan ke topic SNS dalam mode SNS, atau mengirim email per peminjam lewat SES dalam mode SEND. Mode SNS dan SEND menandai setiap transaksi agar pengingat tidak terkirim dua kali. Status pengingat ditampilkan di website, dan dashboard menandai transaksi yang akan jatuh tempo walaupun email tidak dikirim. Panduan deployment menjelaskan penyesuaian yang dipakai ketika API Gateway, Scheduler, dan SES ditolak.
