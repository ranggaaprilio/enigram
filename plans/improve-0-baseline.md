# M0: baseline sebelum ada perubahan

Bagian dari `improvement-plan.md`. Status: **disetujui owner 2026-12-26** (disusun 2026-12-23).

Tujuan: punya angka dan jaring pengaman sebelum milestone lain dikerjakan. Ditambahkan setelah
sesi dev-team: keempat peran menilai "cara memeriksa" di rencana tidak berarti tanpa baseline.

Dua langkah pindah 2026-12-26 karena bukan baseline untuk M1: angka dan snapshot sidecar (dulu
0.3) sekarang 5.0 di `improve-5-recipes-php.md`, dan sidik jari graph (dulu 0.5) sekarang 3.11
di `improve-3-agent-surfaces.md`. Nomor 0.4 tidak digeser supaya rujukan lama tetap cocok.

Aturan untuk semua langkah (berlaku juga di M1-M5):

- Satu langkah = satu branch dari `main` = satu PR. Jangan menumpuk PR; owner yang merge.
- Sebelum PR: `make lint` dan `make test` hijau. `make test` **tidak** menjalankan dua hal:
  tes Postgres (dilewati tanpa `ENIGRAM_TEST_PG_DSN`, lihat `apps/api/tests/conftest.py:75`) dan
  tes `tools/ts-graph`. Langkah yang menyebut "tes PG" harus dijalankan dengan DSN itu terisi
  (`make db` dulu); langkah yang menyentuh sidecar menjalankan `cd tools/ts-graph && npm test`.
- Evaluasi memakai cache jawaban di `data/eval/*-cache`, dan kuncinya tidak berubah kalau hanya
  alur kodenya yang berubah. Langkah yang membandingkan dengan baseline harus menaikkan
  `AGENT_VERSION` (`application/code_agent.py:74`) atau mengosongkan cache itu dulu; kalau
  tidak, hasil lama yang kembali.
- PR yang memperbaiki bug membawa tes yang pernah terlihat gagal sebelum perbaikannya, di
  tingkat termurah yang menangkap bug itu; PR menyebut cara gagalnya. Tes yang tidak pernah
  terlihat gagal tidak menjaga apa pun. (Diambil dari Omnigraph, ADR 0045.)
- Commit dan PR tanpa baris atribusi (`Co-Authored-By`, "Generated with").
- Langkah yang memanggil LLM butuh izin owner dulu; biayanya disebut di langkahnya.

## Urutan

```
0.1 ──► 0.2
0.4        (lepas, butuh stack jalan)
```

0.1 dan 0.4 bisa dikerjakan bersamaan. 0.2 menunggu 0.1.

## 0.1 Tes Postgres yang flaky (S)

- **Konteks.** Catatan 2026-11 menyebut dua tes gagal di `main`: kasus `proposal_columns` di
  `apps/api/tests/test_annotations_pg.py` dan kasus sesi di `apps/api/tests/test_principals_pg.py`.
  Belum diperiksa apakah masih gagal hari ini.
- **Tugas.** Jalankan keduanya lima kali di `main`. Kalau masih gagal: cari sebabnya (urutan
  tes, skema tersisa, data bersama) dan perbaiki. Kalau sebabnya di luar jangkauan satu hari,
  tandai `xfail` dengan alasan tertulis, jangan dihapus.
- **Verifikasi.** `make db`, isi `ENIGRAM_TEST_PG_DSN`, lalu
  `uv run pytest apps/api/tests/test_annotations_pg.py apps/api/tests/test_principals_pg.py`
  lima kali berturut-turut hijau.
- **Selesai bila.** Tiga run `make test-all` berturut-turut memberi daftar lulus dan gagal yang
  sama, dan daftar gagalnya kosong atau hanya berisi `xfail` yang beralasan.
- **Rollback.** Revert PR; tidak ada perubahan skema.

## 0.2 Baseline jawaban dan retrieval (S, memanggil LLM)

- **Bergantung pada.** 0.1.
- **Konteks.** `eval/golden.yaml` berisi 90 pertanyaan; yang boleh dipakai bebas hanya split
  `dev` (11 pertanyaan). Split `verdict` dan `reserve` terkunci di balik `--allow-verdict`
  (`adapters/driving/cli.py:253-255`) dan tidak disentuh. `eval/golden-umami.yaml` berisi 43
  pertanyaan. Angka terakhir di `retrieval-accuracy.md:279-321`: retrieval R2a recall@6 0,798;
  run agent R1 "bukti dikutip" 0,798, p50 8,9 detik, rata-rata 24 ribu token. Belum ada angka
  pada commit `main` sekarang.
- **Prasyarat.** Kedua repo (nestjs-boilerplate dan umami, pada sha yang dipaku di file golden)
  sudah ter-index di workspace yang dipakai.
- **Tugas.** Kosongkan `data/eval/*-cache`, lalu pada `main`:
  1. `uv run enigram golden answer --system enigram-agent --split dev`
  2. `uv run enigram golden answer --system enigram-agent --file eval/golden-umami.yaml`
  3. `uv run enigram golden retrieval --file eval/golden-umami.yaml --answers <file jawaban dari 2>`

  Default `--system` adalah `mix` (index dokumen), jadi `--system enigram-agent` wajib ditulis.
  Periksa flag di `--help` sebelum menjalankan; belum saya jalankan sendiri.

  Lalu kosongkan cache itu lagi dan ulangi ketiganya pada commit yang sama (run B). Tanpa
  mengosongkan cache, run B hanya mengembalikan jawaban run A.
- **Kenapa dua kali.** Loop agent memakai `temperature=0.0` (`application/pydantic_loop.py:154`),
  tetapi provider hosted tetap bisa memberi sitasi yang berbeda antar run. Satu run tidak
  memberi tahu berapa besar selisih yang muncul tanpa perubahan kode, jadi gerbang "sama dengan
  baseline" bisa gagal tanpa sebab. Pada 43 pertanyaan, satu pertanyaan sudah 2,3 poin.
- **Biaya.** 2 × 54 jawaban × ~24 ribu token ≈ 2,6 juta token (perkiraan dari rata-rata lama).
  **Minta izin owner sebelum menjalankan.**
- **Verifikasi.** File hasil kedua run ada di `data/eval/` dan ringkasannya ditambahkan ke
  `docs/evaluation/how-it-works.md` dengan tanggal dan sha.
- **Selesai bila.** Untuk tiap 54 pertanyaan dan tiap run tercatat: kumpulan sitasi, status
  abstain, detik dan token; plus recall@6, recall@20 dan MRR@20 untuk umami. Selisih A lawan B
  tertulis di tabel di bawah.
- **Catatan.** Ini bukan evaluasi penuh (item 14, ditolak owner). Tidak ada pelabelan benar
  atau salah; yang dibandingkan nanti hanya sitasi, status abstain, waktu dan token.

### Toleransi gerbang

Diisi setelah kedua run selesai. Gerbang di M1 dan M4 yang berbunyi "sama dengan baseline" atau
"tidak turun dari baseline" dibaca: selisihnya terhadap run A tidak melebihi selisih run A
lawan run B di tabel ini.

| Ukuran | `dev` (11) | umami (43) |
|---|---|---|
| Pertanyaan dengan kumpulan sitasi berbeda | belum diukur | belum diukur |
| Pertanyaan dengan status abstain berbeda | belum diukur | belum diukur |
| Selisih "bukti dikutip" | tidak berlaku | belum diukur |
| Selisih recall@6 | tidak berlaku | belum diukur |
| Selisih p50 detik | belum diukur | belum diukur |

Kalau selisih A lawan B ternyata besar (misalnya lebih dari seperlima pertanyaan berubah
sitasinya), gerbang berbasis sitasi tidak bisa dipakai apa adanya. Berhenti dan bahas dengan
owner sebelum M1 memakainya.

## 0.4 Smoke test browser (S)

- **Konteks.** Tidak ada tes yang menjalankan alur nyata; vitest hanya per halaman. Playwright
  MCP tidak punya Chrome di mesin ini, tetapi `playwright-core` dengan channel `msedge` jalan.
- **Tugas.** Satu skrip di luar CI: buka Chat, kirim satu pertanyaan ke repo yang sudah
  ter-index, tunggu jawaban, pastikan ada minimal satu sitasi. Langkah "teks muncul bertahap"
  dan "klik sitasi" ditambahkan saat M1 mengerjakannya.
- **Verifikasi.** Skrip keluar 0 terhadap `make up` dengan repo contoh ter-index.
- **Selesai bila.** README skrip menyebut prasyaratnya (stack jalan, kunci LLM, repo ter-index).
- **Biaya.** Satu pertanyaan LLM per run.
