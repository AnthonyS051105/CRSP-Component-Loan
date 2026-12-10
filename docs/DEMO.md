# Naskah demo video (target 4 sampai 5 menit)

Rekam layar dengan dua jendela: browser (website dan AWS Console, Region `us-east-1`) dan terminal. Siapkan sebelum merekam: `scripts/pulihkan_aws.sh` sudah selesai, langganan email SNS sudah dikonfirmasi, dan satu tab untuk tiap resource di bawah sudah terbuka.

| Waktu | Tampilan | Yang disampaikan |
| --- | --- | --- |
| 0:00 | Halaman README, diagram arsitektur | Masalah: mahasiswa DTETI perlu meminjam komponen dari Capstone sebelumnya. Solusi: website serverless Track C. Alur: Browser, Lambda Function URL, Lambda, DynamoDB, plus jalur pengingat EventBridge, Lambda, SNS. |
| 0:30 | Website di Function URL | Hero dan papan unit menampilkan ketersediaan langsung dari DynamoDB. Tidak ada data peminjam yang tampil tanpa login. |
| 0:50 | Ajukan sebagai mahasiswa | Pilih unit, isi form, kirim (Create). Tunjukkan ID pengajuan, lalu kirim ulang untuk memperlihatkan penolakan 409, dan buka halaman Status pengajuan (Read). |
| 1:30 | Panel pengurus | Masuk dengan kode akses, setujui pengajuan tadi sehingga peminjaman tercatat, ubah tenggat (Update), catat pengembalian, dan hapus transaksi selesai (Delete). Kembali ke katalog: unit tampil Dipinjam. |
| 2:00 | AWS Console, DynamoDB | Item `PINJAM#<uuid>` yang baru dibuat sama dengan yang tampil di website. Jelaskan partition key `pk` dan on-demand. |
| 2:30 | Terminal | Jalankan `python scripts/uji_ketahanan.py`. Tunjukkan data bertahan setelah restart Lambda, lalu layanan dimatikan (429) dan pulih (200) tanpa kehilangan data. |
| 3:30 | AWS Console, Lambda, IAM, CloudWatch | Dua fungsi, role `LabRole`, Function URL beserta resource policy, reserved concurrency 10. Log dan metrik Lambda dari pengujian tadi. |
| 4:00 | AWS Console, EventBridge dan SNS | Rule `crsp-reminder-track-c` memanggil Lambda pengingat, SNS mengirim satu ringkasan ke email pengurus. Tunjukkan metrik `TriggeredRules` dan `NumberOfMessagesPublished`, lalu email ringkasannya. |
| 4:30 | README, bagian layanan yang ditolak | Trade-off: API Gateway, EventBridge Scheduler, dan SES ditolak Learner Lab (`AccessDeniedException`), diganti Function URL, EventBridge rule, dan SNS. Konsekuensinya: tanpa stage dan authorizer bawaan, pengingat hanya ke pengurus. Rancangan ideal ada di `docs/Arsitektur_Ideal_Track_C.png`. |
| 5:00 | Terminal | `scripts/pulihkan_aws.sh bersihkan` menghapus resource berbayar. |

Menyiapkan email pengingat sebelum merekam (sekitar 6 menit):

1. Klik link **Confirm subscription** pada email dari AWS Notifications, lalu pastikan langganan di console SNS berstatus Confirmed.
2. Di panel pengurus, tab Catat langsung, catat peminjaman satu unit yang tersedia dengan tenggat besok (kurang dari 24 jam dari sekarang).
3. `aws events enable-rule --name crsp-reminder-track-c`, tunggu email masuk (paling lama 5 menit), lalu `aws events disable-rule --name crsp-reminder-track-c`.

Jangan tampilkan kode akses, kredensial AWS Details, atau email pribadi di layar. Sebelum merekam, pastikan jendela terminal tidak menampilkan isi `~/.config/crsp/`.
