# M4: eksperimen dengan gerbang ukur

Bagian dari `improvement-plan.md`. Status: **daftar, belum dijadwalkan** (owner 2026-12-26:
hanya M0 dan M1 yang disetujui sekarang; milestone ini bukan komitmen).
Aturan umum ada di `improve-0-baseline.md`.

Prasyarat keras untuk 4.1 dan 4.2: M0 langkah 0.2 (baseline) dan M1 langkah 1.1 (waktu per
tahap). Tanpa keduanya gerbangnya tidak bisa dinilai; Architect dan QA di sesi dev-team
menandai ini. 4.3 tidak butuh keduanya.

Tiap run pembanding harus menaikkan `AGENT_VERSION` atau mengosongkan `data/eval/*-cache`
(lihat aturan di `improve-0-baseline.md`); kalau tidak, hasil yang kembali adalah baseline itu
sendiri.

Tiap eksperimen hidup di balik flag env yang default-nya mati. Gagal di gerbang berarti kodenya
dihapus, bukan dibiarkan mati di belakang flag.

Batas yang harus diterima: tidak ada pelabelan benar atau salah (evaluasi penuh ditolak owner).
Gerbang di sini hanya bisa mengatakan "sitasi dan status abstain tidak berubah", bukan "jawaban
tetap benar". Semua set soal berasal dari satu repo (umami).

## Urutan

Ketiganya lepas satu sama lain. Kerjakan hanya yang didukung angka 1.1.

## 4.1 Jalur cepat tanpa agent loop (P13, M)

- **Konteks.** Satu studi (arXiv 2608.01507, SWE-QA, repo Python, belum direplikasi) melaporkan
  pencarian semantik sekali jalan lebih benar dan lebih murah daripada agentic search. Owner
  memutuskan 2026-11-09 "akurasi di atas biaya".
- **Keputusan owner.** Apakah eksperimen ini boleh dicoba.
- **Yang perlu dibangun dulu.** Tidak ada penilai "pertanyaan sederhana" hari ini. Router tidak
  dipanggil untuk agent Auto, Business dan Overview (`domain/chat.py:45-52`) dan tidak punya
  label semacam itu (`application/routing.py:112-124`). Langkah ini harus mendefinisikan
  penilainya sendiri, dan cara termurah yang tidak butuh penilai adalah: coba sekali jalan
  untuk semua pertanyaan, lalu jatuh ke loop kalau guard menolak.
- **Tugas.** Jawab dari `search_code` sekali jalan; kalau guard menolak, jatuh ke loop penuh.
- **Gerbang.** Pada 43 pertanyaan umami: "bukti dikutip" tidak turun dari baseline 0.2 lebih
  dari toleransi yang tertulis di 0.2 (selisih antara dua run baseline; angka lama 0,798 dari
  run agent R1), dan p50 turun minimal separuh, dihitung termasuk pertanyaan yang jatuh ke
  loop.
- **Biaya.** Dua kali ~43 pertanyaan. Minta izin owner.

## 4.2 Cache jawaban di produksi (P14, M)

- **Konteks.** Cache agent hanya aktif kalau `cache_dir` diisi, dan hanya evaluasi yang
  mengisinya (`application/code_agent.py:918`). LightRAG dibuka dengan `query_cache=False`
  (`adapters/driving/workspaces.py:103`).
- **Langkah nol, tanpa kode.** Hitung dari `enigram_queries` berapa persen pertanyaan yang
  berulang persis. Kalau kecil, eksperimen ini selesai di sini.
- **Keadaan kunci sekarang** (`code_agent.py:911-937`).
  - Revisi note sudah ada dan sudah dipakai (`notes.version`,
    `adapters/driven/postgres_annotations.py:375`, `code_agent.py:923`).
  - Revisi glossary belum ada dan harus dibangun.
  - Cache dilewati di route agent (`docs is None`, `:918`), yaitu route default; untuk
    menyalakannya perlu revisi index dokumen juga.
  - Riwayat dan ringkasan percakapan ikut di kunci (`:932-937`), jadi pertanyaan lanjutan di
    chat hampir tidak pernah kena.
  - Cache berupa file di disk, tidak cocok dengan API stateless; perlu pindah ke Postgres atau
    Redis.
- **Kunci yang dituju.** Yang sudah ada, ditambah revisi glossary, revisi index dokumen, agent
  yang dipilih dan peran penanya. Belum diperiksa apakah jawaban memang berbeda per peran;
  kalau tidak, peran tidak perlu masuk kunci.
- **Ukuran.** Mengingat lima hal di atas, ini lebih dekat ke L daripada M, dan manfaatnya
  terbatas pada pertanyaan pertama yang berulang persis. Langkah nol di atas menentukan apakah
  layak.
- **Gerbang.** Tes invalidasi: mengubah satu note, satu term, atau re-index membuat cache
  meleset. Pertanyaan berulang kembali di bawah 1 detik.

## 4.3 Konkurensi index (P15, S)

- **Konteks.** `LLM_MAX_ASYNC` default 2 (`config.py:422`), dipakai sebagai semaphore di
  `application/code_summary.py:190`; batch embedding 128 teks ditunggu satu per satu
  (`application/code_embeddings.py:145-149`).
- **Belum diperiksa.** Nilai yang sama diteruskan ke LightRAG (`lightrag_engine.py:75`);
  menaikkannya mungkin juga mengubah konkurensi pertanyaan dokumen.
- **Tugas.** Batch embedding paralel dengan batas; ukur default 2, 4 dan 8.
- **Gerbang.** Waktu index penuh nestjs-boilerplate turun, tanpa error 429 dari provider, dan
  jumlah ringkasan serta jumlah embedding yang tersimpan sama. Sidik jari graph tidak dipakai
  di sini (dicabut 2026-12-26): konkurensi hanya mengubah ringkasan dan embedding, dan keduanya
  sengaja tidak masuk sidik jari.
- **Biaya.** Tiga kali index penuh (ringkasan LLM). Minta izin owner.

## Tidak termasuk

Worker per workspace, parse graph inkremental dan index HNSW tidak ada di sini dan belum
direncanakan.
