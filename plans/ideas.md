# Ide fitur (belum direncanakan)

Dicatat 2026-12-03 dari diskusi dengan owner. Ini daftar ide, bukan rencana: belum ada desain dan
belum ada keputusan owner. Yang sudah dikerjakan hanya ide 1 (PR #102, terbuka 2026-12-04).

Diperiksa ke kode pada 2026-12-04 (`apps/api/src/enigram`). Hasilnya: semua ide bisa dikerjakan,
tapi urutannya berubah dan ide dinomori ulang. Yang belum diperiksa ada di bagian Catatan.

## Celah yang ingin ditutup

1. **Enigram pasif.** Ia hanya menjawab kalau ditanya. Graph, note dan konflik dokumen diam
   sampai seseorang membuka chat.
2. **Tidak ada dimensi waktu.** Sitasi dipaku ke commit, tapi yang bisa ditanya hanya satu
   commit, belum "apa yang berubah".
3. **Note bergantung pada orang yang rajin menulis.** Workspace baru tidak punya note, padahal
   note adalah pembeda utama Enigram.
4. **Lingkaran tidak tertutup.** Konflik dokumen vs kode terdeteksi dan note jadi basi, tapi
   perbaikannya tetap manual.

## Ide

Urutan di bawah adalah urutan pengerjaan yang disarankan.

### 1. Note sebagai pagar untuk coding agent

Satu tool MCP baru, misalnya `check_change`: agent mengirim diff dan menerima daftar note
manusia yang dilanggar. Contoh: note "diskon tidak boleh lebih dari 30%" menolak perubahan yang
menghapus pengecekannya.

- Sudah ada: `check_conflict` di `application/conflicts.py` (note vs body simbol dan callee
  langsungnya), `get_annotations`, decision layer.
- Belum ada: pemetaan diff ke simbol beserta body barunya. `check_conflict` sekarang membaca
  body dari graph yang tersimpan.
- Biaya: satu keputusan LLM per note di simbol yang berubah.
- Alasan didahulukan: tidak butuh integrasi baru, dan inti "simbol berubah, note mana yang
  terkena" dipakai lagi oleh Impact Brief.
- Status: dibangun di PR #102 (terbuka 2026-12-04), input unified diff, hanya note `verified`.
  Belum diuji dengan decider asli.

### 2. Impact Brief di setiap PR

Saat PR dibuka, Enigram mengomentari PR itu dengan:

- entry point dan flow yang terkena, ditelusuri dari simbol yang berubah ke pemanggilnya;
- note manusia yang akan jadi `needs_verification`, beserta isinya;
- bagian dokumen yang akan bertentangan setelah merge;
- skenario QA yang perlu diuji ulang.

Hasil pemeriksaan:

- Sudah ada: `symbol_changes` dan `affected_files` (`application/code_changes.py`), staleness
  note, deteksi konflik dokumen.
- Belum ada:
  - event PR. `application/webhooks.py` hanya punya `parse_push`;
  - client GitHub API. Token repo sekarang hanya dipakai untuk `git clone`;
  - token yang boleh menulis komentar PR;
  - staleness yang hanya melapor. `check_repo` berjalan setelah re-index dan langsung mengubah
    status note;
  - parse head PR tanpa menimpa index. `replace_repo` menghapus isi lama.
- Dipecah dua:
  - 2a, tanpa LLM: flow yang terkena dan note yang akan jadi `needs_verification`, dari
    perbandingan hash;
  - 2b, dengan LLM: konflik dokumen dan skenario QA.

### 3. Arkeolog: note dari riwayat PR

Agent membaca deskripsi PR, komentar review dan pesan commit lama, lalu mengusulkan note
"kenapa kode ini begini" ke Inbox dengan sitasi ke PR asalnya. Manusia tinggal setuju atau
tolak. Menjawab celah 3, dan membuat ide 1 dan 2 lebih bernilai.

- Sudah ada: `propose_annotation`, Inbox dengan status `proposed`.
- Belum ada: pembacaan PR dan review. Memakai client GitHub API dari ide 2.
- Versi awal bisa dari `git log` saja, tanpa API.
- Biaya: LLM per PR atau commit yang dibaca.

### 4. Dokumen yang memperbaiki diri

Dari konflik dokumen vs kode yang sudah terdeteksi, Enigram membuat PR perbaikan ke file
Markdown-nya dengan sitasi kode sebagai bukti. Dokumen PDF hanya bisa diberi usulan teks.

- Sudah ada: konflik tersimpan beserta alasannya.
- Belum ada: akses tulis ke isi repo, pembuatan branch dan PR. Client-nya dari ide 2.

### 5. Tanya sekali, terjawab selamanya

Kalau jawaban keluar `[unsupported]` atau `partly`, Enigram meneruskan pertanyaan itu ke orang
yang paling mungkin tahu (dari git blame dan penulis note di simbol terkait). Jawaban orang itu
langsung jadi note. Dashboard menampilkan peta area kode yang sering ditanya tapi belum punya
pengetahuan.

- Sudah ada: field `author` di note.
- Belum ada: notifikasi ke orang (email atau Slack), git blame.
- Di bawah ide 4 karena dua integrasinya sama sekali baru, sedangkan ide 4 hanya menambah akses
  tulis di atas client dari ide 2.

### 6. Mesin waktu: diff pengetahuan antar commit

"Apa yang berubah di flow checkout sejak rilis terakhir?" dijawab dengan membandingkan flow dua
SHA dalam bahasa bisnis. Hasil sampingannya adalah release notes untuk PM dengan sitasi di kedua
sisi.

- Sudah ada: `what_changed_since`, `commit_sha` per simbol.
- Belum ada: index dua commit sekaligus. Index menyimpan satu commit per repo dan ref.
- Jalan murah: ref adalah bagian dari kunci repo, jadi tag rilis bisa di-index sebagai ref
  terpisah lalu dibandingkan per hash simbol. Ringkasan flow untuk ref kedua tetap butuh LLM.

## Keputusan owner sebelum mulai

- Ide 2 dan 3: token repo perlu izin baca PR dan tulis komentar. Sekarang satu PAT per repo
  yang read-only.
- Ide 4: izin tulis ke isi repo.

## Catatan

Evaluasi penuh (item 14 di `plan.md`) tidak dikerjakan (keputusan owner 2026-12-03). Ide 1 dan 2
bergantung pada akurasi graph dan jawaban, yang karena itu tidak akan punya angka akhir.

Belum diperiksa:

- isi agent QA, jadi biaya bagian "skenario QA" di ide 2b belum diketahui;
- apakah jawaban `[unsupported]` dan `partly` sudah dicatat per pertanyaan. Di
  `application/dashboard.py` dan modul stats tidak ada; tempat lain belum dicari. Ini menentukan
  besar ide 5.
