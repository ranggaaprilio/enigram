# M1: chat yang terasa cepat dan bisa diperiksa

Bagian dari `improvement-plan.md`. Status: **disetujui owner 2026-12-26** (disusun 2026-12-23).
Aturan umum ada di `improve-0-baseline.md`. Prasyarat: M0 langkah 0.1 dan 0.2.

Tujuan: pengguna bisa menghentikan run dan bisa membuka kode di balik
setiap sitasi tanpa pindah halaman.

Definisi selesai milestone (angka target adalah usulan, ditetapkan setelah 1.1 memberi baseline):

- jawaban yang sedang ditulis bisa dihentikan;
- sitasi terbuka dalam satu klik;
- pada 11 pertanyaan `dev`: status abstain sama dengan baseline 0.2, dan semua sitasi valid
  menurut `enigram golden citations` (kumpulan sitasinya sendiri berubah antar run, lihat 0.2).

## Urutan

```
1.1 ─► 1.3 (Stop dan keepalive) ─► 1.8 ─► 1.9
Lepas: 1.6, 1.7   (setelah 1.3 merge)
```

Diubah 2026-12-26:

- **1.10, 1.2 dan 1.4 dihapus**, setelah gerbang 1.1 (lihat hasilnya di bawah).
- **1.5 dihapus.** Dengan `VERIFY_ANSWERS` mati (default) tidak ada yang bisa diparalelkan, dan
  guard hanya 0,36 detik.
- **1.6 dan 1.7 keluar dari jalur kritis.** Keduanya optimasi kecil tanpa angka; dulu ditaruh di
  depan 1.2 dan 1.3 hanya karena berbagi file.

Yang masih harus bergantian karena berbagi file:

- 1.3, 1.8 dan 1.9 sama-sama mengubah `api.ts`, `Chat.tsx` atau `components/Answer.tsx`.
- 1.7 mengubah `application/chat.py` seperti 1.1; 1.6 mengubah handler `chat_message` di
  `http_api.py` seperti 1.3. Karena itu keduanya dikerjakan setelah 1.3 merge.
- Dari M2: 2.1 dan 2.3 juga mengubah `Chat.tsx` dan `Answer.tsx`, dan 2.4 mengubah `App.tsx`
  seperti 1.9. Kerjakan bergantian dengan langkah web di sini, jangan bersamaan.

## 1.1 Waktu per tahap (P0, S)

- **Konteks.** `enigram_queries` hanya menyimpan `query_secs` total
  (`adapters/driven/postgres_jobs.py:38-51`). Rantainya: rewrite (`application/chat.py:469`),
  route (`application/routing.py:119`), loop (`application/agent_loop.py`), guard dan verifikasi
  (`application/code_agent.py:1021-1027`).
- **Yang perlu diketahui dulu.**
  - `query_secs` hanya mencakup loop (`code_agent.py:998` → `agent_loop.py:148`), bukan total.
    Rewrite, route, guard dan verifikasi ada di luarnya.
  - Agent Auto memakai route `agent` (`domain/chat.py:47-52`) dan tidak memanggil router.
  - `verify_answers` default-nya mati (`config.py:285`), jadi tahap verifikasi biasanya kosong.
  - Route dokumen punya guard dan verifikasinya sendiri di `application/querying.py`.
- **Tugas.** Tambah total wall-clock per pertanyaan dan waktu per tahap; tahap yang tidak
  jalan bernilai null. Di dalam loop, catat terpisah waktu giliran akhir (panggilan model
  terakhir, yang menghasilkan jawaban) dan jumlah giliran tool sebelum itu; gerbang di bawah
  membutuhkannya. Simpan di `result` (JSONB, tanpa migrasi), tampilkan di
  `apps/web/src/pages/Trace.tsx`. Ukur kedua route (agent dan dokumen).
- **Verifikasi.** Tes unit: jumlah tahap yang tidak null ≤ total wall-clock; tahap yang
  dilewati null, bukan 0; waktu giliran akhir ≤ waktu loop. Manual: satu pertanyaan di Trace
  menunjukkan rinciannya.
- **Selesai bila.** 11 pertanyaan `dev` punya rincian waktu, dicatat di PR.
- **Rollback.** Revert; field tambahan di JSONB diabaikan kode lama.

### Gerbang setelah 1.1

Streaming hanya memangkas waktu tunggu giliran akhir; waktu yang habis di giliran tool tidak
berubah. Dari rincian 11 pertanyaan `dev`:

- Kalau median giliran akhir di bawah 2 detik, atau di bawah seperempat total wall-clock:
  berhenti dan bahas dengan owner sebelum 1.10, 1.2 dan 1.3. Tuas yang lebih besar saat itu
  adalah jumlah giliran tool, bukan streaming. Stop dan keepalive tetap berguna, jadi 1.3 bisa
  dikecilkan menjadi dua hal itu saja.
- Kalau di atasnya: lanjut ke 1.10.

**Hasil 2026-12-26** (`7415905`, 11 pertanyaan `dev`, `VERIFY_ANSWERS=off`, cache kosong, 263
ribu token):

| | Median | Rentang |
|---|---|---|
| Total wall-clock (detik) | 7,1 | 4,3 - 30,6 |
| Loop (detik) | 6,7 | 4,3 - 30,1 |
| Giliran akhir (detik) | 1,1 | 0,8 - 1,4 |
| Bagian giliran akhir dari total | 16% | 4% - 26% |
| Giliran tool | 4 | 2 - 16 |
| Guard (detik) | 0,36 | 0,30 - 0,47; tidak jalan pada 2 jawaban abstain |

Kedua ambang tidak tercapai: giliran akhir di bawah 2 detik dan di bawah seperempat total. Yang
paling lambat adalah yang paling banyak giliran tool-nya (b47: 16 giliran, 30,6 detik). Ini
jalur `enigram-agent` tanpa riwayat chat; rewrite dan route dokumen belum diukur dengan
pertanyaan sungguhan. Gerbang M1 lolos: status abstain sama dengan baseline, sitasi valid 37/37.

**Keputusan owner 2026-12-26:** streaming teks tidak dibangun. 1.3 dikecilkan menjadi Stop dan
keepalive (backend dan web dalam satu PR, #124); 1.10, 1.2 dan 1.4 dihapus. Kontraknya cukup
ditulis di `docs/reference/http-api.md`.

## Pemeriksaan penutup (2026-12-26)

Dijalankan pada `00df6e9`, sesudah 1.3, 1.6, 1.7, 1.8 dan 1.9 merge: 11 pertanyaan `dev`,
`VERIFY_ANSWERS=off`, cache kosong, 278 ribu token.

- **Gerbang lolos:** status abstain sama dengan kedua run baseline, sitasi valid 22/22, p50 6,3
  detik (baseline 6,7 dan 5,3).
- **Perlu diingat:** b24 dan b63 menjawab tanpa sitasi sama sekali. b24 juga begitu di run 1.1,
  dan b63 baru kali ini. Prompt agent tidak berubah, jadi ini diduga variasi model; gerbangnya
  memang tidak menangkap sitasi yang hilang.
- Repo nestjs tidak bisa di-clone (lihat catatan di `improve-0-baseline.md`), termasuk saat
  pengukuran 1.1. Waktu di tabel itu berarti untuk agent tanpa pembacaan file.
- Karena itu `read_file` dan `grep`, yang berubah di #125, diperiksa dengan memutar ulang 293
  panggilan tool dari baseline umami di kode lama dan baru: keluarannya identik.

Kedua ambang itu usulan; owner menetapkannya setelah melihat angkanya. 1.8 tidak terpengaruh
gerbang ini.

## 1.3 Stop dan keepalive (P1, S)

- **Tugas.** Endpoint batal yang menghentikan run beserta panggilan modelnya dan menyimpan
  jawaban sebagai dihentikan; tombol Stop di composer; `: keepalive` tiap 15 detik.
- **Batas yang diketahui.** Giliran yang berjalan disimpan di memori proses, jadi Stop hanya
  bekerja kalau mengenai replika yang sama. Untuk banyak replika perlu sinyal lewat Postgres
  atau Redis, dan itu di luar langkah ini.
- **Selesai bila.** Setelah batal tidak ada panggilan LLM lagi dan token tercatat; `/query`
  (JSON) dan MCP tidak berubah perilakunya.

## 1.5 Guard dan verifikasi bersamaan (dihapus 2026-12-26)

Dulu P2a. Dihapus: dengan `VERIFY_ANSWERS` mati (default) tidak ada yang bisa diparalelkan, dan
guard hanya 0,36 detik (hasil 1.1).
Ditinjau lagi hanya kalau ada instalasi yang menyalakan `VERIFY_ANSWERS` dan 1.1 menunjukkan
verifikasinya lambat.

## 1.6 Repositori glossary di Workspace (P2b, S, lepas)

- **Kapan.** Setelah 1.3 merge (berbagi handler `chat_message`). Bukan prasyarat langkah lain.
- **Konteks.** `new_terms` dipanggil per request (`http_api.py:1427,1690`) dan menjalankan
  `ensure_schema` (`bootstrap.py:82`), yaitu DDL di tiap pesan chat. Berapa lama DDL itu belum
  diukur.
- **Tugas.** Simpan di `Workspace` seperti repositori lain.
- **Verifikasi.** Tes: `ensure_schema` dipanggil sekali untuk banyak request.

## 1.7 Sesi chat dimuat sekali jalan (P2c, S, lepas)

- **Kapan.** Setelah 1.3 merge (berbagi `application/chat.py` dengan 1.1). Bukan prasyarat
  langkah lain.
- **Konteks.** `application/chat.py:261-262` memanggil `get_query` per pesan, masing-masing
  membawa JSONB penuh.
- **Verifikasi.** Tes: membuka sesi 20 pesan menjalankan jumlah query yang tetap.

## 1.8 Sitasi yang bisa diklik (P3, M)

- **Bergantung pada.** 1.3 merge (berbagi `Chat.tsx` dan `api.ts`).
- **Konteks.** `components/Answer.tsx:133-139` merender sumber sebagai `<li>` biasa; kode di
  `pages/Code.tsx:867` tampil di `<pre>` polos.
- **Tugas.** `[n]` membuka panel samping berisi potongan kode di `file:line@sha`, dengan
  highlight dan tautan ke Knowledge. Calon sumber datanya: `GET /repos/{id}/symbols/{symbol_id}`
  (`http_api.py:1074`) kalau sitasi membawa id simbol, atau endpoint baru di atas
  `CodeAgentTools.source_text` (`code_agent.py:490`) yang dibatasi ke repo itu.
- **Verifikasi.** Tes komponen; smoke test 0.4 ditambah "klik `[1]` menampilkan baris yang benar".
- **Catatan.** Library highlight menambah ukuran bundle; muat secara lazy dan laporkan ukurannya.

## 1.9 Ketahanan web (P4, S)

- **Konteks.** `main.tsx` tanpa error boundary; 401 hanya ditangani di `/me` pertama
  (`App.tsx:123`); `App.tsx:21-33` mengimpor semua halaman secara statis (satu bundle 842 KB).
- **Tugas.** Error boundary; 401 di mana pun kembali ke sign-in; tombol Retry di `ErrorAlert`;
  `React.lazy` per halaman.
- **Verifikasi.** `npm test` untuk tiga kasus; ukuran chunk awal sebelum dan sesudah di PR.
- **Catatan.** Empat perubahan kecil dalam satu PR. Kalau review-nya terasa berat, pecah dua:
  penanganan error (boundary, 401, Retry) dan code splitting.
