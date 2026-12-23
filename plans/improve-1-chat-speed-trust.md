# M1: chat yang terasa cepat dan bisa diperiksa

Bagian dari `improvement-plan.md`. Status: **draf, belum disetujui owner** (2026-12-23).
Aturan umum ada di `improve-0-baseline.md`. Prasyarat: M0 langkah 0.1 dan 0.2.

Tujuan: pengguna melihat teks lebih awal, bisa menghentikan run, dan bisa membuka kode di balik
setiap sitasi tanpa pindah halaman.

Definisi selesai milestone (angka target adalah usulan, ditetapkan setelah 1.1 memberi baseline):

- teks pertama tampil di bawah 2 detik setelah langkah tool terakhir;
- sitasi terbuka dalam satu klik;
- sitasi dan status abstain pada 11 pertanyaan `dev` sama dengan baseline 0.2.

## Urutan

```
1.1 ─► 1.7 ─► 1.2 ─► 1.6 ─► 1.3 ─► 1.5
                             └───► 1.4 ─► 1.9 ─► 1.8
```

Tidak ada langkah yang ketergantungan isinya memaksa urutan sepanjang ini; urutannya serial
karena berbagi file, supaya tidak ada konflik merge:

- 1.1 dan 1.7 sama-sama mengubah `application/chat.py`.
- 1.6 dan 1.3 sama-sama mengubah handler `chat_message` di `http_api.py`.
- 1.3 dan 1.5 sama-sama mengubah `code_agent.py:1019-1027`.
- 1.4, 1.9 dan 1.8 sama-sama mengubah `api.ts`, `Chat.tsx` atau `components/Answer.tsx`.
- Dari M2: 2.1 dan 2.3 juga mengubah `Chat.tsx` dan `Answer.tsx`, dan 2.4 mengubah `App.tsx`
  seperti 1.9. Kerjakan bergantian dengan langkah web di sini, jangan bersamaan.

Backend (1.3, 1.5) dan web (1.4 dst.) boleh berjalan bersamaan setelah 1.3 merge.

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
  jalan bernilai null. Simpan di `result` (JSONB, tanpa migrasi), tampilkan di
  `apps/web/src/pages/Trace.tsx`. Ukur kedua route (agent dan dokumen).
- **Verifikasi.** Tes unit: jumlah tahap yang tidak null ≤ total wall-clock; tahap yang
  dilewati null, bukan 0. Manual: satu pertanyaan di Trace menunjukkan rinciannya.
- **Selesai bila.** 11 pertanyaan `dev` punya rincian waktu, dicatat di PR.
- **Rollback.** Revert; field tambahan di JSONB diabaikan kode lama.

## 1.2 Kontrak event SSE dan keputusan guard (S, dokumen)

- **Bergantung pada.** 1.1 (butuh angka: berapa lama guard, seberapa sering ia menolak).
- **Konteks.** Event sekarang: `question`, `step`, `answer`, `error` (`apps/web/src/api.ts:961-966`,
  `adapters/driving/http_api.py:1662`). Empat peran di sesi dev-team khawatir teks yang
  di-stream bisa ditarik guard sesudahnya. Peninjauan kode menunjukkan dua hal yang berbeda:
  - **Guard tidak butuh teks jawaban.** `guard_abstain` hanya mengirim pertanyaan dan bukti
    (`application/abstain.py:47`). Ia bisa jalan saat giliran akhir sedang di-stream.
  - **Verifikasi butuh teksnya** (`verify_answer`), jadi tanda per kalimat memang menyusul.
- **Yang harus diatur kontraknya.**
  - Panel menjalankan sampai tiga agent sekaligus, jadi `delta` butuh field `agent`
    (`api.ts:962-964`).
  - Teks mentah bisa memuat `NO_ANSWER_MARKER`, dan tag asal per kalimat baru ditambahkan
    setelah loop (`agent_loop.py:117-118`, `application/annotations.py:548`). `delta` harus
    disaring, dan `answer` di akhir tetap jadi sumber kebenaran yang menggantikan teks stream.
- **Tugas.** Tulis `docs/reference/chat-events.md`: event `delta`, `guard`, `verification`,
  `keepalive`, `cancelled`, urutannya, dan apa yang ditampilkan UI di tiap keadaan. Hitung dari
  `enigram_queries` berapa persen jawaban yang ditolak guard.
- **Keputusan owner (menahan 1.3).**
  - A. Stream langsung, dengan label "sedang diperiksa"; kalau guard menolak, teks diganti.
  - B. Tahan teks sampai guard lolos, lalu tampilkan. Tidak ada jawaban yang ditarik.
  - C. Guard dijalankan pada bukti bersamaan dengan giliran akhir; teks di-stream begitu guard
    lolos. Kalau guard lebih cepat dari giliran akhir, tidak ada yang ditahan dan tidak ada
    yang ditarik.
  - Saran: C. Ia menghapus sebagian besar pertentangan A lawan B, dengan syarat 1.1
    menunjukkan guard memang lebih cepat daripada giliran akhir.
- **Selesai bila.** Dokumen disetujui owner dan pilihan A atau B tercatat di dalamnya.

## 1.3 Streaming di backend (P1, M)

- **Bergantung pada.** 1.2.
- **Konteks.** `adapters/driven/openai_llm.py:145` memanggil `chat.completions.create` tanpa
  `stream=True`. Tetapi loop agent memanggil model lewat `ChatModelAdapter.request`
  (`application/pydantic_loop.py:143-154`), yang tidak punya jalur streaming. Perubahannya
  mencakup port `ChatModel`, `pydantic_loop.py` dan `openai_llm.py`, bukan satu baris.
  Generator SSE di `http_api.py:1718-1721` hanya mengirim saat ada event. Satu giliran chat
  sengaja tetap jalan saat klien putus (`http_api.py:1713-1716`), jadi Stop butuh pembatalan
  eksplisit. `chat.py:404-408` sudah menangani `CancelledError`.
- **Batas yang diketahui.** Giliran yang berjalan disimpan di memori proses
  (`app.state.chat_turns`, `http_api.py:1714-1716`). Endpoint batal hanya bekerja kalau
  mengenai replika yang sama. Cukup untuk satu replika; untuk banyak replika perlu sinyal
  lewat Postgres atau Redis, dan itu di luar langkah ini.
- **Tugas.** Stream giliran jawaban akhir sebagai event `delta` yang sudah disaring sesuai
  kontrak 1.2; kirim `keepalive` tiap 15 detik; tambah endpoint batal yang menghentikan run dan
  menyimpan status `cancelled`.
- **Belum diperiksa.** API streaming Pydantic AI; pakai Context7 sebelum menulis kodenya.
- **Verifikasi.** Tes: `delta` tiba sebelum `answer`; stream tanpa event selama 60 detik tetap
  terbuka; setelah batal tidak ada panggilan LLM lagi dan token tercatat.
- **Selesai bila.** `/query` (JSON) dan MCP tidak berubah perilakunya.
- **Risiko.** Provider OpenAI-compatible tertentu mungkin tidak mendukung streaming bersama
  tool call. Perlu jalur mundur ke non-stream; belum diperiksa per provider.
- **Rollback.** Flag env untuk mematikan streaming.

## 1.4 Streaming dan Stop di web (P1, M)

- **Bergantung pada.** 1.3.
- **Konteks.** `sendChatMessage` (`api.ts:1006-1036`) tanpa `AbortController`; composer hanya
  menonaktifkan Send (`pages/Chat.tsx:987-994`).
- **Tugas.** Tampilkan `delta` bertahap; tombol Stop; keadaan "sedang diperiksa" dan "ditarik"
  sesuai kontrak 1.2; `JSON.parse` event yang rusak tidak menjatuhkan halaman.
- **Verifikasi.** `npm test` di `apps/web` untuk tiga keadaan; smoke test 0.4 ditambah langkah
  "teks muncul bertahap".
- **Rollback.** Revert; backend tetap mengirim `answer` utuh di akhir.

## 1.5 Guard dan verifikasi bersamaan (P2a, S)

- **Bergantung pada.** 1.2 dan 1.3. Hanya dikerjakan kalau 1.1 menunjukkan keduanya memakan
  waktu berarti.
- **Konteks.** Keduanya pemanggilan decider yang saling lepas, berurutan di
  `code_agent.py:1021-1027`. Dengan `VERIFY_ANSWERS` mati (default) tidak ada yang bisa
  diparalelkan; langkah ini hanya berarti untuk instalasi yang menyalakannya. Kalau owner
  memilih opsi C di 1.2, bagian guard sudah dikerjakan di 1.3 dan langkah ini mungkin gugur.
- **Verifikasi.** 11 pertanyaan `dev` dengan `VERIFY_ANSWERS` menyala, `AGENT_VERSION`
  dinaikkan supaya cache evaluasi tidak mengembalikan hasil lama: kumpulan sitasi dan status
  abstain sama dengan baseline 0.2 (bukan "jawaban identik": teks LLM berubah antar run);
  waktu tahap turun.
- **Biaya.** 11 pertanyaan LLM. Minta izin owner.

## 1.6 Repositori glossary di Workspace (P2b, S)

- **Konteks.** `new_terms` dipanggil per request (`http_api.py:1427,1690`) dan menjalankan
  `ensure_schema` (`bootstrap.py:82`), yaitu DDL di tiap pesan chat.
- **Tugas.** Simpan di `Workspace` seperti repositori lain.
- **Verifikasi.** Tes: `ensure_schema` dipanggil sekali untuk banyak request.

## 1.7 Sesi chat dimuat sekali jalan (P2c, S)

- **Konteks.** `application/chat.py:261-262` memanggil `get_query` per pesan, masing-masing
  membawa JSONB penuh.
- **Verifikasi.** Tes: membuka sesi 20 pesan menjalankan jumlah query yang tetap.

## 1.8 Sitasi yang bisa diklik (P3, M)

- **Bergantung pada.** 1.4.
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
