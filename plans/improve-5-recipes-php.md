# M5: resep entry point dan PHP

Bagian dari `improvement-plan.md`. Status: **daftar, belum dijadwalkan** (owner 2026-12-26:
hanya M0 dan M1 yang disetujui sekarang; milestone ini bukan komitmen).
Aturan umum ada di `improve-0-baseline.md`.

Tujuan, dua hal yang sejak 2026-12-26 tidak lagi saling menunggu:

- **PHP** (permintaan owner 2026-12-23): 5.0 → 5.1 → gerbang → 5.5.
- **Resep entry point**, supaya Enigram menyesuaikan diri dengan framework repo yang di-index
  tanpa adapter tulisan tangan: 5.2 → 5.3 → 5.4.

Dulu 5.5 menunggu 5.2. Sekarang PHP penuh memakai satu adapter entry point tulisan tangan
untuk framework repo owner, seperti adapter Nest, Next dan Express yang ada. Itu jalan
terpendek ke PHP, dan mesin resep tidak perlu menulis ulang tiga adapter yang sudah jalan
hanya supaya PHP bisa mulai.

Kalau milestone ini dijadwalkan, yang dikerjakan pertama 5.0 lalu 5.1. 5.5 ditahan sampai
gerbang 5.1 lolos. 5.2-5.4 ditahan sampai owner memutuskan jalur resep dimulai.

## Prinsip

- Enigram menulis **aturan (data)**, bukan script. `ts-graph` menjamin ia tidak pernah
  menjalankan apa pun dari repo; script buatan LLM membatalkan jaminan itu.
- Simbol dan edge dikerjakan parser yang teruji per bahasa. LLM tidak menulis parser: edge
  yang salah tidak menimbulkan error, hanya jawaban salah dengan sitasi yang meyakinkan.
- Yang disesuaikan per repo hanya entry point (`tools/ts-graph/lib/entrypoints/*`, sekitar 450
  dari 1.900 baris).

## Urutan

```
PHP:    5.0 ─► 5.1 ─► [gerbang] ─► 5.5
Resep:  5.0 ─► 5.2 ─► 5.3 ─► 5.4     (ditahan; bukan prasyarat PHP)
```

## Angka pembanding dari 5.0

Diisi setelah langkah 5.0 selesai.

| Repo | `calls_resolved_share` | Entry point |
|---|---|---|
| nestjs-boilerplate | belum diukur | belum diukur |
| umami | belum diukur | belum diukur |
| repo Express | belum diukur | belum diukur |

## 5.0 Angka dan snapshot sidecar (S, tanpa LLM)

Dulu 0.3 di M0; dipindah ke sini 2026-12-26 karena pemakainya hanya milestone ini.

- **Konteks.** `tools/ts-graph/lib/graph.mjs:131` sudah menulis `calls_resolved_share` ke
  `report.json`. Angka ini pembanding untuk gerbang PHP (5.1) dan belum pernah dicatat.
  Mesin resep (5.2) menuntut `entrypoints.jsonl` identik sebelum dan sesudah, dan
  belum ada snapshot untuk membuktikannya.
- **Tugas.**
  1. Jalankan `node tools/ts-graph/index.mjs --repo <dir> --out <dir>` pada tiga repo dengan sha
     yang dipaku: nestjs-boilerplate (Nest), umami (Next), dan satu repo Express.
  2. Catat `calls_resolved_share`, jumlah simbol, edge dan entry point per repo.
  3. Simpan `entrypoints.jsonl` ketiganya sebagai snapshot, dengan skrip pembanding. Kalau
     ukurannya terlalu besar untuk repo, simpan hash per baris yang sudah diurutkan.
- **Verifikasi.** `cd tools/ts-graph && npm test` hijau; skrip pembanding melaporkan "identik"
  pada run kedua.
- **Selesai bila.** Tiga angka `calls_resolved_share` tertulis di tabel di atas.
- **Keputusan kecil.** Repo Express mana yang dipakai (perlu yang punya mount path bersarang).
  Kalau repo itu JavaScript, sidecar dijalankan dengan `--javascript`.

## 5.1 Prototipe sidecar PHP (P16, M)

- **Bergantung pada.** 5.0.
- **Keputusan owner (menahan langkah ini).** Framework dan versi PHP yang dituju; repo PHP
  mana yang dipakai untuk mengukur. Kode tanpa deklarasi tipe jauh lebih sulit daripada PHP 8.
- **Konteks.** Kontrak sidecar: `symbols.jsonl`, `edges.jsonl`, `entrypoints.jsonl`,
  `report.json` (`adapters/driven/ts_graph_sidecar.py:80-86`), divalidasi `domain/code.py`.
  nikic/PHP-Parser hanya mem-parse; visitor `NameResolver` menyelesaikan nama kelas lewat
  `namespace` dan `use`.
- **Tugas.** `tools/php-graph`, berdiri sendiri, belum disambungkan ke worker. Simbol: kelas,
  method, fungsi. Edge `calls` untuk `new X`, `X::y()`, dan `$this->prop->y()` bila tipe `prop`
  dideklarasikan. Panggilan lain ditulis dengan `resolved: false`, tidak ditebak. Entry point
  memakai adapter `generic` saja.
- **Gerbang.**
  1. `calls_resolved_share` pada repo PHP dibanding angka tabel di atas. Ambang ditetapkan
     owner setelah melihat angka TypeScript; usulan awal: tidak lebih dari 15 poin di bawahnya.
  2. Periksa tangan 30 edge `resolved: true` yang diambil acak: berapa yang menunjuk ke method
     yang benar. Ini satu-satunya pemeriksaan kebenaran edge yang ada; `calls_resolved_share`
     hanya mengukur cakupan.
- **Yang tidak diukur di sini.** Rencana awal punya gerbang kedua: entry point yang ditemukan
  dibanding hitungan manual dari file route. Prototipe ini hanya memakai adapter `generic`,
  jadi pemeriksaan itu pindah ke 5.5, tempat adapter entry point PHP dibuat.
- **Yang sudah diketahui akan bolong.** Variabel tanpa tipe; nama fungsi tanpa namespace di
  dalam namespace; facade Laravel, `app('nama')`, method Eloquent.
- **Verifikasi.** Tes fixture kecil di `tools/php-graph/test`; keluaran lolos validasi
  `domain/code.py`.
- **Rollback.** Hapus folder; tidak ada yang bergantung padanya.

## 5.2 Mesin resep di `ts-graph` (P17, M, ditahan)

- **Konteks.** Tiga pola dari adapter yang ada: decorator atau atribut (Nest), konvensi file +
  export (Next), pemanggilan fungsi (Express).
- **Tugas.** Skema JSON tertutup untuk tiga pola; Nest, Next dan Express ditulis ulang sebagai
  resep bawaan.
- **Verifikasi.** Snapshot `entrypoints.jsonl` dari 5.0 identik untuk ketiga repo.
- **Risiko.** Mount path lintas file (`app.use('/api', router)`, 220 baris di `express.mjs`)
  mungkin tidak muat di resep. Kalau snapshot Express tidak bisa dibuat identik, Express tetap
  adapter tulisan tangan dan itu dicatat sebagai batas resep.

## 5.3 Resep buatan LLM (P18, M, ditahan)

- **Bergantung pada.** 5.2.
- **Tugas.** Saat sync pertama: sidik jari repo (dependensi, struktur folder, contoh file) →
  LLM menulis resep → validasi → uji coba. Dibuang kalau tidak menemukan lebih banyak entry
  point daripada `generic`. Dibuat ulang hanya kalau sidik jari dependensi berubah.
- **Validasi (masukan Architect).** Skema tertutup; tanpa regex bebas; pola path hanya relatif
  dan di dalam repo; batas ukuran resep; isi repo yang dikirim ke LLM melewati redaksi rahasia
  yang sudah ada.
- **Verifikasi.** Satu repo Fastify atau Hono: entry point ditemukan dibanding hitungan manual.
- **Biaya.** Satu panggilan LLM per repo per perubahan dependensi.

## 5.4 Penyimpanan dan edit resep (P19, M, ditahan)

- **Bergantung pada.** 5.3.
- **Tugas.** Tabel resep per repo (resep, versi, sidik jari, sumber `generated`/`human`/`file`,
  status); `.enigram/entrypoints.json` di repo menang; tampil dan bisa diedit di Pipeline.
- **Ukuran.** M, bukan S (koreksi Developer: penyimpanan, override dan UI sekaligus).
- **Keputusan owner.** Resep langsung dipakai kalau lolos uji coba, atau menunggu disetujui.

## 5.5 PHP penuh (P20, L, ditahan)

- **Bergantung pada.** 5.1 lolos gerbang. Tidak menunggu 5.2 (diubah 2026-12-26).
- **Tugas.** Pemilih sidecar per bahasa di `ts_graph_sidecar.py`; adapter entry point tulisan
  tangan di `tools/php-graph` untuk framework repo owner; kosakata edge dan prompt dinetralkan dari TypeScript dan NestJS
  (`domain/code.py:16-56`); label "perkiraan" di `report.json` dan UI.
- **Keputusan owner.** Runtime PHP di image API, atau container terpisah.
- **Verifikasi.** Satu repo PHP ter-index dari UI; entry point yang ditemukan dibanding
  hitungan manual dari file route-nya; pertanyaan tentang satu route dijawab dengan sitasi ke
  baris yang benar.
