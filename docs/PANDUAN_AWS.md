# Panduan deployment AWS Academy Learner Lab untuk Website CRSP

Dokumen ini adalah deployment plan yang sudah dijalankan dan diuji di AWS Academy Learner Lab, Region `us-east-1` (deployment terakhir 10 Desember 2026). Alur request memakai Lambda Function URL, Lambda, dan DynamoDB. Alur pengingat memakai EventBridge rule, Lambda, dan SNS. CloudWatch dipakai untuk log dan metrik, sedangkan CloudFormation dipakai satu kali untuk membuat tabel.

Rancangan awal memakai API Gateway, EventBridge Scheduler, dan Amazon SES. Ketiganya ditolak oleh Learner Lab dengan `AccessDeniedException`, baik saat dibuat langsung maupun lewat CloudFormation dengan `LabRole`. Karena itu diganti dengan layanan yang diizinkan, seperti dijelaskan di bagian "Penyesuaian terhadap pembatasan Learner Lab".

## 1. Persiapan

1. Buka Learner Lab dari kelas, pilih **Start Lab**, lalu tunggu sampai statusnya hijau.
2. Pilih **AWS Details**, lalu salin blok kredensial AWS CLI. Kredensial ini sementara dan hanya berlaku selama sesi lab. Jangan simpan di repository.
3. Pasang AWS CLI v2 dan Python 3.12. Semua perintah di dokumen ini memakai Bash.
4. Clone repository dan masuk ke foldernya.

```bash
git clone https://github.com/AnthonyS051105/CRSP-Component-Loan.git
cd CRSP-Component-Loan
```

## 2. Deployment cepat dengan satu skrip

Kredensial lab berganti setiap sesi dan resource bisa hilang saat lab di-reset, jadi seluruh langkah di bagian 3 sudah dibuat menjadi skrip yang aman dijalankan berulang.

```bash
scripts/pulihkan_aws.sh kredensial   # tempel kredensial AWS CLI, lalu tekan Ctrl-D
scripts/pulihkan_aws.sh              # buat atau perbarui semua resource, lalu uji HTTP
scripts/pulihkan_aws.sh status       # cek resource dan URL
scripts/pulihkan_aws.sh simpan       # cadangkan isi tabel sebelum sesi habis
```

Skrip membaca atau membuat dua berkas di `~/.config/crsp/` dengan izin 600, di luar repository. Berkas `web_access_token` berisi kode akses pengurus yang dibuat otomatis. Berkas `email_pengurus` berisi alamat penerima ringkasan pengingat. Setelah deployment selesai, skrip mencetak URL website. Setiap sesi baru menghasilkan URL dan topic SNS baru, sehingga email konfirmasi langganan perlu diklik lagi.

## 3. Langkah manual

### 3.1 Tabel DynamoDB lewat CloudFormation

Role login lab (`voclabs`) tidak boleh menjalankan `dynamodb:CreateTable`. Tabel dibuat lewat CloudFormation dengan service role `LabRole`, yang memiliki izin DynamoDB.

```bash
aws cloudformation create-stack --region us-east-1 --stack-name crsp-track-c-ddb \
  --template-body file://infra/dynamodb-cloudformation.yaml \
  --role-arn arn:aws:iam::ACCOUNT_ID:role/LabRole
aws cloudformation wait stack-create-complete --region us-east-1 --stack-name crsp-track-c-ddb
```

Tabel bernama `lab-loan-track-c` memakai partition key `pk` bertipe String dan kapasitas On-demand. Item `PINJAM#<uuid>` berisi transaksi dan `AKTIF#<kode>` menandai unit yang sedang dipinjam. Item `AJUKAN#<uuid>` berisi pengajuan mahasiswa dan `MENUNGGU#<kode>#<NIM>` mencegah pengajuan ganda. Tabel tidak memerlukan indeks tambahan.

### 3.2 Lambda Peminjaman

1. Jalankan `python scripts/kemas_lambda.py` untuk menghasilkan `dist/lambda-track-c.zip`.
2. Buat fungsi `lab-loan-api-track-c` dengan runtime Python 3.12, handler `loan_api.handler`, memori 256 MB, timeout 15 detik, dan execution role `LabRole`. Saat fase init, fungsi sudah membuat client DynamoDB dan menyiapkan halaman, sehingga request pertama tidak menunggu inisialisasi.
3. Set environment variable `TABLE_NAME=lab-loan-track-c`. Set `WEB_ACCESS_TOKEN` ke kode acak yang dibuat sendiri dengan `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Simpan kode itu secara privat dan jangan masukkan ke Git.
4. Jalankan Lambda Test dengan `event/get-peminjaman.json`. Ganti `ISI_KODE_AKSES_PETUGAS` di console dengan token Anda. Untuk tabel kosong, hasilnya `statusCode: 200` dan `body: "[]"`.

### 3.3 Function URL

Function URL pengganti API Gateway dibuat dengan auth type NONE. Halaman, katalog, pengiriman pengajuan, dan cek status pengajuan bersifat publik, sedangkan route peminjaman dan pengelolaan pengajuan tetap meminta kode akses Bearer yang diperiksa Lambda. Function URL publik membutuhkan dua statement pada resource-based policy. Jika salah satunya tidak ada, setiap request mendapat HTTP 403.

```bash
aws lambda create-function-url-config --function-name lab-loan-api-track-c --auth-type NONE
aws lambda add-permission --function-name lab-loan-api-track-c \
  --statement-id FunctionURLAllowPublicAccess --action lambda:InvokeFunctionUrl \
  --principal '*' --function-url-auth-type NONE
aws lambda add-permission --function-name lab-loan-api-track-c \
  --statement-id FunctionURLInvokeAllowPublicAccess --action lambda:InvokeFunction \
  --principal '*' --invoked-via-function-url
aws lambda put-function-concurrency --function-name lab-loan-api-track-c \
  --reserved-concurrent-executions 10
```

Perintah terakhir memasang reserved concurrency 10 sebagai pengganti throttling API Gateway. Request di atas batas itu dijawab HTTP 429.

### 3.4 Pengingat dengan EventBridge dan SNS

1. Buat topic SNS `crsp-pengingat-track-c`, lalu daftarkan email pengurus sebagai langganan. AWS mengirim email konfirmasi, dan langganan baru aktif setelah link di email itu diklik.
2. Buat fungsi `lab-loan-reminder-track-c` dengan ZIP yang sama, runtime Python 3.12, handler `reminder_preview.handler`, timeout 90 detik, dan role `LabRole`. Set `TABLE_NAME`, `REMINDER_MODE=SNS`, dan `SNS_TOPIC_ARN` ke ARN topic tadi.
3. Buat EventBridge rule `crsp-reminder-track-c` dengan `rate(5 minutes)`. Jadikan Lambda Pengingat sebagai target dengan input `{}`, lalu izinkan `events.amazonaws.com` memanggil fungsi tersebut dengan source ARN rule itu.
4. Rule dibuat dalam keadaan DISABLED. Nyalakan hanya saat pengujian dengan `aws events enable-rule --name crsp-reminder-track-c`, lalu matikan lagi dengan `disable-rule`.

Mode pengingat diatur oleh `REMINDER_MODE`. Mode `PREVIEW` hanya menghitung kandidat, mode `SNS` mengirim satu ringkasan ke pengurus, dan mode `SEND` mengirim email per peminjam lewat SES jika akun mengizinkannya. Mode `SNS` dan `SEND` sama-sama memakai klaim di DynamoDB sehingga satu transaksi tidak dikirim dua kali. Jika hasil publish tidak pasti, klaim dipertahankan. Periksa log sebelum membersihkannya.

## 4. Uji dan bukti

Jalankan dari root repository. Skrip membaca `WEB_ACCESS_TOKEN` dari environment atau meminta kodenya secara interaktif. Log yang dihasilkan tidak memuat kode akses.

```bash
set -o pipefail
export WEB_ACCESS_TOKEN="$(cat ~/.config/crsp/web_access_token)"
URL="$(cat ~/.config/crsp/function_url)"
python scripts/uji_http.py --url "$URL" --region us-east-1 \
  --kode CRSP-ESP32-01 --simpan-bukti 2>&1 | tee docs/bukti/uji-http.log
python scripts/uji_ketahanan.py --url "$URL" 2>&1 | tee docs/bukti/uji-ketahanan.log
```

`uji_http.py` memeriksa katalog publik, 401 tanpa kode akses, 201 untuk create, 200 untuk read dan update, 409 untuk pinjaman ganda, 422 untuk input tidak valid, 204 untuk delete, serta alur pengajuan mahasiswa dari kirim, cek status, disetujui, sampai dikembalikan. Opsi `--simpan-bukti` menyisakan satu transaksi selesai yang bisa dicocokkan dengan item `PINJAM#<uuid>` di DynamoDB. `uji_ketahanan.py` memaksa Lambda restart lewat perubahan konfigurasi, lalu menyetel reserved concurrency ke 0 (HTTP 429) dan memulihkannya ke 10, sambil memastikan data tetap terbaca.

Hasil uji 10 Desember 2026 tersimpan di `docs/bukti/` dan dirangkum di [BUKTI_PENGUJIAN.md](BUKTI_PENGUJIAN.md).

## 5. Penyesuaian terhadap pembatasan Learner Lab

| Layanan rancangan awal | Hasil di Learner Lab | Pengganti |
| --- | --- | --- |
| API Gateway HTTP API | `apigateway:POST` ditolak, juga lewat REST API, quick-create, Region us-west-2, dan CloudFormation dengan `LabRole` | Lambda Function URL dengan reserved concurrency |
| EventBridge Scheduler | `scheduler:CreateSchedule` ditolak | EventBridge scheduled rule |
| Amazon SES | `ses:SendEmail` dan `ses:CreateEmailIdentity` ditolak | Amazon SNS ke email pengurus |
| DynamoDB `CreateTable` langsung | Ditolak untuk role login | CloudFormation dengan service role `LabRole` |

Function URL tidak punya stage, custom domain, atau authorizer bawaan. SNS hanya mengirim ke alamat yang sudah mengonfirmasi langganan, sehingga pengingat dikirim sebagai satu ringkasan ke pengurus dan tidak langsung ke tiap peminjam. Jika akun lab memberi izin untuk API Gateway, Scheduler, dan SES, aplikasi bisa kembali ke rancangan awal tanpa mengubah kode. Cukup tambahkan HTTP API di depan fungsi yang sama, ganti rule dengan schedule, dan set `REMINDER_MODE=SEND`.

Jika ada hambatan lain, periksa hal berikut.

| Hambatan | Langkah |
| --- | --- |
| Request ke Function URL mendapat 403 | Pastikan kedua statement izin di bagian 3.3 ada. Statement kedua harus memakai `--invoked-via-function-url`. |
| Lambda dibuat tetapi gagal membaca tabel | Periksa nama tabel, Region, dan execution role. Log CloudWatch menampilkan `ResourceNotFoundException` jika tabel belum ada. |
| Token ditolak dengan 401 | Pastikan header `Authorization: Bearer` memakai kode yang sama dengan `WEB_ACCESS_TOKEN` di Lambda. |
| Email SNS tidak diterima | Pastikan langganan berstatus Confirmed dan cek folder spam. |
| `ExpiredToken` | Sesi lab berakhir. Start Lab lagi dan jalankan `scripts/pulihkan_aws.sh kredensial`. |

## 6. Membersihkan resource

```bash
scripts/pulihkan_aws.sh simpan              # opsional: cadangkan isi tabel ke ~/.config/crsp/
scripts/pulihkan_aws.sh bersihkan           # ketik HAPUS untuk konfirmasi
scripts/pulihkan_aws.sh status              # pastikan semua resource sudah tidak ada
```

Perintah `bersihkan` menghapus target dan rule EventBridge, Function URL, kedua Lambda, topic SNS, serta stack CloudFormation beserta tabel DynamoDB. Log group CloudWatch tidak dikenai biaya berarti untuk volume demo, tetapi bisa dihapus manual dari console.

## 7. Menjalankan lokal

Siapkan Python 3.12 dan DynamoDB Local pada loopback, lalu jalankan server demo.

```bash
python -m pip install 'boto3>=1.35,<2'
export DDB_ENDPOINT_URL='http://127.0.0.1:8000'
export WEB_ACCESS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf '%s\n' "$WEB_ACCESS_TOKEN"
python scripts/jalankan_lokal.py
```

Buka http://127.0.0.1:8080/ dan gunakan kode yang dicetak terminal. Untuk menjalankan tes, pasang dependency dari `requirements-dev.txt`, lalu jalankan `python -m unittest discover -s tests -v`. Jangan gunakan data peminjam asli di lingkungan demo.

## Rujukan AWS

- [Lambda Function URL](https://docs.aws.amazon.com/lambda/latest/dg/urls-invocation.html)
- [Kontrol akses Function URL](https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html)
- [Izin akses transaksi DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)
- [EventBridge scheduled rule](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-create-rule-schedule.html)
- [Amazon SNS email subscription](https://docs.aws.amazon.com/sns/latest/dg/sns-email-notifications.html)
- [AWS CloudFormation service role](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-iam-servicerole.html)
- [DynamoDB Local](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.DownloadingAndRunning.html)
