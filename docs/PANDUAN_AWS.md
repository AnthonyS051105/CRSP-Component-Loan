# Panduan pengerjaan Week 12 Track C

Briefing Week 12 meminta diagram arsitektur, design brief 1 sampai 2 halaman, repository dengan README, starter code, deployment plan dan commit bertahap, serta bukti AWS berupa screenshot dan output uji. Bagian Track C menekankan route API, pengujian fungsi, dan izin penyimpanan. Panduan ini memakai Python 3.12 pada Lambda, HTTP API dengan AWS IAM, dan satu tabel DynamoDB.

## 1. Ekstrak paket dan siapkan GitHub

Dari folder yang berisi `week12-track-c.bundle`:

```bash
git clone week12-track-c.bundle lab-loan-track-c
cd lab-loan-track-c
git log --oneline
```

Folder `source/` pada ZIP berisi salinan file yang sama. Clone bundle untuk mempertahankan commit. Buat repository kosong di GitHub dengan nama `lab-loan-track-c` atau nama proyek pilihan Anda. Ganti USERNAME dan nama repository pada URL sesuai akun Anda.

```bash
git remote set-url origin https://github.com/USERNAME/lab-loan-track-c.git
git push -u origin main
```

Pilih pengaturan akses yang dapat dipakai dosen atau asisten untuk membuka repository. Setelah deployment, simpan ringkasan hasil aktual dan buat satu commit lanjutan. Folder `bukti/` diabaikan Git. Simpan screenshot dan output lengkap pada berkas pengumpulan.

## 2. Aktifkan Learner Lab dan siapkan AWS CLI

1. Buka AWS Learner Lab dari kelas. Pilih **Start Lab** dan buka AWS Console dari halaman lab setelah sesi siap.
2. Gunakan satu Region yang diizinkan kelas untuk DynamoDB, Lambda, dan API Gateway. Region ditampilkan pada pemilih di bagian atas AWS Console. Catat kode Region, misalnya `us-east-1` jika diizinkan.
3. Pasang AWS CLI v2 di laptop bila belum tersedia. Dari **AWS Details** atau bagian kredensial lab, salin nilai access key, secret key, dan session token sesuai petunjuk portal. Jika menyimpan profil bernama `learner-lab` di luar repository pada file `~/.aws/credentials`, gunakan format berikut dan isi nilainya hanya pada perangkat sendiri.

```ini
[learner-lab]
aws_access_key_id = ISI_ACCESS_KEY
aws_secret_access_key = ISI_SECRET_KEY
aws_session_token = ISI_SESSION_TOKEN
```

Blok shell di bawah untuk Bash atau Git Bash. Jika memakai kredensial dari environment terminal, lewati baris `export AWS_PROFILE`. Setiap kali sesi kedaluwarsa, ambil kredensial sementara terbaru dari portal lab.

```bash
export AWS_PROFILE=learner-lab
export AWS_DEFAULT_REGION='REGION_YANG_DIIZINKAN'
aws sts get-caller-identity
```

Jangan masukkan kredensial ke source atau screenshot. Perintah `get-caller-identity` memeriksa akun aktif. Izin untuk target tertentu tetap perlu dibuktikan dari operasi yang dilakukan pada langkah berikutnya.

## 3. Buat tabel DynamoDB

**Tujuan:** menyiapkan penyimpanan transaksi dan penanda pinjaman aktif. Di AWS Console pilih **DynamoDB → Tables → Create table**.

- Table name `lab-loan-track-c`.
- Partition key `pk`, tipe **String**.
- Kosongkan sort key.
- Gunakan **On-demand** jika diizinkan. Jika lab hanya mengizinkan mode lain, ikuti pengaturan yang disediakan kelas.

Alternatif AWS CLI berikut memakai konfigurasi yang sama. Pilih salah satu cara agar tabel hanya dibuat sekali.

```bash
aws dynamodb create-table --cli-input-json file://infra/dynamodb-table.json
aws dynamodb wait table-exists --table-name lab-loan-track-c
```

Tunggu status **Active**. Buka detail tabel untuk mencatat ARN yang dipakai saat memeriksa IAM. Item belum ada sampai fungsi menerima request Create.

## 4. Buat fungsi Lambda dan uji akses tabel

**Tujuan:** menjalankan logika aplikasi dan membuktikan execution role dapat mengakses DynamoDB.

1. Buka **Lambda → Functions → Create function → Author from scratch**. Isi nama `lab-loan-api-track-c`, runtime **Python 3.12**.
2. Pilih execution role yang diizinkan Learner Lab. Jika ada role yang disediakan kelas, periksa apakah role tersebut dapat mengakses tabel. Nama role, izin, dan kemampuan untuk memasang role berbeda antar kelas. Jika kelas mengizinkan role khusus, gunakan `infra/lambda-trust-policy.json` sebagai trust policy, tambahkan izin log seperti `AWSLambdaBasicExecutionRole`, dan gunakan `infra/lambda-dynamodb-policy.json` setelah mengganti REGION dan ACCOUNT_ID. Bila IAM dibatasi, pakai role yang disediakan atau mintalah bantuan dosen. Template policy berisi operasi dasar DynamoDB yang juga mengotorisasi aksi Put, Update, dan Delete dalam transaksi.
3. Di **Configuration → Environment variables**, tambah `TABLE_NAME` dengan nilai `lab-loan-track-c`. `DDB_ENDPOINT_URL` hanya untuk pengujian lokal. Biarkan kosong di Lambda. Atur timeout sekitar **15 detik** melalui **General configuration** agar pengujian awal memiliki waktu yang cukup.
4. Pada tab **Code**, pilih **Upload from → .zip file**, lalu pilih `lambda-track-c.zip` dari folder hasil ekstrak. Jika kode sudah Anda ubah, jalankan `python3 scripts/kemas_lambda.py` dari repository dan unggah `dist/lambda-track-c.zip`. Di **Runtime settings**, atur handler menjadi `loan_api.handler`. Pastikan kode dan konfigurasi terbaru tersimpan.
5. Pada tab **Test**, buat event privat `get-peminjaman`. Salin isi `event/get-peminjaman.json`. Pilih **Test**. Dengan tabel baru, output fungsi seharusnya berisi `statusCode: 200` dan `body: "[]"`. Artinya fungsi dapat membaca tabel walaupun masih kosong.

Ambil screenshot hasil **Test** dengan status 200. Dari **Configuration → Permissions**, catat nama execution role dan izin yang relevan. Jika respons 500, lihat pesan pada **Monitor → View CloudWatch logs**. `AccessDeniedException` menunjukkan masalah izin IAM, sedangkan `ResourceNotFoundException` biasanya menunjukkan nama tabel atau Region yang tidak cocok.

## 5. Buat HTTP API dan hubungkan empat route

**Tujuan:** memberi alamat HTTPS yang dapat dipanggil dari klien.

1. Di **API Gateway → Create API**, pilih **HTTP API → Build**. Beri nama `lab-loan-track-c` dan buat API. Jika wizard menawarkan route otomatis, pastikan daftar akhirnya berisi empat route yang disebut di bawah.
2. Pada **Integrations**, buat atau pilih integrasi Lambda yang menunjuk ke `lab-loan-api-track-c`. Gunakan **payload format 2.0**. Bila menggunakan wizard, API Gateway biasanya memasang izin pemanggilan pada resource-based policy Lambda. Periksa pada **Lambda → Configuration → Permissions** atau pada layar integrasi jika API mengembalikan 500. Pemberian izin pemanggilan API Gateway berbeda dari execution role yang dipakai Lambda untuk membaca tabel.
3. Pada **Routes**, buat `POST /peminjaman`, `GET /peminjaman`, `PATCH /peminjaman/{id}`, dan `DELETE /peminjaman/{id}`. Pasangkan keempat route pada integrasi Lambda yang sama. Parameter `{id}` muncul dalam `pathParameters`.
4. Gunakan otorisasi **AWS_IAM** pada keempat route. Jika pengaturan IAM tersedia di console, pasang pada setiap route. Alternatif AWS CLI di bawah memperbarui route yang sudah ada. Salin ID API dari console.

```bash
export API_ID='ID_API_ANDA'
aws apigatewayv2 get-routes --api-id "$API_ID" \
  --query 'Items[].{Key:RouteKey,ID:RouteId,Target:Target,Auth:AuthorizationType}'

aws apigatewayv2 update-route --api-id "$API_ID" \
  --route-id 'ID_ROUTE_YANG_DIUBAH' --authorization-type AWS_IAM
```

Ulangi `update-route` untuk keempat ID dan periksa kembali hasil `get-routes`. Jika ada route otomatis yang tidak dipakai, hapus hanya route yang salah pada API proyek Anda. Jalankan pengujian dengan data demo setelah otorisasi terpasang. Identitas AWS klien perlu memiliki `execute-api:Invoke` untuk route dan stage terkait. Gunakan izin yang disediakan kelas. Contoh kebijakan dengan scope terbatas ada di `infra/api-invoke-policy.json`.

5. Pada **Stages**, periksa stage `$default` dengan **Auto-deploy** atau deploy perubahan secara eksplisit jika tidak aktif. Salin **Invoke URL** dari stage. Jika memakai stage bernama seperti `dev`, sertakan `/dev` pada URL. Stage `$default` tidak ditulis sebagai segmen URL.

Ambil screenshot **Routes** dengan keempat route, target Lambda, dan otorisasi bila terlihat. Sertakan potongan output `get-routes` jika satu layar console belum memperlihatkan informasi tersebut.

Jika integrasi sudah terpasang tetapi API Gateway tidak diizinkan memanggil Lambda, periksa resource-based policy. Bila kelas mengizinkan pengaturan policy fungsi, contoh berikut memberi izin pada API proyek untuk path peminjaman pada stage yang dipilih. Isi `ACCOUNT_ID` dan `STAGE` dengan nilai aktual. Pertahankan petik tunggal pada `'$default'`.

```bash
export ACCOUNT_ID='ID_AKUN_LAB'
export STAGE='$default'
aws lambda add-permission --function-name lab-loan-api-track-c \
  --statement-id allow-track-c-http-api --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:${AWS_DEFAULT_REGION}:${ACCOUNT_ID}:${API_ID}/${STAGE}/*/peminjaman*"
```

Gunakan perintah itu hanya bila policy untuk API tersebut belum ada. Periksa kembali integrasi dan uji dengan data demo. Untuk kendala `execute-api:Invoke` pada identitas pemanggil, pakai identitas lab yang diizinkan atau ikuti metode pengujian yang ditetapkan dosen. Catat konfigurasi yang benar-benar dipakai pada bukti.


## 6. Uji HTTP dan ambil bukti DynamoDB

**Tujuan:** membuktikan bahwa request dari laptop melewati API Gateway, mencapai Lambda, lalu membaca atau menulis DynamoDB.

Jalankan dari root repository dengan Python 3.12. Pada Windows, gunakan `py -3.12` jika perintah `python3` tidak tersedia. Pasang `boto3` ke virtual environment. Contoh aktivasi di bawah untuk Linux atau macOS. Di Windows Git Bash gunakan `source .venv/Scripts/activate`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install 'boto3>=1.35,<2'
mkdir -p bukti
set -o pipefail

python scripts/uji_http.py \
  --url 'https://ID_API.execute-api.REGION.amazonaws.com' \
  --region "$AWS_DEFAULT_REGION" --simpan-bukti \
  2>&1 | tee bukti/uji-http-track-c.txt
```

Jika memakai stage bernama, salin URL lengkap yang memuat stage. Skrip memakai profil dari environment atau credential chain. Anda juga dapat memberikan `--profile learner-lab` secara eksplisit. Skrip menandatangani request melalui SigV4 untuk service `execute-api`.

| Skenario | Hasil yang diharapkan |
| --- | --- |
| Membuat transaksi dengan data valid | POST 201 dan status Aktif. |
| Menolak tenggat di masa lalu | POST 422. |
| Membuat pinjaman kedua untuk unit yang sama | POST 409. |
| Membaca dan memperbarui transaksi | GET 200 dan PATCH 200. |
| Mencatat pengembalian dan meminjam lagi | PATCH 200, kemudian POST 201 untuk kode unit yang sama. |
| Menghapus transaksi yang telah selesai | DELETE 204. |

Skrip mencetak satu `PINJAM#<uuid>` bila `--simpan-bukti` dipakai. Buka **DynamoDB → Explore items**, pilih tabel, lalu cari partition key tersebut. Ambil screenshot item yang menunjukkan kode dan status pengembalian melalui field `waktuKembali`. Cocokkan ID dengan output API agar penilai bisa menelusuri satu transaksi dari klien sampai database.

Untuk pengujian manual di Postman, pilih **AWS Signature** dan isi access key, secret key, session token, Region, serta service name `execute-api` dari sesi lab milik Anda. Gunakan data demo. Sebagai contoh, body PATCH untuk pengembalian adalah `{"kembalikan": true}`.

### Cara membaca error

- **HTTP 403 dari API Gateway.** Periksa role pemanggil, izin `execute-api:Invoke`, masa berlaku session token, Region untuk SigV4, dan Invoke URL. Cek apakah segmen stage sesuai.
- **HTTP 500 atau 502.** Periksa izin API Gateway untuk memanggil Lambda, handler, payload 2.0, environment variable tabel, dan CloudWatch Logs. Jalankan kembali test event Lambda untuk memeriksa jalur fungsi ke database.
- **HTTP 409 setelah dua POST dengan kode sama.** Jika transaksi sebelumnya masih terbuka, ini hasil yang diharapkan. Catat pengembalian dan ulangi POST untuk membuktikan unit tersedia lagi.
- **Izin IAM dibatasi.** Simpan pesan error yang diperlukan, lalu gunakan role atau konfigurasi yang diizinkan kelas. Hindari mengubah izin resource yang bukan milik proyek.

## 7. Opsional untuk demo logika pengingat

Buat fungsi Lambda terpisah `lab-loan-reminder-preview`, unggah ZIP yang sama, set `TABLE_NAME`, dan gunakan handler `reminder_preview.handler`. Fungsi hanya membutuhkan izin baca `dynamodb:Scan` pada tabel serta izin log. Jalankan test event `{}`. Output memperlihatkan `mode: "preview"` dan jumlah kandidat. Jika semua transaksi sudah dikembalikan, hasil nol sesuai aturan. Untuk melihat satu kandidat, buat satu transaksi demo aktif dengan tenggat dalam 24 jam, lalu uji fungsi sebelum mencatat pengembalian.

Preview memeriksa aturan pemilihan. Jadwal EventBridge dan pengiriman melalui Amazon SES adalah tahap lanjutan yang membutuhkan izin lab. SES sandbox membatasi pengiriman ke tujuan terverifikasi atau mailbox simulator dan tetap membutuhkan identitas pengirim terverifikasi. Catat bukti email hanya ketika email benar-benar dikirim.

## 8. Siapkan lampiran dan kumpulkan

Isi `Lampiran_Bukti_AWS_Track_C.docx` dengan hasil dari sesi Learner Lab sendiri.

| Isi lampiran | Yang ditunjukkan |
| --- | --- |
| GitHub | Tautan repository dan riwayat commit. |
| DynamoDB | Nama tabel, Region, partition key, dan item demo dengan ID yang cocok. |
| Lambda dan IAM | Nama fungsi, output Test 200, serta execution role atau izin yang dipakai. |
| API Gateway | Empat route, integrasi fungsi, dan stage. |
| Pengujian HTTP | Potongan output 201, 200, 409, dan 204. Simpan log lengkap bila diminta. |

Design brief dan diagram sudah tersedia dalam DOCX dua halaman. Jika mengumpulkan PDF, tambahkan isi lampiran setelah halaman kedua dan ekspor dari Word. Jika memilih ZIP, masukkan design brief dan bukti aktual, serta tautan repository yang dapat dibuka. Beri nama `536237_Yohanes_Anthony_Saputra_CC.pdf` atau `536237_Yohanes_Anthony_Saputra_CC.zip` sesuai format `NIU_NamaLengkap_CC`. Instruksi yang disertakan mencantumkan batas **26 November 2026 pukul 23.59 WIB**.

## Referensi teknis

- [Tutorial HTTP API CRUD AWS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-dynamo-db.html)
- [Otorisasi IAM untuk HTTP API](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-access-control-iam.html)
- [Izin untuk transaksi DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)
- [Penggunaan kredensial sementara](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_credentials_temp_use-resources.html)
- [Instalasi AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)
- [EventBridge Scheduler untuk Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-eventbridge-scheduler.html)
- [Ketentuan SES sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)
