# Panduan AWS Learner Lab untuk Website CRSP

Mulai dengan tiga layanan inti dalam satu Region. API Gateway memberi URL untuk website dan route CRUD, Lambda menjalankan kode ketika dipanggil, dan DynamoDB menyimpan transaksi serta menjaga aturan satu peminjaman aktif per unit. Pengingat muncul di dashboard dengan tiga layanan ini. CloudWatch Logs membantu membaca log Lambda tanpa menambah komponen pada jalur request. Setelah alur inti lulus, gunakan Scheduler dan SES jika lab Anda mengizinkan pengiriman email terjadwal.

## 1. Siapkan source code dan sesi AWS

Ekstrak ZIP utama. Jika ingin mempertahankan riwayat commit, jalankan dari folder yang berisi bundle.

```bash
git clone week12-track-c.bundle lab-loan-track-c
cd lab-loan-track-c
git log --oneline
```

Buat repository GitHub kosong yang bisa diakses penilai. Ganti USERNAME, lalu jalankan `git remote set-url origin https://github.com/USERNAME/lab-loan-track-c.git` dan `git push -u origin main`. Salinan source juga ada di `source/` dalam ZIP.

Buka Learner Lab dari kelas, pilih **Start Lab**, lalu buka AWS Console setelah sesi siap. Cek daftar layanan dan Region yang didukung di materi lab. Gunakan satu Region yang diizinkan untuk DynamoDB, Lambda, API Gateway, dan layanan pengingat jika tersedia. Gunakan AWS CLI v2 untuk perintah opsional. Jika Anda memakainya, ambil kredensial sementara yang mencakup access key, secret key, dan session token dari portal, lalu set profilnya di luar repository.

```bash
export AWS_PROFILE=learner-lab
export AWS_DEFAULT_REGION='REGION_LAB'
aws sts get-caller-identity
```

Jika portal menggunakan environment variables secara langsung, lewati baris AWS_PROFILE. Perintah CLI di dokumen ini menggunakan Bash atau Git Bash.

## 2. Buat tabel DynamoDB

Buka **DynamoDB → Tables → Create table**. Isi nama `lab-loan-track-c`, partition key `pk` bertipe String, dan tanpa sort key. Pilih **On-demand** jika diizinkan. Tunggu status Active. Alternatif CLI memakai definisi yang sama.

```bash
aws dynamodb create-table --cli-input-json file://infra/dynamodb-table.json
aws dynamodb wait table-exists --table-name lab-loan-track-c
```

Katalog awal berasal dari `lambda_src/katalog_crsp.json`. Nama, tahun, asal proyek, dan kondisi dalam file tersebut merupakan contoh. Katalog dapat diganti dengan data yang sudah diverifikasi pengurus sebelum Lambda dikemas ulang. Item `PINJAM#<uuid>` berisi transaksi. Item `AKTIF#<kode>` menandai unit yang masih dipinjam dan dilepas saat pengembalian. Penanda tidak ditampilkan di website.

## 3. Siapkan Lambda Peminjaman dan halaman web

1. Buat fungsi `lab-loan-api-track-c` pada **Lambda**, dengan runtime **Python 3.12**.
2. Gunakan execution role yang diizinkan kelas. Jika boleh membuat role khusus, gunakan `infra/lambda-trust-policy.json`, izin CloudWatch Logs seperti `AWSLambdaBasicExecutionRole`, dan `infra/lambda-dynamodb-policy.json` setelah mengisi REGION dan ACCOUNT_ID. Role perlu bisa membaca dan menulis tabel. IAM tetap mengatur akses antarlayanan.
3. Pada **Code → Upload from → .zip file**, unggah `lambda-track-c.zip` dari folder hasil ekstrak. Atur handler menjadi `loan_api.handler`. Bila sudah mengubah source, jalankan `python scripts/kemas_lambda.py` dan unggah `dist/lambda-track-c.zip`.
4. Di **Configuration → Environment variables**, set `TABLE_NAME=lab-loan-track-c`. Set `WEB_ACCESS_TOKEN` ke kode acak yang Anda buat sendiri dengan `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Salin kode itu ke konfigurasi Lambda dan simpan secara privat. Kode akses minimal 32 karakter. Jangan set `DDB_ENDPOINT_URL` di Lambda. Atur timeout aplikasi sekitar 15 detik.
5. Buat Lambda Test event privat dari file `event/get-peminjaman.json`. Ganti bagian `ISI_KODE_AKSES_PETUGAS` di console dengan token Anda, lalu jalankan tes. Untuk tabel kosong, output menunjukkan `statusCode: 200` dan `body: "[]"`. Saat mengambil screenshot, tampilkan respons tes dan hindari bagian header yang berisi kode akses.

Katalog dapat dibaca tanpa kode akses. Dashboard pengurus menggunakan kode akses, yang dikirim sebagai Bearer token melalui HTTPS. Lambda memvalidasinya sebelum menjalankan operasi CRUD. Kode akses tidak disimpan di source, pada URL, atau di browser storage. Petugas perlu masuk kembali setelah memuat ulang halaman. Mekanisme ini memakai satu kode akses untuk demo kelas. Akun petugas individual memerlukan mekanisme login terpisah.

## 4. Buat HTTP API dan hubungkan website

Di **API Gateway → Create API**, pilih **HTTP API**. Buat integrasi ke `lab-loan-api-track-c` dengan **payload 2.0**. Kaitkan enam route berikut dengan fungsi yang sama.

| Route | Kegunaan |
| --- | --- |
| `GET /` | Membuka website CRSP dengan katalog dan akses pengurus. |
| `GET /katalog` | Membaca metadata contoh dan ketersediaan unit tanpa data peminjam. |
| `GET /peminjaman` | Membaca daftar dari browser atau skrip uji. |
| `POST /peminjaman` | Mencatat transaksi baru. |
| `PATCH /peminjaman/{id}` | Memperbarui data atau mencatat pengembalian. |
| `DELETE /peminjaman/{id}` | Menghapus transaksi yang sudah dikembalikan. |

Atur authorizer API Gateway untuk route di atas ke **NONE**. `GET /` dan `GET /katalog` bersifat publik. Empat route CRUD tetap dilindungi oleh pemeriksaan token di Lambda. Jika pernah menggunakan paket versi sebelumnya yang memakai AWS_IAM pada route, ubah ke NONE pada keenam route versi CRSP. Contoh CLI untuk satu route yang sudah ada:

```bash
aws apigatewayv2 get-routes --api-id 'ID_API' \
  --query 'Items[].{Key:RouteKey,ID:RouteId,Auth:AuthorizationType,Target:Target}'

aws apigatewayv2 update-route --api-id 'ID_API' \
  --route-id 'ID_ROUTE' --authorization-type NONE
```

Pastikan API Gateway memiliki izin `lambda:InvokeFunction` pada resource-based policy Lambda. Jika wizard belum menambahkannya, buka konfigurasi integrasi atau tambahkan izin yang dibatasi ke API dan stage proyek sesuai kebijakan lab.

Pada **Stages**, cek `$default` dengan **Auto-deploy** atau deploy perubahan jika memakai stage manual. Buka **Invoke URL** di browser. Untuk stage bernama `dev`, gunakan URL yang menyertakan `/dev/`. Website dan API berasal dari domain dan stage yang sama, sehingga setup ini tidak memerlukan CORS atau hosting web terpisah.

## 5. Uji website dan catat bukti AWS

1. Buka Invoke URL. Pastikan katalog tampil tanpa masuk. Di bagian Pengurus, masukkan kode akses. Simpan screenshot katalog dan dashboard tanpa merekam kode.
2. Buat transaksi dengan kode `CRSP-ESP32-01`, nama dan email demo, serta tenggat di masa depan. Kartu katalog berubah dari Tersedia menjadi Dipinjam. Form memakai WIB. Respons API menyimpan UTC.
3. Coba kode yang sama saat transaksi masih terbuka. Website menampilkan penolakan. Ubah nama lewat tombol **Edit**, lalu pilih **Kembalikan**. Status transaksi berpindah ke Dikembalikan dan kartu katalog kembali Tersedia. Jika perlu, catat peminjaman baru untuk membuktikan unit bisa dipinjam lagi.
4. Tinggalkan satu catatan demo selesai untuk screenshot tabel DynamoDB. Cari item `PINJAM#<uuid>` dan cocokkan kode unit atau ID dengan hasil API.
5. Jalankan skrip untuk merekam respons HTTP. Skrip akan meminta kode akses tanpa menampilkannya dan menyisakan satu catatan selesai bila opsi `--simpan-bukti` dipakai.

```bash
mkdir -p bukti
set -o pipefail
python scripts/uji_http.py --url 'HTTPS_INVOKE_URL' \
  --region 'REGION_LAB' --kode CRSP-ESP32-01 --simpan-bukti 2>&1 | tee bukti/uji-http-track-c.txt
```

Pilih dengan `--kode` unit contoh yang masih tersedia. Skrip memeriksa katalog publik serta 201 untuk create, 200 untuk read dan update, 409 untuk pinjaman ganda, 422 untuk input tidak valid, serta 204 untuk delete. Screenshot AWS yang perlu disimpan adalah daftar route dan integrasinya, output Lambda Test 200, execution role yang digunakan, item demo DynamoDB, dan website di Invoke URL. Simpan bukti aktual pada `Lampiran_Bukti_AWS_Track_C.docx`.

## 6. Sambungkan pengingat otomatis

Mulai dengan fungsi bernama `lab-loan-reminder-track-c`. Unggah ZIP Lambda yang sama, gunakan runtime Python 3.12, handler `reminder_preview.handler`, dan timeout **90 detik**. Fungsi ini tidak dilalui HTTP API. Set `TABLE_NAME` ke tabel yang sama dan `REMINDER_MODE=PREVIEW`. Role preview perlu izin `dynamodb:Scan` pada tabel serta CloudWatch Logs. Buat satu transaksi demo aktif dengan tenggat dalam 24 jam, kemudian uji fungsi dengan event `{}`. Output menampilkan jumlah kandidat.

Untuk mengaktifkan email pada Learner Lab yang mendukungnya:

1. Buka Amazon SES pada Region yang Anda pilih. Verifikasi identitas pengirim. Jika SES masih sandbox, verifikasi juga alamat penerima demo atau gunakan mailbox simulator. Isi email terverifikasi tersebut pada transaksi di website CRSP.
2. Gunakan role yang memiliki `dynamodb:Scan`, `dynamodb:GetItem`, `dynamodb:UpdateItem`, dan `ses:SendEmail`. Contoh policy tersedia di `infra/lambda-reminder-policy.json`. Isi nama identitas pada ARN dengan email atau domain yang diverifikasi. Untuk log gunakan izin CloudWatch seperti pada fungsi Peminjaman.
3. Set `SES_FROM_EMAIL` ke pengirim yang terverifikasi. Set `SES_REGION` jika SES berada di Region berbeda. Set `REMINDER_MODE=SEND` setelah akun dan izin pengiriman siap.
4. Buka **EventBridge Scheduler → Create schedule**. Buat recurring schedule `rate(5 minutes)`. Matikan flexible time window bila ingin waktu demo lebih mudah diperkirakan. Targetnya Lambda `lab-loan-reminder-track-c` dengan payload kosong `{}`. Role Scheduler perlu mempercayai `scheduler.amazonaws.com` dan memiliki `lambda:InvokeFunction` pada fungsi pengingat. Template izin ada di `infra/scheduler-invoke-policy.json` dan trust policy ada di `infra/scheduler-trust-policy.json`. Isi placeholder Region dan akun, lalu sesuaikan nama schedule group jika memakai grup selain default. Gunakan role yang diizinkan kelas.
5. Verifikasi invocation di CloudWatch dan lihat hasil email bila menggunakan kotak masuk yang terverifikasi. Pilih **Muat ulang data** di website. Status Terkirim berarti permintaan diterima oleh SES dan timestamp tersimpan, sementara bukti diterima di kotak masuk diperiksa terpisah. Uji dengan alamat sendiri untuk demo awal.

Fungsi memilih pinjaman yang tenggatnya masih di masa depan dan maksimal 24 jam lagi. DynamoDB mencegah dua invocation memproses transaksi yang sama. Jika hasil permintaan ke SES tidak pasti, klaim pengiriman tetap tersimpan agar pesan tidak dikirim ulang otomatis. Lihat log sebelum membersihkan klaim di DynamoDB. Jangan bersihkan klaim tanpa memastikan hasil pengiriman.

Jika SES tidak diizinkan, website tetap menampilkan tanda **Segera jatuh tempo** pada peminjaman aktif yang akan jatuh tempo dalam 24 jam. Dashboard mengambil data ulang setiap menit selama halaman terbuka dan aktif sesudah petugas masuk. Jalur ini memberi pengingat kepada petugas saat menggunakan website dan tidak mengirim email kepada peminjam. Untuk bukti, buat transaksi demo dengan tenggat beberapa jam ke depan, lalu tangkap layar tanda tersebut.

Jika Scheduler ditolak tetapi SES dan EventBridge **scheduled rule** diizinkan, gunakan satu rule pada event bus default dengan `rate(5 minutes)` dan target Lambda Pengingat. Rule terjadwal adalah fitur legacy dan hanya dipakai sebagai substitusi Scheduler. Pastikan resource-based policy Lambda mengizinkan `events.amazonaws.com` memanggil fungsi dengan source ARN rule proyek. Buat satu mekanisme jadwal saja. Jika keduanya tidak diizinkan, jalankan Lambda Test untuk preview atau gunakan pengingat dashboard. Jadwal demo dapat dinonaktifkan setelah pengujian sesuai arahan kelas.

### Jika layanan inti dibatasi

| Hambatan | Langkah dan perubahan desain |
| --- | --- |
| AWS menolak HTTP API di Region yang dipilih | Cek Region yang diizinkan oleh kelas. Jika HTTP API tetap tidak tersedia dan dosen mengizinkan perubahan desain, gunakan Lambda Function URL bila diizinkan lab. Aktifkan URL pada fungsi Peminjaman dengan auth type NONE. URL publik menampilkan halaman masuk dan Lambda tetap meminta kode akses pada CRUD. Console dapat menyiapkan policy pemanggilan Function URL. Jika IAM lab menolaknya, jangan gunakan URL tersebut. ZIP mendukung bentuk event Function URL. Ganti Invoke URL pada skrip uji dan dokumentasikan bukti URL. |
| Lambda dapat dibuat tetapi gagal membaca atau menulis tabel | Periksa Region, nama tabel, dan execution role yang disediakan lab. Buat satu tabel sebagai uji nyata, jalankan Lambda Test, lalu lakukan POST dan GET dari website. Melihat nama layanan di console saja belum membuktikan izin operasi. |
| DynamoDB tidak diizinkan | Ajukan pengganti penyimpanan kepada dosen. Salah satu rancangan demo kecil adalah private S3 bucket dengan satu objek JSON, conditional write menggunakan ETag, serta percobaan ulang saat data berubah. Jalur yang diusulkan adalah browser → API Gateway → Lambda → S3. Pengganti ini memerlukan perubahan kode penyimpanan dan izin, sehingga paket Week 12 memakai DynamoDB. |
| Lambda tidak diizinkan | Periksa Region dan role yang disediakan. Jika fungsi memang tidak dapat dibuat, minta persetujuan untuk konfigurasi Learner Lab lain atau penggunaan Track B yang sudah disiapkan. Kode Track C pada paket ini membutuhkan Lambda. |
| CloudWatch Logs tidak dapat dibuka | Simpan respons Lambda Test, bukti route, output HTTP, dan item DynamoDB. Catat keterbatasan akses log. |

Izin AWS Academy mengikuti kelas dan Region. Arsitektur inti dianggap terverifikasi setelah tabel Active, Lambda Test lulus, dan website berhasil membuat serta membaca transaksi pada sesi Learner Lab Anda.

## 7. Jalankan lokal bila ingin memeriksa sebelum deployment

Siapkan Python 3.12 dan DynamoDB Local pada loopback. Instal dependency lokal lalu jalankan server demo.

```bash
python -m pip install 'boto3>=1.35,<2'
export DDB_ENDPOINT_URL='http://127.0.0.1:8000'
export WEB_ACCESS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf '%s\n' "$WEB_ACCESS_TOKEN"
python scripts/jalankan_lokal.py
```

Buka http://127.0.0.1:8080/. Gunakan kode yang dicetak terminal. Local server menggunakan event berbentuk payload 2.0 dan DynamoDB lokal. Jangan gunakan data peminjam asli di lingkungan demo.

## 8. Rakit pengumpulan

Tautkan repository yang bisa diakses penilai. Lampirkan bukti web, Lambda Test, route, dan item DynamoDB. Design brief dua halaman memuat use case, pilihan Track C, entitas, empat endpoint CRUD, dan diagram. Tambahkan lampiran sebelum ekspor PDF. Format nama sesuai instruksi kelas adalah `536237_Yohanes_Anthony_Saputra_CC.pdf` atau `536237_Yohanes_Anthony_Saputra_CC.zip`.

## Rujukan AWS

- [Integrasi Lambda untuk HTTP API](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html)
- [Pemanggilan Lambda oleh API Gateway](https://docs.aws.amazon.com/lambda/latest/dg/services-apigateway.html)
- [Izin akses transaksi DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)
- [EventBridge Scheduler untuk Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-eventbridge-scheduler.html)
- [Amazon SES sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)
- [EventBridge scheduled rule](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-create-rule-schedule.html)
- [Lambda Function URL](https://docs.aws.amazon.com/lambda/latest/dg/urls-invocation.html)
- [Amazon S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)
- [DynamoDB Local](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.DownloadingAndRunning.html)
