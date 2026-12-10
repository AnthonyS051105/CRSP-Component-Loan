# Bukti pengujian

Pengujian deployment final dijalankan pada **10 Desember 2026** di AWS Academy Cloud Foundations Sandbox, Region `us-east-1`, terhadap Lambda Function URL yang aktif saat itu. Semua log mentah dan screenshot ada di folder [`bukti/`](bukti/). Log tidak memuat kode akses, kredensial AWS, atau nomor akun. Function URL di log tidak aktif lagi setelah resource dibersihkan.

| Berkas | Isi |
| --- | --- |
| [uji-http.log](bukti/uji-http.log) | 30 pemeriksaan HTTP CRUD dan alur pengajuan, `exit 0` |
| [uji-ketahanan.log](bukti/uji-ketahanan.log) | Persistence setelah restart Lambda dan failure/recovery, `exit 0` |
| [sumber-daya-aws.log](bukti/sumber-daya-aws.log) | Konfigurasi stack, tabel, kedua Lambda, Function URL, resource policy, rule, topic SNS, dan isi tabel |
| [pengingat-dan-monitoring.log](bukti/pengingat-dan-monitoring.log) | Uji EventBridge rule, log Lambda Pengingat, metrik Lambda, EventBridge, dan SNS |
| `bukti/web-*.png` | Screenshot website di desktop dan ponsel |

Perintah untuk mengulang:

~~~bash
scripts/pulihkan_aws.sh                      # deploy atau pulihkan, lalu uji HTTP otomatis
export WEB_ACCESS_TOKEN="$(cat ~/.config/crsp/web_access_token)"
URL="$(cat ~/.config/crsp/function_url)"
python scripts/uji_http.py --url "$URL" --region us-east-1 --kode CRSP-ESP32-01 --simpan-bukti 2>&1 | tee docs/bukti/uji-http.log
python scripts/uji_ketahanan.py --url "$URL" 2>&1 | tee docs/bukti/uji-ketahanan.log
~~~

## 1. Respons API

| Pemeriksaan | Harapan | Hasil |
| --- | --- | --- |
| `GET /katalog` tanpa kode akses | 200, daftar unit dan ketersediaan | 200, 6 unit |
| `GET /peminjaman`, `GET /pengajuan`, `POST /peminjaman` tanpa kode akses | 401 | 401 ketiganya |
| `POST /peminjaman` tenggat di masa lalu | 422 | 422 "Batas pengembalian harus berada di masa depan." |
| `POST /peminjaman` valid | 201, status `Aktif` | 201, `Aktif` |
| `POST /peminjaman` unit yang sedang dipinjam | 409 | 409 |
| `DELETE /peminjaman/{id}` sebelum dikembalikan | 409 | 409 "Catat pengembalian sebelum menghapus transaksi." |
| `GET /peminjaman?kodeKomponen=...` | 200, memuat transaksi baru | 200 |
| `PATCH /peminjaman/{id}` | 200, nama berubah | 200, "Peminjam Demo Revisi" |
| `PATCH /peminjaman/{id}` dengan `kembalikan` (diulang) | 200, status `Dikembalikan`, idempoten | 200 dua kali |
| `DELETE /peminjaman/{id}` | 204 | 204 |

Semua baris di atas ada di [uji-http.log](bukti/uji-http.log).

### Alur pengajuan mahasiswa

| Langkah | Harapan | Hasil dan bukti |
| --- | --- | --- |
| Form tidak valid (NIM salah) | 422 | 422, `uji-http.log` |
| Mahasiswa mengirim form Ajukan peminjaman | 201, layar sukses dengan ID pengajuan | 201; [web-02](bukti/web-02-form-pengajuan.png), [web-03](bukti/web-03-pengajuan-terkirim.png) |
| Pengajuan yang sama dikirim ulang | 409 "masih punya pengajuan yang menunggu" | 409, `uji-http.log` |
| Cek status dengan ID | Status Menunggu, tanpa NIM dan email | 200 tanpa `nim`/`emailPemohon`; [web-04](bukti/web-04-status-menunggu.png) |
| PATCH atau DELETE tanpa kode akses / saat menunggu | 401 dan 409 | 401 dan 409, `uji-http.log` |
| Pengurus menyetujui | Peminjaman tercatat, katalog menandai unit Dipinjam | 200 dengan `idPeminjaman`; katalog `tersedia: false`; [web-06](bukti/web-06-katalog-unit-dipinjam.png) |
| Mahasiswa lain mengajukan unit yang sedang dipinjam | 409 | 409 "Unit ini sedang dipinjam." |
| Status mahasiswa setelah disetujui | Aktif beserta tenggat pengembalian | [web-05](bukti/web-05-status-disetujui.png), [web-08 (ponsel)](bukti/web-08-hp-status.png) |
| Pengembalian dicatat | Status pengajuan mengikuti menjadi Dikembalikan | 200, `statusPeminjaman: Dikembalikan` |
| Hapus peminjaman dan pengajuan | 204, lalu 404 | 204, 204, 404 |

Screenshot tambahan: [katalog dan hero](bukti/web-01-katalog.png), [form di ponsel](bukti/web-07-hp-ajukan.png).

## 2. Data tersimpan di DynamoDB

`--simpan-bukti` menyisakan transaksi `PINJAM#71b1650a-ce49-47f9-aad0-2878d6104709` (CRSP-ESP32-01, Dikembalikan). Pengajuan dari website `AJUKAN#3f585590-50cd-4995-806b-068b6cf6c0a8` (CRSP-DHT22-01, Rina Prameswari) disetujui dan terhubung ke peminjaman aktif lewat `idPeminjaman`, dengan penanda `AKTIF#CRSP-DHT22-01`.

| Bukti | Berkas |
| --- | --- |
| Konfigurasi tabel (`pk` String, On-demand) dan isi tabel hasil scan konsisten | [sumber-daya-aws.log](bukti/sumber-daya-aws.log) |
| Item `PINJAM#`, `AKTIF#`, dan `AJUKAN#` di console DynamoDB (Explore items) | [seluruh item](bukti/aws-01b-dynamodb-item.png), [console](bukti/aws-01-dynamodb.png) |

## 3. Persistence setelah restart

`uji_ketahanan.py` membuat transaksi, memaksa Lambda memakai execution environment baru lewat perubahan environment variable, lalu membaca ulang transaksi yang sama.

Hasil (11:37:40 sampai 11:37:54 UTC): `LULUS: data tetap ada setelah Lambda restart.` Data berada di DynamoDB, bukan di memori Lambda. Bukti: [uji-ketahanan.log](bukti/uji-ketahanan.log).

## 4. Failure dan recovery

| Tahap | Harapan | Hasil |
| --- | --- | --- |
| Layanan sengaja dimatikan (reserved concurrency 0) | `GET /katalog` menghasilkan HTTP 429 | 429 pada 11:37:58 UTC |
| Deteksi | Metrik `Throttles` Lambda naik di CloudWatch | `Throttles = 1`, [pengingat-dan-monitoring.log](bukti/pengingat-dan-monitoring.log) |
| Pemulihan | Reserved concurrency kembali 10, `GET /katalog` kembali 200 | 200 pada 11:38:02 UTC, 4 detik setelah dipulihkan |
| Data utuh | Transaksi yang dibuat sebelum kegagalan masih terbaca | Terbaca, lalu dibersihkan |

Pemulihan lebih berat, yaitu seluruh resource hilang saat sesi Sandbox berakhir: jalankan `scripts/pulihkan_aws.sh simpan` sebelum sesi habis, lalu `scripts/pulihkan_aws.sh` pada sesi baru. Skrip membuat ulang resource, lalu mencoba memulihkan isi tabel dari cadangan bila tabel masih kosong. Pada sesi Sandbox 10 Desember 2026 pukul 21.30 WIB, penulisan langsung ke tabel ditolak, sehingga pemulihan dilewati.

## 5. Keamanan

| Kontrol | Penerapan | Bukti |
| --- | --- | --- |
| Tidak ada secret di Git | Kode akses dibuat otomatis dan disimpan di `~/.config/crsp/` (izin 600), diteruskan ke Lambda lewat environment variable. Kredensial Sandbox hanya di `~/.aws/credentials`. `.env*` dan `/bukti/` lokal masuk `.gitignore` | `git grep -n -i -E "ASIA[A-Z0-9]{16}\|AKIA[A-Z0-9]{16}\|aws_secret_access_key *=\|aws_session_token *="` kosong; `sumber-daya-aws.log` tidak mencetak environment variable |
| Autentikasi route transaksi | Route peminjaman dan pengelolaan pengajuan menolak request tanpa kode akses (401). Katalog dan status pengajuan publik tidak memuat NIM, email, atau data peminjam lain | 401 dan respons status tanpa NIM di `uji-http.log`; tes `test_student_submits_without_access_code_and_staff_approves` |
| Validasi input | Tenggat harus di masa depan dan berzona waktu, kode unit divalidasi terhadap katalog, NIM, email, dan lama pinjam 1 sampai 14 hari (422) | 422 di `uji-http.log` |
| Konsistensi data | Pinjaman ganda dan pengajuan ganda ditolak (409) lewat transaksi bersyarat DynamoDB, termasuk pada request bersamaan | 409 di `uji-http.log`; tes `test_parallel_create_allows_one_active_loan` |
| Header keamanan | Content-Security-Policy dengan hash SHA-256 untuk satu script dan satu style inline, tanpa sumber eksternal; font disematkan | tes `HalamanTest` |
| Pembatasan beban | Reserved concurrency 10 | `sumber-daya-aws.log`, uji 429 di bagian 4 |
| IAM | Sandbox hanya mengizinkan `LabRole`, yang dipakai kedua Lambda. Kebijakan hak akses minimum untuk akun biasa ada di folder `infra/` | kolom `Role` di `sumber-daya-aws.log`; `infra/lambda-*.json` |
| Resource policy Function URL | Dua statement publik, hanya `InvokeFunctionUrl` dan `InvokeFunction` via Function URL | `sumber-daya-aws.log` |

Batasan yang diakui: `LabRole` lebih luas dari yang dibutuhkan aplikasi, Function URL tidak punya WAF atau authorizer bawaan sehingga perlindungan bertumpu pada kode akses dan reserved concurrency, dan route publik pengajuan bisa diisi spam (dibatasi validasi, pencegahan duplikat, dan concurrency).

## 6. Monitoring dan jalur pengingat

Uji jalur pengingat: transaksi CRSP-UNO-01 dengan tenggat 20 jam ke depan dibuat, rule `crsp-reminder-track-c` diaktifkan pada 11:50:53 UTC, Lambda Pengingat terpanggil pada 11:51:17 UTC (durasi 444 ms, memori terpakai 90 MB), transaksi ditandai `pengingatTerkirimPada = 2026-12-10T11:51:18Z`, lalu rule dinonaktifkan lagi pada 11:51:30 UTC.

| Metrik (10 Desember 2026) | Nilai |
| --- | --- |
| Lambda API Invocations / Errors / Throttles | 94 / 0 / 1 |
| Lambda Pengingat Invocations / Errors | 1 / 0 |
| EventBridge TriggeredRules / Invocations / FailedInvocations | 1 / 1 / 0 |
| SNS NumberOfMessagesPublished / NotificationsFailed | 1 / 0 |

Sumber: [pengingat-dan-monitoring.log](bukti/pengingat-dan-monitoring.log). Setelah langganan email dikonfirmasi, uji diulang pada 12:07 UTC dengan transaksi CRSP-HCSR04-01 dan ringkasan diterbitkan ke langganan yang aktif. Tabel metrik di atas diambil sebelum uji ulang ini. Email ringkasan diterima di kotak masuk pengurus pukul 19.07 WIB ([screenshot](bukti/aws-07-email.png)).

### Screenshot AWS Console dan panel pengurus

Nomor akun, ARN, dan alamat email pribadi ditutupi.

| Bukti | Berkas |
| --- | --- |
| DynamoDB: item `PINJAM#`, `AKTIF#`, `AJUKAN#` | [aws-01](bukti/aws-01-dynamodb.png), [aws-01b](bukti/aws-01b-dynamodb-item.png) |
| Daftar Lambda: `lab-loan-api-track-c` dan `lab-loan-reminder-track-c` | [aws-02](bukti/aws-02-lambda-functions.png) |
| Lambda Function URL, auth type `NONE` | [aws-03](bukti/aws-03-function-url.png) |
| CloudWatch: Invocations, Errors, Throttles | [aws-04](bukti/aws-04-cloudwatch.png) |
| EventBridge rule: jadwal dan target | [aws-05a](bukti/aws-05a-eventbridge-jadwal.png), [aws-05b](bukti/aws-05b-eventbridge-target.png) |
| SNS topic dengan langganan Confirmed | [aws-06](bukti/aws-06-sns.png) |
| Email pengingat | [aws-07](bukti/aws-07-email.png) |
| Panel pengurus: pengajuan dan peminjaman | [web-09](bukti/web-09-panel-pengajuan.png), [web-10](bukti/web-10-panel-peminjaman.png) |

## 7. Tes otomatis lokal

~~~bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
~~~

Hasil terakhir: 30 tes dijalankan, semua lulus, 2 dilewati (tes DynamoDB Local butuh `DDB_ENDPOINT_URL`). Tes mencakup CRUD, alur pengajuan, persetujuan atomik, penolakan, unit yang sudah diambil pengajuan lain, request bersamaan, validasi, pengingat, dan halaman yang dilayani (font tertanam serta CSP).
