# Rencana peningkatan: fitur, performa, UX

Disusun 2026-12-23. Status (owner 2026-12-26): **M0 dan M1 disetujui**, ditambah 3.9 dan 3.10
dari M3 beserta langkah yang mereka butuhkan (3.8, 3.1, 3.11). Sisanya daftar, bukan komitmen.
Belum ada kode yang diubah.

Sumbernya dua: pemindaian kode pada `feat/glossary-search-terms` @ 1a3c9a8, dan riset produk
serupa. Aplikasi tidak dijalankan dan tidak ada yang diukur, jadi semua angka latensi di bawah
masih harus diukur dulu (langkah P0).

Yang sengaja tidak diusulkan lagi karena owner sudah memutuskan: evaluasi penuh (item 14),
R2-R7 di `retrieval-accuracy.md`, answerability (fitur 1 ontology), adapter BullMQ/Convex/Pages
Router. Ide 1-6 di `ideas.md` tetap berlaku; rencana ini merujuknya, tidak menggantinya.

## Rencana per milestone

Sejak 2026-12-23 langkah kerjanya dipecah ke enam file, satu per milestone. File ini tetap
memuat riset, temuan dan daftar keputusan; **kalau isinya berbeda dengan file milestone, file
milestone yang berlaku** (ukuran dan urutan di sana sudah dikoreksi setelah sesi dev-team).

| Milestone | File | Isi | Langkah asal | Status |
|---|---|---|---|---|
| M0 | `improve-0-baseline.md` | Tes flaky, baseline dua run, smoke test | baru | **Disetujui**, dikerjakan pertama |
| M1 | `improve-1-chat-speed-trust.md` | Waktu per tahap, spike dan streaming, sitasi yang bisa diklik | P0-P4 | **Disetujui**, setelah M0 |
| M2 | `improve-2-onboarding-feedback.md` | Umpan balik, first-run, status index, job diulang | P5-P8 | Daftar, belum dijadwalkan |
| M3 | `improve-3-agent-surfaces.md` | Kode error, tool MCP, query graph, index commit lama, sidik jari graph, ekspor, audit, wiki, PR | P9-P12 | **3.8, 3.1, 3.11, 3.9, 3.10 dikerjakan**; sisanya daftar |
| M4 | `improve-4-experiments.md` | Jalur cepat, cache, konkurensi index | P13-P15 | Daftar; hanya kalau angka mendukung |
| M5 | `improve-5-recipes-php.md` | Angka sidecar, prototipe PHP, PHP penuh, mesin resep | P16-P20 | Daftar; PHP dan resep tidak lagi saling menunggu |

Yang dikerjakan (keputusan owner 2026-12-26): seluruh M0, lalu M1, dan sejajar dengan itu
3.8 → 3.1 → 3.9 → 3.10 dengan 3.11 sebelum 3.10. M2, M4, M5 dan sisa M3 tetap daftar, bukan
komitmen; tiap langkahnya dijadwalkan sendiri kalau owner memintanya.

Yang berubah 2026-12-26, setelah peninjauan rencana (disetujui owner kecuali satu butir):

- **Baseline 0.2 dijalankan dua kali** (sekitar 2,6 juta token). Selisih kedua run menjadi
  toleransi gerbang "sama dengan baseline" di M1 dan M4; tanpa itu gerbangnya bisa gagal tanpa
  ada perubahan kode.
- **M0 dikecilkan** jadi 0.1, 0.2 dan 0.4. Angka sidecar (dulu 0.3) pindah ke 5.0, dan sidik
  jari graph (dulu 0.5) pindah ke 3.11, masing-masing di samping pemakainya.
- **M1 diurutkan ulang**: 1.1 → gerbang → 1.10 (spike streaming) → 1.2 → 1.3 → 1.4. Gerbang
  setelah 1.1 memeriksa apakah giliran akhir cukup lama untuk membuat streaming sepadan. 1.8
  (sitasi yang bisa diklik) naik ke depan di sisi web. 1.5 dihapus; 1.6 dan 1.7 keluar dari
  jalur kritis.
- **5.5 dilepas dari 5.2**: PHP penuh memakai adapter entry point tulisan tangan dan tidak
  menunggu mesin resep.
- **Koreksi kecil**: 1.2 menyebut tiga pilihan (A, B, C), bukan dua; gerbang sidik jari di 4.3
  dicabut karena konkurensi tidak mengubah graph.
- **Tidak diambil**: usulan menahan 3.9 dan 3.10 sampai ada bukti kebutuhan. Owner memutuskan
  keduanya tetap dikerjakan.

Yang berubah 2026-12-26, setelah membandingkan dengan Omnigraph (rinciannya di bagian "Masukan
dari Omnigraph" di bawah):

- M0 mendapat 0.5 (sidik jari graph, sekarang 3.11) dan satu aturan umum: perbaikan bug membawa tes yang
  pernah terlihat gagal.
- M3 mendapat tiga aturan permukaan agent dan 3.8 (kode error tetap). 3.8 naik ke depan 3.1,
  supaya tool baru lahir dengan kode error.
- 3.6 mendapat tiga pilihan rancangan dan memakai sidik jari itu untuk verifikasinya.
- M3 mendapat 3.9 (query graph terstruktur untuk agent) dan 3.10 (index pada commit lama),
  disetujui owner 2026-12-26 untuk masuk daftar. Urutannya 3.1 → 3.9 → 3.10.

Yang berubah dari daftar P0-P20 di bawah, hasil sesi dev-team:

- M0 ditambahkan: empat peran menilai tidak ada langkah yang bisa diperiksa tanpa baseline.
- P1 mendapat langkah pendahulu (kontrak event SSE) dan satu keputusan owner baru: teks di-stream
  sebelum atau sesudah guard lolos. Peninjauan kode menambah opsi ketiga: guard tidak butuh
  teks jawaban, jadi bisa jalan bersamaan dengan giliran akhir.
- P2 dipecah tiga; P8, P11 dan P12 masing-masing dipecah; P7 dan P19 naik dari S ke M.
- "Jawaban identik" diganti "sitasi dan status abstain sama"; kunci cache P14 dilengkapi.
- P17-P20 ditahan sampai gerbang P16 lolos.

Koreksi dari peninjauan terhadap kode (2026-12-23), yang membuat beberapa baris di bawah keliru:

- Set golden yang boleh dipakai adalah 11 pertanyaan `dev`, bukan 10.
- `query_secs` hanya mencakup loop, bukan total; route default tidak memanggil router; dan
  verifikasi default-nya mati. "Rantai serial lima tahap" di temuan B-b hanya berlaku untuk
  sebagian konfigurasi.
- P13 mengandaikan router menilai pertanyaan "sederhana"; penilai itu tidak ada.
- P14 lebih besar dari perkiraan: cache dilewati di route default, berupa file di disk, dan
  revisi glossary belum ada.
- Action `check_change` (bagian P11) butuh route REST baru, dan tidak butuh client GitHub.

## Ringkasan

Tiga hal yang paling terasa bagi pengguna, urut dari yang paling murah:

1. **Jawaban terasa lambat karena tidak di-stream.** Pengguna melihat spinner sampai seluruh
   rantai selesai (p50 8,9 detik di umami, `retrieval-accuracy.md:309-321`).
2. **Sitasi, pembeda utama Enigram, tidak bisa diklik di chat.** Untuk melihat kodenya pengguna
   harus membuka Trace.
3. **Tidak ada wiki yang bisa dibaca tanpa bertanya.** DeepWiki, Google Code Wiki dan Factory
   AutoWiki semuanya memulai dari wiki; Enigram sudah punya ringkasan dan flow per entry point
   tapi hanya menampilkannya lewat jawaban.

## Hasil riset produk serupa

| Produk | Yang mereka punya | Enigram sekarang |
|---|---|---|
| DeepWiki (Devin), Google Code Wiki, Factory AutoWiki | Wiki per repo dengan diagram arsitektur, dibuat ulang saat kode berubah (AutoWiki: hanya halaman yang terkena) | Ringkasan dan flow ada di DB, tidak ada halaman wiki |
| Greptile, CodeRabbit | Review PR dengan konteks seluruh repo, aturan tim | `check_change` (MCP) saja; tidak ada event PR |
| Swimm, Mintlify Autopilot | Komentar PR saat dokumen basi; PR perbaikan dokumen otomatis | Konflik dokumen terdeteksi, perbaikan manual (ide 4) |
| Unblocked | Jawaban "kenapa" dari PR, Jira, Confluence, Slack; satu tool MCP | Note dari `git log` saja (`git_notes.py`) |
| Augment Context Engine, codebase-memory-mcp | Tool MCP yang mengembalikan konteks mentah (simbol, pemanggil, dampak), bukan jawaban jadi; 66 bahasa lewat tree-sitter | Agent hanya bisa lewat `query_knowledge_base` (rata-rata 24 ribu token per pertanyaan); TypeScript saja |

Dua catatan dari riset:

- Yang tetap unik di Enigram: note manusia yang menang di jawaban, note yang basi sendiri, dan
  asal per kalimat. Tidak ada produk di atas yang menggabungkan ketiganya. Rencana ini
  memperkuat itu, bukan mengejar semua fitur pesaing.
- Satu studi (arXiv 2608.01507, SWE-QA) melaporkan pencarian semantik sekali jalan 65,2% benar,
  agentic search 46,2%, dengan biaya kurang dari separuh. Ini satu studi di repo Python, belum
  direplikasi. Cukup untuk mencoba jalur cepat (P13), tidak cukup untuk mengganti agent loop.

Klaim pesaing di atas kebanyakan dari halaman vendor sendiri. Sumber ada di akhir dokumen.

## Temuan dari kode

### UX (apps/web)

| # | Temuan | Bukti |
|---|---|---|
| U-a | Jawaban muncul sekaligus; tidak bisa dihentikan, diulang atau diedit | `api.ts:961-966`, `Chat.tsx:987-994`, tidak ada `AbortController` |
| U-b | Sitasi di chat teks mati; kode tanpa syntax highlight | `components/Answer.tsx:133-139`, `Code.tsx:867` |
| U-c | Tidak ada alur first-run; contoh pertanyaan di chat hardcoded dan tidak cocok dengan repo pengguna | `Chat.tsx:75-80` |
| U-d | Index selesai tanpa pemberitahuan; polling hanya saat halaman Pipeline terbuka; error mentah | `Pipeline.tsx:37,123-131`, `SourceRow.tsx:123` |
| U-e | Tidak ada umpan balik jawaban (jempol) di UI maupun DB | grep kosong di `apps/web/src` dan `apps/api/src` |
| U-f | Tidak ada error boundary; 401 hanya ditangani di panggilan `/me` pertama; tidak ada tombol Retry | `main.tsx`, `App.tsx:123`, `api.ts:399-404` |
| U-g | Satu bundle 842 KB (belum di-gzip), tanpa `React.lazy` | `App.tsx:21-33` |
| U-h | Tidak ada cache data; tiap navigasi fetch ulang dan skeleton lagi | 46 `useEffect`, tanpa TanStack Query/SWR |

Sudah baik, tidak diusulkan: ⌘K, deep link simbol/note, salin dan bagikan jawaban, layout ponsel
chat, aria-label, tema, skeleton dan empty state yang seragam.

### Performa dan keandalan (apps/api)

| # | Temuan | Bukti |
|---|---|---|
| B-a | LLM dipanggil tanpa `stream=True`; SSE hanya `step` lalu `answer` utuh | `openai_llm.py:145`, `http_api.py:1662` |
| B-b | Rantai serial: rewrite → route → loop (maks 30 tool call) → guard → verifikasi. Guard dan verifikasi saling lepas tapi berurutan | `chat.py:469`, `code_agent.py:1021-1027` |
| B-c | Tidak ada waktu per tahap, jadi tidak tahu tahap mana yang lambat | hanya `query_secs` total di `enigram_queries` |
| B-d | `ensure_schema` (DDL) jalan di tiap pesan chat dan tiap request glossary | `http_api.py:1690,1427`, `bootstrap.py:82` |
| B-e | Membuka sesi chat: satu `get_query` berisi JSONB penuh per pesan | `chat.py:261-262` |
| B-f | Job gagal tidak pernah diulang; job yang mematikan worker diantre ulang selamanya (tidak ada kolom attempts) | `worker.py:113`, `postgres_jobs.py:172-176` |
| B-g | Tidak ada keepalive SSE; diam selama guard dan verifikasi, padahal idle ALB default 60 detik | `http_api.py:1718-1721` |
| B-h | Ringkasan pada konkurensi 2; batch embedding satu per satu | `config.py:422`, `code_embeddings.py:145-149` |
| B-i | Cache jawaban hanya aktif di evaluasi, tidak di `/query`, chat, MCP | `code_agent.py:918` |
| B-j | Satu worker FIFO untuk semua workspace; parse dan tulis graph selalu penuh | `postgres_jobs.py:367`, `postgres_code_graph.py:279-280` |
| B-k | `/health` statis; log teks polos; tidak ada metrik atau request id | `http_api.py:606-609`, `cli.py:313` |

Sudah baik: ringkasan dan embedding inkremental per hash, timeout dan retry ke provider, pool
asyncpg, `SKIP LOCKED`, budget token, `replace_repo` dalam satu transaksi.

### Celah fitur

- MCP tidak bisa menelusuri simbol, flow atau pemanggil secara langsung; hanya lewat jawaban.
- Tidak ada event PR, client GitHub API, Slack, email, atau action CI untuk `check_change`.
- Tidak ada link antar repo (klien HTTP → route, impor paket). Agent membaca maks 3 repo.
- Tidak ada ekspor/impor note, glossary dan memory; audit log hanya untuk note.
- Pertanyaan tak terjawab hanya dihitung per hari, tidak ada daftarnya (`postgres_stats.py:38-61`).

## Rencana

Tiap langkah seukuran satu PR. S = sampai satu hari, M = beberapa hari, L = lebih dari seminggu.
Perkiraan ini dari membaca kode, belum dari prototipe.

### Gelombang 1: terasa cepat dan bisa dipercaya

| Langkah | Isi | Ukuran | Cara memeriksa |
|---|---|---|---|
| P0 | Catat waktu per tahap (rewrite, route, loop, guard, verifikasi) di `enigram_queries.result` dan tampilkan di Trace | S | Trace satu pertanyaan menunjukkan lima angka yang jumlahnya ≈ `query_secs` |
| P1 | Stream jawaban akhir token demi token (event SSE `delta`), keepalive tiap 15 detik, tombol Stop | M | Teks pertama muncul sebelum `answer`; Stop menghentikan run; tes SSE diam 60 detik tetap hidup |
| P2 | Guard dan verifikasi jalan bersamaan; `terms` disimpan di `Workspace`; sesi chat dimuat dengan satu query | S | Angka P0 sebelum dan sesudah pada 10 pertanyaan golden; jawaban identik |
| P3 | Sitasi `[n]` bisa diklik: panel samping berisi potongan kode di `file:line@sha` dengan highlight, tautan ke Knowledge | M | Klik `[1]` di jawaban membuka baris yang benar tanpa pindah halaman |
| P4 | Ketahanan web: error boundary, 401 di mana pun kembali ke sign-in, tombol Retry di `ErrorAlert`, `React.lazy` per halaman | S | Tes vitest untuk tiga kasus; ukuran chunk awal dilaporkan sebelum dan sesudah |

Catatan P1: verifikasi baru selesai setelah teks tampil, jadi tanda per kalimat muncul
belakangan. Kalau `VERIFY_BADGES` aktif, itu perlu keputusan (lihat Keputusan 1).

### Gelombang 2: pengguna baru dan lingkaran umpan balik

| Langkah | Isi | Ukuran | Cara memeriksa |
|---|---|---|---|
| P5 | First-run: checklist di Dashboard (tambah sumber → tunggu → tanya), chat memeriksa `check_readiness`, contoh pertanyaan dibuat dari entry point repo itu sendiri | M | Workspace kosong: tiap halaman mengarah ke langkah berikutnya; contoh pertanyaan menyebut route yang benar-benar ada |
| P6 | Status index global: polling di tingkat aplikasi, toast saat selesai atau gagal, pesan error dengan saran, tombol sync ulang | S | Pindah halaman saat index berjalan, toast tetap muncul |
| P7 | Job: kolom `attempts`, ulang otomatis untuk error sementara (maks 3), berhenti mengantre ulang job yang mematikan worker | S | Tes: job gagal dua kali lalu sukses; job ke-4 ditandai gagal permanen |
| P8 | Jempol naik/turun per jawaban, disimpan dengan id query. Halaman "Pertanyaan tak terjawab": `found=false`, `[unsupported]`, `partly`, jempol turun, dikelompokkan per repo | M | Daftar bisa dibuka dari Dashboard; dari satu baris bisa langsung menulis note |

P8 adalah fondasi ide 5 (`ideas.md`) tanpa integrasi Slack atau email.

### Gelombang 3: fitur yang dimiliki pesaing

| Langkah | Isi | Ukuran | Cara memeriksa |
|---|---|---|---|
| P9 | Tool MCP mentah: `find_symbol`, `get_flow`, `get_callers`. Membungkus fungsi yang sudah dipakai agent di `code_agent.py:607,687` | S | Dari Claude Code: flow satu route didapat tanpa panggilan LLM di sisi Enigram |
| P10 | Wiki per repo: halaman per fitur dirakit dari ringkasan dan flow yang sudah tersimpan, diagram Mermaid dari edge graph, note manusia tampil di halamannya. Tanpa LLM baru untuk versi pertama | M | Halaman wiki umami terbuka; diagram cocok dengan `entrypoint_flow`; re-index hanya mengubah halaman yang simbolnya berubah |
| P11 | Impact Brief 2a (ide 2, tanpa LLM) sebagai komentar PR, plus GitHub Action yang memanggil `check_change` | L | PR uji di repo contoh mendapat komentar berisi flow dan note yang terkena |
| P12 | Ekspor dan impor note, glossary, memory (JSON); audit log untuk member, key, repo | M | Ekspor → workspace baru → impor → jumlah dan isi sama |

P10 sengaja dirakit dari data yang ada. Halaman ringkasan arsitektur yang ditulis LLM bisa
menyusul kalau versi rakitan terbukti dipakai.

### Gelombang 4: eksperimen dengan gerbang ukur

Hanya dikerjakan kalau angka dari P0 mendukungnya.

- **P13 Jalur cepat.** Pertanyaan sederhana dijawab sekali jalan dari `search_code` tanpa loop.
  Gerbang: pada 43 pertanyaan umami, sitasi benar tidak turun dan p50 turun minimal separuh.
  Kalau gagal, dibuang.
- **P14 Cache jawaban di produksi**, kunci: pertanyaan + sha index + revisi note. Gerbang:
  pertanyaan berulang cukup sering di `enigram_queries` untuk sepadan (dihitung dulu).
- **P15 Konkurensi index.** Naikkan default `LLM_MAX_ASYNC`, batch embedding paralel. Gerbang:
  waktu index nestjs-boilerplate sebelum dan sesudah, tanpa error rate limit.

### Gelombang 5: resep entry point dan PHP

Ditambahkan 2026-12-23 dari diskusi dengan owner. Tujuannya: Enigram menyesuaikan diri dengan
repo yang di-index, tanpa adapter tulisan tangan per framework, dan mendukung PHP.

Prinsip yang dipegang:

- Enigram menulis **aturan (data)**, bukan script. Script buatan LLM berarti menjalankan kode
  yang dipengaruhi isi repo, dan itu membatalkan jaminan `ts-graph` ("never installs, imports
  or runs anything from the repository").
- Simbol dan edge tetap dikerjakan parser yang teruji per bahasa. LLM tidak menulis parser:
  edge yang salah tidak menimbulkan error, hanya jawaban salah dengan sitasi yang meyakinkan.
- Yang disesuaikan per repo hanya entry point. Di `ts-graph` itu `lib/entrypoints/*`, sekitar
  450 dari 1.900 baris.

Tiga pola resep, diambil dari tiga adapter yang ada:

| Pola | Contoh sekarang | Perkiraan cakupan lain (belum diuji) |
|---|---|---|
| Decorator atau atribut | Nest `@Get()` | Symfony `#[Route]`, routing-controllers |
| Konvensi file + export | Next `app/**/route.ts` | Remix, SvelteKit, Next Pages Router |
| Pemanggilan fungsi | Express `router.get(path, handler)` | Fastify, Hono, Koa, BullMQ, Laravel `Route::get()` |

| Langkah | Isi | Ukuran | Cara memeriksa |
|---|---|---|---|
| P16 | Prototipe PHP: `tools/php-graph` di atas nikic/PHP-Parser (`NameResolver` untuk nama kelas, tipe yang dideklarasikan untuk `$this->x->y()`), menulis `symbols.jsonl` dan `edges.jsonl` yang sama. Panggilan yang tidak bisa diselesaikan ditandai `unresolved`, tidak ditebak | M | Gerbang di bawah |
| P17 | Mesin resep di `ts-graph`: skema JSON untuk tiga pola, Nest/Next/Express ditulis ulang sebagai resep bawaan | M | Tes fixture yang ada tetap lolos; `entrypoints.jsonl` identik sebelum dan sesudah di nestjs-boilerplate dan umami |
| P18 | Resep buatan LLM saat sync pertama: sidik jari repo (dependensi, struktur folder, contoh file) → resep → validasi skema → uji coba. Dibuang kalau tidak menemukan lebih banyak entry point daripada `generic`. Dibuat ulang hanya kalau sidik jari dependensi berubah | M | Satu repo Fastify atau Hono: entry point ditemukan vs hitungan manual |
| P19 | Penyimpanan: tabel resep per repo di Postgres (resep, versi, sidik jari, sumber `generated`/`human`/`file`, status). File `.enigram/entrypoints.json` di repo menang atas yang tersimpan. Tampil dan bisa diedit di Pipeline | S | Edit resep di UI → re-index → entry point berubah |
| P20 | PHP penuh: resep entry point untuk framework repo owner, pemilih sidecar per bahasa di `ts_graph_sidecar.py`, kosakata edge dan prompt dinetralkan dari TypeScript/NestJS (`domain/code.py:16-56`), label "perkiraan" di `report.json` dan UI | L | Satu repo PHP ter-index; pertanyaan tentang satu route dijawab dengan sitasi ke baris yang benar |

Gerbang P16, diukur di satu repo PHP sebelum P20 dikerjakan:

1. Persentase panggilan yang diselesaikan ke simbol, dibandingkan dengan angka yang sama untuk
   `ts-graph` di umami (angka pembanding belum dihitung).
2. Entry point yang ditemukan dibanding hitungan manual dari file route.

Kalau angka 1 jauh di bawah TypeScript, flow akan terlalu kasar, dan P20 ditinjau ulang.

Yang sudah diketahui akan bolong di PHP: variabel tanpa tipe (`$x->save()`), nama fungsi tanpa
namespace di dalam namespace (dokumentasi PHP-Parser menyebutnya tidak bisa diselesaikan secara
statis), dan sihir framework (facade Laravel, `app('nama')`, method Eloquent). PHPStan atau
Psalm bisa menutup sebagian, tapi butuh `vendor/` terpasang; tidak dipakai di versi pertama.

Batas resep: mount path lintas file (`app.use('/api', router)`, 220 baris di `express.mjs`)
mungkin tidak muat di resep deklaratif. P17 akan menunjukkannya; kalau tidak muat, Express tetap
adapter tulisan tangan.

Urutan: P16 dulu (murah, menentukan apakah PHP layak), lalu P17 → P18 → P19 → P20. Gelombang ini
tidak bergantung pada gelombang 1-4.

### Ditunda ke rencana lain

- Worker per workspace, parse graph inkremental, index HNSW, link antar repo: belum
  direncanakan.
- Bahasa selain TypeScript dan PHP: menyusul setelah gelombang 5 membuktikan pola sidecar per
  bahasa.
- "Kenapa" dari PR, Jira, Slack (model Unblocked): lanjutan ide 3, butuh client GitHub dari P11.
- Metrik dan tracing (OpenTelemetry), rate limit per key: saat deploy AWS dikerjakan.

## Masukan dari Omnigraph

Ditambahkan 2026-12-26. Sumber: https://github.com/ModernRelay/omnigraph pada commit `5096c83`
(README, panduan MCP, search dan change feed, serta ADR 0045, 0046, 0047 dan "Logical graph
fingerprints"). Kode Rust-nya tidak dibaca. Omnigraph adalah mesin database graph di atas Lance
dan object storage; yang diambil adalah aturan kontraknya, bukan mesinnya.

| Yang diambil | Masuk ke |
|---|---|
| Satu handler untuk HTTP dan MCP, dengan izin yang sama | Aturan permukaan agent, M3 |
| Hasil baca MCP punya batas ukuran | Aturan permukaan agent, 3.1 |
| Penolakan membawa kode tetap dan satu cara memperbaiki | 3.8, dipakai 2.4 |
| Sidik jari logis graph untuk membuktikan dua graph sama | 3.11, dipakai 3.10 dan 3.6 |
| Tiap perbaikan bug membawa tes yang pernah terlihat gagal | Aturan umum, M0 |
| Tulisan agent sebagai usulan yang dipublikasikan kemudian | Pilihan rancangan B di 3.6 |
| Panduan pakai sebagai resource MCP | Tugas kecil di 3.1 |
| Agent bisa bertanya ke graph dengan filter, bukan hanya lewat tool tetap | 3.9 (filter tertutup, bukan bahasa query) |
| Membaca graph pada commit lama | 3.10 (snapshot per tag, bukan riwayat penuh) |

Tidak diambil, dengan alasannya:

- Lance, object storage, bahasa query `.gq`, `cluster.yaml`: itu mesinnya.
- Policy Cedar: peran per workspace sudah ada.
- Simulasi deterministik, TLA+, Lean: sepadan untuk mesin penyimpanan, berlebihan di sini.
- Branch dan merge tiga arah: kebutuhan Enigram hanya index sementara untuk head PR (3.6).
- Change feed dengan cursor: `what_changed_since` sudah ada; cursor baru berguna kalau ada
  konsumen luar yang harus tahan putus.
- Tulis bersyarat (412 kalau data sudah bergerak): belum ada laporan edit note yang saling
  menimpa. Ditinjau lagi kalau itu muncul.
- Laporan status index dengan enam keadaan: `check_readiness` sudah menjawab kebutuhan yang
  sama; kode alasannya ikut 3.8.

Sudah ada di Enigram, jadi tidak jadi langkah: fusi peringkat RRF dengan pemutus seri per id
(`code_embeddings.py:36-42`), `body_hash` per simbol, deteksi `needs_verification` dan
`orphaned` dengan kandidat relink (`application/staleness.py`), note usulan agent yang menunggu
persetujuan manusia, dan tanda `readOnlyHint` di tool MCP.

Dokumen "rencana adopsi mekanisme Omnigraph" (2026-12-26, dari luar repo) mengusulkan enam fase.
Fase 3 dan 5 sudah ada di kode; fase 4 sebagian besar sudah ada dan sisanya (satu query, HNSW)
menunggu angka 1.1; fase 6 tercakup aturan M0. Fase 1 (index per run) tercatat sebagai pilihan
B di 3.6. Fase 2 (parse per `tsconfig`, ringkasan lazy untuk melepas `CODE_MAX_*`) tidak
dijadwalkan: batasnya sudah bisa dimatikan (`0`), dan belum ada repo nyata yang gagal karena
ukurannya. Langkah nolnya, kalau repo seperti itu muncul: jalankan sidecar dengan batas 0 dan
catat RAM, waktu dan perkiraan token.

## Urutan yang disarankan

P0 → P1 → P3 → P2 → P4, lalu P8 → P5 → P6 → P7, lalu P9 → P10 → P12 → P11.

Alasannya: P0 murah dan menentukan apakah P2 dan gelombang 4 layak. P1 dan P3 adalah dua
perubahan yang langsung dilihat tiap pengguna di tiap pertanyaan. P11 terakhir karena satu-satunya
yang butuh izin token baru.

## Keputusan owner

1. P1: kalau `VERIFY_BADGES` aktif, apakah teks boleh tampil dulu lalu tandanya menyusul?
   Saran: ya.
2. P8: siapa yang boleh melihat daftar pertanyaan tak terjawab? Saran: maintainer ke atas.
3. P10: wiki versi rakitan dulu (tanpa LLM), atau langsung dengan halaman arsitektur buatan LLM?
   Saran: rakitan dulu.
4. P11: token dengan izin tulis komentar PR (sama dengan keputusan terbuka di `ideas.md`).
5. P13: apakah jalur cepat boleh dicoba, mengingat keputusan 2026-11-09 "akurasi di atas biaya"?
6. P16: framework dan versi PHP repo yang dituju (Laravel, Symfony, CodeIgniter, tanpa
   framework). Kode tanpa deklarasi tipe jauh lebih sulit daripada PHP 8.
7. P16: repo PHP mana yang dipakai untuk gerbang.
8. P20: runtime PHP ditambahkan ke image API (ukuran belum diukur), atau sidecar PHP jadi
   container terpisah?
9. P18: resep buatan LLM langsung dipakai, atau menunggu disetujui di Pipeline? Saran: langsung
   dipakai kalau lolos uji coba, karena isinya data dan bisa diedit.

## Yang belum diperiksa

- Latensi nyata per tahap, ukuran bundle setelah gzip, dan tampilan di ponsel (aplikasi tidak
  dijalankan; Playwright MCP gagal tersambung).
- Apakah `LLM_MAX_ASYNC=2` juga membatasi pertanyaan dokumen bersamaan di LightRAG.
- Apakah `answer_code_question` (N+1 di `code_query.py:120-123`) masih dipakai di produksi.
- Fitur pesaing tidak dicoba langsung; diambil dari dokumentasi dan blog mereka.
- Gelombang 5: tidak ada yang diprototipekan. Cakupan tiga pola resep adalah perkiraan dari
  membaca adapter yang ada; ketelitian edge PHP belum diukur.

## Sumber riset

- DeepWiki: https://docs.devin.ai/work-with-devin/deepwiki , https://cognition.ai/blog/deepwiki
- Google Code Wiki: https://developers.googleblog.com/ja/introducing-code-wiki-accelerating-your-code-understanding/
- Factory AutoWiki: https://factory.ai/news/wiki
- Greptile, CodeRabbit: https://www.greptile.com/content-library/best-ai-code-review-tools ,
  https://dev.to/pickuma/ai-code-review-tools-compared-coderabbit-greptile-and-diamond-in-2026-h74
- Sourcegraph: https://sourcegraph.com/blog/automated-code-review-tools
- Swimm: https://github.com/apps/swimm-io
- Mintlify Autopilot: https://mintlify.com/blog/autopilot
- Unblocked: https://getunblocked.com/blog/unblocked-context-engine-for-agents/index.md
- Augment Context Engine MCP: https://www.augmentcode.com/changelog/context-engine-mcp-in-ga
- codebase-memory-mcp: https://arxiv.org/abs/2603.27277
- lxDIG MCP: https://github.com/lexCoder2/lxDIG-MCP
- Semantic vs agentic search di SWE-QA: https://huggingface.co/papers/2608.01507
- Agent Retrieval Bench: https://arxiv.org/abs/2607.24882
- PHP-Parser, name resolution:
  https://github.com/nikic/php-parser/blob/master/doc/component/Name_resolution.markdown
