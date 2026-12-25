# M3: permukaan untuk agent, wiki dan PR

Bagian dari `improvement-plan.md`. Status (owner 2026-12-26): **3.9 dan 3.10 dikerjakan**,
bersama langkah yang mereka butuhkan (3.8, 3.1 dan 3.11). Langkah lain di milestone ini
**daftar, belum dijadwalkan**.
Aturan umum ada di `improve-0-baseline.md`. Prasyarat: M0 langkah 0.1.

Tujuan: pengetahuan Enigram bisa dipakai di luar chat (oleh agent, sebagai halaman, di PR) dan
bisa dibawa keluar.

Peringatan dari sesi dev-team (QA): 3.1, 3.4 dan 3.6 menyebarkan isi graph ke tempat lain. Edge
yang salah di sana tidak terlihat sebagai error. Karena itu tiap keluaran membawa sha dan tautan
ke baris kodenya, supaya bisa diperiksa.

## Aturan permukaan agent

Ditambahkan 2026-12-26, diambil dari cara Omnigraph menyusun MCP-nya (`docs/user/operations/mcp.md`
dan ADR 0047 di repo itu). Berlaku untuk tool dan route baru di milestone ini; yang lama tidak
dirombak.

1. **Satu fungsi untuk dua permukaan.** Tool MCP dan route REST memanggil fungsi `application/`
   yang sama, dengan pemeriksaan peran yang sama. Kemampuan baru lahir di keduanya, atau PR-nya
   menyebut kenapa hanya satu. `check_change` yang hanya ada di MCP (lihat 3.7) adalah contoh
   yang ingin dihindari.
2. **Hasil baca punya batas ukuran.** Satu hasil tool dijaga di bawah satu batas karakter, dan
   yang terpotong ditandai `truncated` seperti di `what_changed_since`. Omnigraph memakai batas
   di bawah 50.000 karakter dengan alasan Claude Code memindahkan hasil yang lebih besar ke
   file; angka itu dari dokumentasi mereka dan belum diperiksa sendiri.
3. **Penolakan membawa kode tetap.** Lihat 3.8.

## Urutan

```
Dikerjakan:
3.8 ─► 3.1 ─► 3.9 ─► 3.10
3.11 ──────────────► 3.10   (sidik jari graph; lepas, tanpa LLM, harus merge sebelum 3.10)

Daftar, belum dijadwalkan:
3.1 ─► 3.7           (bergantian, sama-sama menyentuh mcp_server.py dan http_api.py)
3.2, 3.3             (lepas)
3.4                  (menunggu keputusan owner)
3.5 ─► 3.6           (3.5 menunggu keputusan token; 3.6 juga butuh 3.11)
```

3.8 didahulukan supaya tool baru di 3.1 dan route baru di 3.7 lahir dengan kode error, bukan
ditambal sesudahnya. Jalur yang dikerjakan boleh berjalan sejajar dengan M1, dengan satu
perhatian: 3.8, 3.9 dan 3.10 menambah atau mengubah route di `http_api.py`, file yang juga
diubah 1.3 (handler `chat_message`). Jangan buka PR keduanya pada waktu yang sama. File mana
lagi yang disentuh 3.10 belum dihitung (lihat "Belum diperiksa" di langkah itu). Tes PG butuh `ENIGRAM_TEST_PG_DSN` (lihat aturan di `improve-0-baseline.md`).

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
  menyertakan `file:line@sha`. Ketiganya mengikuti aturan permukaan agent di atas: batas
  ukuran dengan tanda `truncated`, dan kode error dari 3.8.
- **Tugas kecil, boleh dilepas.** Panduan pakai tool (kapan `find_symbol`, kapan
  `query_knowledge_base`) sebagai resource MCP yang ikut versi server, seperti Omnigraph
  menyajikan panduannya. Sekarang hanya ada `INSTRUCTIONS` (`mcp_server.py:342`). Belum
  diperiksa apakah SDK MCP yang dipakai mendukung resource; pakai Context7 dulu.
- **Verifikasi.** Tes unit per tool, termasuk satu hasil yang melewati batas ukuran;
  pemeriksaan peran sama dengan `get_annotations`; dari Claude Code, flow satu route didapat
  tanpa token LLM tercatat di `enigram_token_usage`.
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

- **Bergantung pada.** 3.5 dan 3.11 (sidik jari graph, untuk verifikasinya).
- **Konteks.** `symbol_changes` dan `affected_files` ada (`application/code_changes.py`).
  Halangan yang dicatat di `ideas.md`: `check_repo` langsung mengubah status note, dan
  `replace_repo` menimpa index, jadi head PR tidak bisa di-parse tanpa merusak index `main`.
- **Tugas.** Mode "hanya melapor" untuk staleness; parse head PR ke tempat sementara dan
  bandingkan hash simbol tanpa menulis ke index; komentar berisi flow yang terkena dan note
  yang akan jadi `needs_verification`.
- **Ukuran.** L. Developer menilai parse terpisah per PR head sebagai perubahan arsitektur;
  rancang dulu sebelum menulis kode.
- **Pilihan rancangan (ditambahkan 2026-12-26).**
  - A. Parse ke tempat sementara dan bandingkan di memori, tanpa menulis ke index (tugas di
    atas). Paling sederhana; hasilnya hilang setelah komentar ditulis.
  - B. Index per run dengan penunjuk aktif: hasil parse head PR disimpan sebagai run yang
    belum dipublikasikan, dan index `main` adalah run yang ditunjuk. Ini pola "usulan lalu
    publish" yang sudah dipakai untuk note (`proposed`), dan yang Omnigraph pakai untuk commit
    yang menunggu `publish`. Ia juga membuat sync biasa tidak pernah menimpa index yang sedang
    dibaca. Biayanya: kolom run di tabel simbol dan edge, semua query baca disaring per run,
    dan pembersihan run lama.
  - C. Head PR di-index sebagai baris `code_repos` sementara dengan mode "hanya graph" dari
    3.10, lalu dihapus setelah komentar ditulis. Terpisah dari `main` karena `repo_id`-nya
    lain, tanpa kolom baru di tabel simbol. Hanya tersedia kalau 3.10 sudah merge, dan butuh
    cara meng-index sha head PR (3.10 hanya menerima tag dan branch).
  - Saran: A kalau 3.6 dikerjakan sebelum 3.10; C kalau sesudahnya. B baru sepadan kalau index
    harus tetap terbaca utuh selama sync repo besar.
- **Verifikasi.** PR uji di repo contoh mendapat komentar yang benar; index `main` tidak berubah:
  sidik jari graph (3.11) sebelum dan sesudah sama.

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

## 3.8 Kode error tetap (S)

Ditambahkan 2026-12-26, diambil dari Omnigraph (ADR 0047: tiap penolakan membawa kode tetap dan
satu cara memperbaiki). Dikerjakan pertama di milestone ini.

- **Konteks.** `domain/errors.py` hanya punya empat kelas (`EnigramError`,
  `ProviderUnavailableError`, `Forbidden`, `NotFound`). HTTP mengirim `{"detail": "<pesan>"}`
  (`http_api.py:465-470`), dan MCP mengirim teks berawalan status seperti `"404: ..."`
  (`mcp_server.py:353-363`). Agent dan web hanya bisa membedakan kegagalan dengan membaca
  kalimatnya; itu sebabnya 2.4 harus mencocokkan teks untuk memberi saran.
- **Tugas.** `EnigramError` membawa `code` (snake_case, misalnya `workspace_not_found`,
  `role_too_low`, `provider_unavailable`, `repo_not_indexed`) dan `fix` opsional (satu kalimat).
  HTTP mengirim `{"detail", "code", "fix"}`; MCP mengirim hal yang sama. `detail` tetap ada dan
  tetap kalimat yang sama, jadi klien lama tidak rusak. Daftar kodenya ditulis di
  `docs/reference/`. Kode yang sudah terbit tidak berganti arti; kode baru boleh muncul, jadi
  klien harus menerima yang tidak dikenalnya.
- **Batas.** Hanya error yang sudah lewat `EnigramError`. Tidak merombak pesan, dan tidak
  menambah kelas error untuk kasus yang belum pernah terjadi.
- **Verifikasi.** Tes: tiap `code` di daftar punya satu tes yang memicunya lewat HTTP dan, bila
  tool-nya ada, lewat MCP; respons lama (`detail`) tidak berubah teksnya.
- **Rollback.** Revert; field tambahan diabaikan klien lama.

## 3.9 Query graph terstruktur (M)

Ditambahkan 2026-12-26, disetujui owner untuk masuk daftar. Asalnya perbandingan dengan
Omnigraph: agent di sana bisa menulis query graph apa saja; agent di Enigram hanya punya tool
yang sudah disediakan.

- **Bergantung pada.** 3.1 (memakai bentuk hasil dan batas ukuran yang sama) dan 3.8.
- **Konteks.** Setelah 3.1 agent bisa mencari simbol, mengambil satu flow dan pemanggil satu
  simbol. Pertanyaan yang menyaring banyak simbol sekaligus tetap tidak bisa, misalnya "semua
  route yang menyentuh tabel X dan belum punya note `verified`". Bahan bakunya sudah ada di
  port graph (`entrypoints`, `symbols_in_repo`, `callers`, `callees` di
  `application/ports.py:570-588`) dan di `GET /repos/{id}/symbols` (`http_api.py:1000`).
- **Tugas.** Satu fungsi `application/` dengan filter terstruktur, dibuka sebagai tool MCP
  `query_graph` dan route REST (aturan 1). Filternya tertutup, bukan bahasa query:
  - jenis simbol, pola nama atau file, hanya entry point (dengan pola route);
  - "mencapai" atau "dicapai dari" satu simbol lewat jenis edge tertentu, dengan kedalaman
    maksimum yang dibatasi;
  - status note pada simbol (`verified`, `needs_verification`, `orphaned`, tanpa note).

  Hasil: daftar simbol dengan `file:line@sha`, dibatasi jumlah dan ukurannya, dengan
  `truncated`. Tanpa panggilan LLM.
- **Yang sengaja tidak dibuat.** Bahasa query, agregasi, query tersimpan. Filter baru ditambah
  hanya kalau ada pertanyaan nyata yang tidak terjawab (sumbernya: daftar di 2.2).
- **Verifikasi.** Tes PG di graph contoh: tiap filter sendiri, dua filter digabung, kedalaman
  melewati batas ditolak dengan kode dari 3.8. Dari Claude Code: pertanyaan contoh di atas
  dijawab dengan satu panggilan tool, tanpa token LLM di `enigram_token_usage`.
- **Risiko.** Traversal pada repo besar bisa mahal. Batas kedalaman dan batas baris wajib, dan
  waktunya diukur di umami sebelum merge.

## 3.10 Index pada commit lama (M)

Ditambahkan 2026-12-26, disetujui owner untuk masuk daftar. Asalnya perbandingan dengan
Omnigraph, yang bisa membaca graph pada commit mana pun; Enigram hanya menyimpan index terakhir.

- **Bergantung pada.** 3.9 (tugas 3 menambah `ref` ke tool dari 3.1 dan 3.9) dan 3.11 (sidik
  jari graph, untuk verifikasinya).
- **Konteks.** `replace_repo` menghapus lalu menulis ulang isi satu repo
  (`postgres_code_graph.py:279-280`), jadi index lama hilang. Tetapi semua tabel graph bergantung
  pada `repo_id`, dan `code_repos` unik per `(workspace, url, ref)`. Artinya repo yang sama pada
  ref lain sudah menjadi baris tersendiri, dan `ref` menerima nama tag
  (`application/repo_sync.py:68-73`). Index sebuah tag rilis sudah mungkin hari ini sebagai
  sumber kedua; yang belum ada adalah memperlakukannya sebagai snapshot.
- **Tugas.**
  1. Tanda "snapshot" pada baris `code_repos`: tidak ikut sync webhook, tidak dihitung sebagai
     repo aktif di chat dan readiness.
  2. Mode index "hanya graph" untuk snapshot: tanpa ringkasan dan embedding, jadi tanpa biaya
     LLM. Ringkasan dibuat hanya kalau diminta.
  3. `ref` opsional di tool baca (`find_symbol`, `get_flow`, `get_callers`, `query_graph`) dan
     route REST-nya; tanpa `ref` perilakunya tetap.
  4. Diff dua snapshot dari `body_hash` (`symbol_changes` di `application/code_changes.py:51`
     sudah menghitungnya dari dua kumpulan simbol).
- **Batas.** Hanya tag dan branch, bukan sha sembarang (`clone --branch` tidak menerimanya).
  Note tetap melekat pada repo utama dan tidak ditampilkan di snapshot. Chat tidak menjawab dari
  snapshot.
- **Keputusan owner.** Berapa snapshot per repo yang boleh disimpan, dan siapa yang boleh
  membuatnya. Saran: 5 per repo, maintainer ke atas.
- **Verifikasi.** Tes PG: index tag lama tidak mengubah sidik jari (3.11) repo utama; `get_flow`
  dengan `ref` mengembalikan flow versi lama; diff dua tag cocok dengan `git diff --stat` pada
  file yang sama. Tidak ada token LLM tercatat untuk index snapshot.
- **Belum diperiksa.** Berapa tempat di kode yang menganggap satu URL berarti satu repo aktif
  (chat membaca maksimum 3 repo; daftar sumber di Pipeline). Hitung dulu sebelum mulai; kalau
  banyak, ukurannya naik ke L.
- **Rollback.** Kolom tanda punya default; baris snapshot bisa dihapus tanpa menyentuh repo utama.

## 3.11 Sidik jari graph (S, tanpa LLM)

Ditambahkan 2026-12-26, diambil dari Omnigraph (ADR "Logical graph fingerprints"). Dulu 0.5 di
M0; dipindah ke sini karena pemakainya ada di milestone ini, bukan di M1.

- **Bergantung pada.** Tidak ada. Harus merge sebelum 3.10, dan sebelum 3.6 kalau itu dikerjakan.
- **Konteks.** Dua langkah menuntut bukti "graph tidak berubah": 3.10 (index tag lama tidak
  mengubah repo utama) dan 3.6 (index `main` tetap setelah head PR di-parse). Rencana semula
  membandingkan jumlah baris dan sha. Jumlah bisa sama persis sementara satu edge menunjuk ke
  simbol yang salah. Belum ada fungsi digest untuk graph (grep kosong).
- **Tugas.** Satu fungsi yang menghitung sidik jari satu repo dari isi logisnya: simbol (id,
  jenis, file, baris, `body_hash`), edge (asal, tujuan, jenis) dan entry point. Baris diurutkan
  lalu di-hash; keluarannya satu digest per jenis baris, jumlahnya, dan satu digest gabungan.
  Yang tidak ikut: id baris database, waktu, ringkasan, embedding. Algoritmanya diberi nama
  versi (`eg-graph-v1`); digest dari versi berbeda tidak dibandingkan.
- **Bentuk.** Fungsi murni atas `ParsedGraph`, plus pembaca dari Postgres yang menghasilkan
  bentuk yang sama, dan perintah CLI untuk mencetaknya. Tanpa route HTTP atau tool MCP.
- **Verifikasi.** Tes: index yang sama dua kali memberi digest sama; mengubah tujuan satu edge
  mengubah digest edge dan digest gabungan sementara jumlahnya tetap; urutan masukan tidak
  berpengaruh. Tes PG: digest dari `ParsedGraph` sama dengan digest dari yang tersimpan.
- **Selesai bila.** Digest nestjs-boilerplate dan umami pada sha yang dipaku tercatat di PR.
- **Rollback.** Hapus fungsinya; tidak ada skema yang berubah.
