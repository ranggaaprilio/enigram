# M3: permukaan untuk agent, wiki dan PR

Bagian dari `improvement-plan.md`. Status: **draf, belum disetujui owner** (2026-12-23).
Aturan umum ada di `improve-0-baseline.md`. Prasyarat: M0 langkah 0.1.

Tujuan: pengetahuan Enigram bisa dipakai di luar chat (oleh agent, sebagai halaman, di PR) dan
bisa dibawa keluar.

Peringatan dari sesi dev-team (QA): 3.1, 3.4 dan 3.6 menyebarkan isi graph ke tempat lain. Edge
yang salah di sana tidak terlihat sebagai error. Karena itu tiap keluaran membawa sha dan tautan
ke baris kodenya, supaya bisa diperiksa.

## Urutan

```
3.1, 3.2, 3.3, 3.7   (lepas)
3.4                  (menunggu keputusan owner)
3.5 ─► 3.6           (3.5 menunggu keputusan token)
```

3.1 dan 3.7 sama-sama menyentuh permukaan agent (`mcp_server.py`, `http_api.py`); kerjakan
bergantian. Tes PG butuh `ENIGRAM_TEST_PG_DSN` (lihat aturan di `improve-0-baseline.md`).

## 3.1 Tool MCP mentah (P9, S)

- **Konteks.** Agent luar hanya bisa lewat `query_knowledge_base`, rata-rata 24 ribu token per
  pertanyaan (`retrieval-accuracy.md:309-321`). Fungsi yang dibutuhkan sudah dipakai agent
  internal: `find_symbol` (`application/code_agent.py:607`) dan `entrypoint_flow` (`:687`).
  Keduanya method `CodeAgentTools` yang mengembalikan teks untuk prompt, bukan data
  terstruktur. Untuk pemanggil sudah ada `callers` (`application/ports.py:588`,
  `adapters/driven/postgres_code_graph.py:402`).
- **Tugas.** Tiga tool di `adapters/driving/mcp_server.py`: `find_symbol`, `get_flow`,
  `get_callers`. Tanpa panggilan LLM. Putuskan di PR: memakai ulang teks dari `CodeAgentTools`
  apa adanya, atau mengembalikan struktur dari port graph. Hasil dibatasi jumlahnya dan
  menyertakan `file:line@sha`.
- **Verifikasi.** Tes unit per tool; pemeriksaan peran sama dengan `get_annotations`; dari
  Claude Code, flow satu route didapat tanpa token LLM tercatat di `enigram_token_usage`.
- **Catatan.** Boleh dikerjakan bersamaan dengan M1; PM menilainya langkah termurah yang
  langsung berguna.

## 3.2 Ekspor dan impor (P12a, M)

- **Konteks.** Tidak ada ekspor untuk note, glossary atau memory; hanya `regression export`
  (`adapters/driving/cli.py:132`). Note adalah pembeda utama produk dan sekarang hanya hidup di
  Postgres.
- **Tugas.** Ekspor JSON per workspace; impor yang mencocokkan note ke simbol lewat nama dan
  file, dan menandai `orphaned` yang tidak ketemu.
- **Verifikasi.** Tes PG: ekspor → workspace baru → impor → jumlah dan isi sama; impor dua kali
  tidak menggandakan.

## 3.3 Audit log (P12b, S)

- **Konteks.** `annotation_events` hanya mencatat note (`postgres_annotations.py:48`). Member,
  key, repo, hapus dan edit graph tidak tercatat.
- **Tugas.** Satu tabel kejadian (aktor, aksi, target, waktu) dan pencatatan di endpoint yang
  mengubah hal-hal itu. Tampilan di UI tidak termasuk.
- **Verifikasi.** Tes PG per jenis aksi.

## 3.4 Wiki per repo (P10, M, menunggu keputusan)

- **Konteks.** DeepWiki, Google Code Wiki dan Factory AutoWiki memulai dari wiki. Enigram
  sudah menyimpan ringkasan dan flow per entry point.
- **Keberatan yang belum terjawab.** PM: ini bermain di wilayah pesaing dan tidak memperkuat
  pembeda. QA: menyebarkan edge yang salah ke halaman yang tampak resmi.
- **Bentuk yang diusulkan kalau dikerjakan.** Halaman per fitur dirakit dari data tersimpan,
  tanpa LLM baru; diagram Mermaid dari edge; **note manusia tampil di halamannya dan menang
  atas ringkasan**, supaya wiki ini memperlihatkan pembeda Enigram, bukan meniru pesaing.
- **Keputusan owner.** Dikerjakan, ditunda sampai 2.2 menunjukkan orang mencarinya, atau
  tidak dikerjakan. Bisa dibawa ke `council` kalau perlu putusan. Langkah ini belum punya
  kriteria selesai yang bisa diperiksa sampai keputusannya ada.
- **Verifikasi (kalau dikerjakan).** Diagram satu route cocok dengan keluaran `entrypoint_flow`;
  re-index hanya mengubah halaman yang simbolnya berubah.

## 3.5 Client GitHub dan event PR (P11a, M)

- **Konteks.** `application/webhooks.py` hanya punya `parse_push`; token repo hanya dipakai
  untuk operasi git (`application/repo_auth.py`).
- **Keputusan owner (menahan 3.5 dan 3.6).** Token dengan izin baca PR dan tulis komentar. Sama
  dengan keputusan terbuka di `ideas.md`.
- **Tugas.** Parse event `pull_request`; client kecil untuk membaca diff PR dan menulis satu
  komentar (diperbarui, bukan ditambah, pada push berikutnya).
- **Verifikasi.** Tes dengan payload contoh; verifikasi tanda tangan sama dengan push.

## 3.6 Impact Brief tanpa LLM (P11b, L)

- **Bergantung pada.** 3.5.
- **Konteks.** `symbol_changes` dan `affected_files` ada (`application/code_changes.py`).
  Halangan yang dicatat di `ideas.md`: `check_repo` langsung mengubah status note, dan
  `replace_repo` menimpa index, jadi head PR tidak bisa di-parse tanpa merusak index `main`.
- **Tugas.** Mode "hanya melapor" untuk staleness; parse head PR ke tempat sementara dan
  bandingkan hash simbol tanpa menulis ke index; komentar berisi flow yang terkena dan note
  yang akan jadi `needs_verification`.
- **Ukuran.** L. Developer menilai parse terpisah per PR head sebagai perubahan arsitektur;
  rancang dulu sebelum menulis kode, dan cocokkan dengan `v2-architecture.md`.
- **Verifikasi.** PR uji di repo contoh mendapat komentar yang benar; index `main` tidak berubah
  (bandingkan jumlah baris dan sha sebelum dan sesudah).

## 3.7 Action untuk `check_change` (P11c, M)

- **Bergantung pada.** Tidak ada. Ia tidak butuh client GitHub dari 3.5: Action membaca diff
  dari checkout-nya sendiri dan memanggil Enigram dengan API key.
- **Konteks.** `check_change` hanya ada sebagai tool MCP (`adapters/driving/mcp_server.py:829`);
  tidak ada route REST-nya.
- **Tugas.** Route REST yang membungkus logika `check_change` (`application/change_check.py`)
  dengan pemeriksaan peran yang sama; GitHub Action contoh yang mengirim diff PR ke route itu
  dan gagal kalau ada note `verified` yang dilanggar. Dokumentasi di `docs/guides/` dan
  `docs/reference/http-api.md`.
- **Biaya.** Satu keputusan LLM per note di simbol yang berubah, per PR.
- **Verifikasi.** Dijalankan di PR uji: satu kasus melanggar, satu tidak.
