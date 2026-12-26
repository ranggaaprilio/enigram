# M2: pengguna baru dan lingkaran umpan balik

Bagian dari `improvement-plan.md`. Status: **daftar, belum dijadwalkan** (owner 2026-12-26:
hanya M0 dan M1 yang disetujui sekarang; milestone ini bukan komitmen).
Aturan umum ada di `improve-0-baseline.md`. Prasyarat: M0 langkah 0.1.

Tujuan: Enigram tahu jawaban mana yang gagal, dan pengguna baru sampai ke pertanyaan pertama
tanpa membaca dokumentasi.

## Urutan

```
2.1 ─► 2.2
2.3, 2.4, 2.5   (lepas)
```

Tidak ada langkah di sini yang isinya bergantung pada M1, tetapi beberapa berbagi file dengan
langkah web M1, jadi jangan dikerjakan pada waktu yang sama:

- 2.1 dan 2.3 mengubah `Chat.tsx` dan `components/Answer.tsx`, seperti 1.3 dan 1.8.
- 2.4 mengubah `App.tsx`, seperti 1.9.

2.1 paling baik dikerjakan segera setelah 1.8 merge: PM di sesi dev-team memintanya lebih awal
karena ini satu-satunya sumber sinyal dari pengguna. 2.5 hanya menyentuh backend dan bebas.

Tes PG di milestone ini butuh `ENIGRAM_TEST_PG_DSN` (lihat aturan di `improve-0-baseline.md`).

## 2.1 Umpan balik per jawaban (P8a, S)

- **Konteks.** Tidak ada jempol atau rating di UI maupun DB (grep kosong). Tiap jawaban sudah
  punya baris di `enigram_queries` (`adapters/driven/postgres_jobs.py:38-51`).
- **Tugas.** Tabel umpan balik (id query, principal, nilai naik/turun, komentar opsional,
  waktu); endpoint tulis; dua tombol di tiap jawaban chat.
- **Verifikasi.** Tes PG untuk tulis dan ganti nilai; tes komponen untuk tombol.
- **Rollback.** Revert; tabel baru boleh tertinggal kosong.

## 2.2 Halaman pertanyaan tak terjawab (P8b, M)

- **Bergantung pada.** 2.1.
- **Konteks.** Dashboard hanya menghitung per hari (`postgres_stats.py:38-61`). Empat sinyalnya
  ada di tempat berbeda:
  - `found=false`: diset saat penanda abstain ada (`agent_loop.py:117`) dan juga oleh guard
    (`application/abstain.py:60`).
  - `[unsupported]`: hitungan per asal di `result->'extra'->'origins'`
    (`postgres_stats.py:77-90`).
  - `partly`: jawaban `sentence_relation` (`application/decisions.yaml:17-23`) yang disimpan di
    `extra["verification"]` oleh `application/verification.py`, **hanya kalau `VERIFY_ANSWERS`
    menyala**. Di instalasi default sinyal ini tidak ada.
  - jempol turun: dari 2.1.
- **Tugas.** Daftar yang menggabungkan keempatnya, dikelompokkan per repo, bisa dibuka dari
  Dashboard. Dari satu baris: buka Trace, atau tulis note.
- **Keputusan owner (2026-12-26).** Maintainer ke atas.
- **Batas.** `[unsupported]` dan `partly` baru masuk daftar kalau bersama-sama minimal setengah
  kalimat jawaban: satu kalimat saja ada di sekitar 60% jawaban umami.
- **Verifikasi.** Tes PG: lima baris contoh (satu per sinyal, satu jawaban baik) menghasilkan
  tepat empat baris di daftar; tes halaman.
- **Catatan.** Ini fondasi ide 5 di `ideas.md`, tanpa Slack atau email.

## 2.3 First-run (P5, M)

- **Konteks.** Contoh pertanyaan di chat hardcoded (`pages/Chat.tsx:75-80`) dan chat tidak
  memeriksa apakah ada yang ter-index. Empty state Glossary menyuruh menjalankan perintah CLI
  (`pages/Glossary.tsx:133`). `check_readiness` sudah ada sebagai tool MCP.
- **Tugas.** Checklist di Dashboard (tambah sumber → tunggu → tanya); chat menampilkan keadaan
  "belum ada yang ter-index" dengan tautan ke Pipeline; contoh pertanyaan dibuat dari entry
  point repo itu (templat tetap, tanpa LLM).
- **Verifikasi.** Tes halaman untuk tiga keadaan: workspace kosong (checklist tampil, chat
  menautkan ke Pipeline), sedang di-index (chat menyebutnya), dan siap (contoh pertanyaan
  menyebut path route yang ada di data uji).
- **Catatan.** Tiga perubahan dalam satu PR. Kalau terasa berat, pecah: checklist Dashboard,
  lalu keadaan chat dan contoh pertanyaan.

## 2.4 Status index di seluruh aplikasi (P6, S)

- **Konteks.** Polling 3 detik hanya saat Pipeline terbuka (`pages/Pipeline.tsx:37,123-131`);
  toast hanya untuk antre dan hapus (`Pipeline.tsx:189,213`); error tampil mentah
  (`components/pipeline/SourceRow.tsx:123`).
- **Tugas.** Polling di tingkat aplikasi hanya selama ada job aktif; toast saat selesai atau
  gagal; pesan error dengan saran untuk kegagalan yang dikenal (kunci salah, repo tidak
  terjangkau, batas token); tombol sync ulang di samping error. Kalau 3.8 (kode error tetap)
  sudah merge, saran dipilih dari `code`, bukan dari mencocokkan teks pesan.
- **Verifikasi.** Tes: toast muncul di halaman selain Pipeline; tidak ada polling saat tidak ada job.

## 2.5 Job yang gagal diulang (P7, M)

- **Konteks.** Semua jalur gagal berakhir di `store.finish(job.id, "failed", ...)`, di tujuh
  tempat di `adapters/driving/worker.py` (yang pertama di `:113`). Job `running` diantre ulang
  saat worker mulai lewat `requeue_running_any` (`postgres_jobs.py:197`, dipanggil di
  `worker.py:357`), dan `enigram_jobs` tidak punya kolom percobaan
  (`postgres_jobs.py:23-33`), jadi job yang mematikan worker berputar selamanya.
- **Tugas.** Kolom `attempts`; ulang otomatis untuk error sementara (timeout, 429, 5xx, git)
  dengan jeda; batas 3; job yang ditemukan `running` saat start dihitung sebagai satu percobaan.
- **Ukuran.** M, bukan S: ini mengubah semantik antrean dan butuh migrasi (koreksi dari
  Developer di sesi dev-team).
- **Verifikasi.** Tes PG: gagal dua kali lalu sukses; percobaan keempat ditandai gagal
  permanen; job yang "mematikan worker" tiga kali berhenti diantre.
- **Rollback.** Kolom baru punya default 0; kode lama mengabaikannya.
