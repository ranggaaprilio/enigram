# Upload DDL per workspace

Rencana dibuat 2026-12-12. Keempat keputusan owner diambil 2026-12-12 (semua usulan diterima).
Belum diimplementasikan.

## Masalah

Indeks DDL (fitur 4 di `plans/ontology-features.md`) hanya membaca file `.sql` di dalam repo
yang diindeks. Banyak project tidak menyimpan skema di repo: database dikelola tim lain,
migrasi ada di repo terpisah, atau skema hanya ada sebagai `pg_dump --schema-only`. Satu project
(workspace) juga bisa punya beberapa repo yang memakai database yang sama. Menyimpan salinan
skema di tiap repo akan berbeda-beda seiring waktu.

Permintaan owner (2026-12-12): **upload per workspace**, karena satu project bisa punya lebih dari
satu repo dengan database yang sama.

## Usulan

File DDL di-upload sekali ke workspace. Setiap index kode di workspace itu membacanya bersama
file `.sql` milik repo, sehingga semua yang sudah ada langsung berlaku: simbol tabel dan kolom,
edge kode ke tabel (SQL mentah dan Prisma), tanda PII, `find_symbol`, dan `check_change`.

Simbol tetap disimpan per repo (`code_symbols.repo_id`), jadi setiap repo mendapat salinan
tabel dari file upload. Ini mengikuti model yang ada: graph kode, pencarian, dan sitasi semuanya
per repo. Satu simbol tabel bersama lintas repo butuh perubahan skema dan query yang jauh lebih
besar, dan tidak diperlukan untuk menjawab "repo mana menyentuh tabel X": pertanyaan itu bisa
dijawab per repo lalu digabung.

## Fase

### W1: simpan dan baca

- Endpoint `POST /schema` (multipart, `.sql`, batas ukuran sama dengan upload dokumen),
  `GET /schema` (daftar file: nama, ukuran, waktu), `DELETE /schema/{name}`.
  Role: maintainer, sama dengan upload dokumen.
- File disimpan di BlobStore workspace (`BLOB_URL`, sudah per workspace) dengan kunci
  `schema/<nama>.sql`. Tidak ada tabel Postgres baru: daftar file dibaca dari `blobs.names()`.
- `index_code` mengunduh file itu ke folder sementara dan `index_ddl` membacanya bersama file
  repo. Path simbolnya `schema/<nama>.sql` (bukan path di repo), sehingga jelas asalnya.
- Dialek: dari nama file seperti sekarang (`clickhouse` di nama → ClickHouse), selain itu
  Postgres. Field dialek di upload ditunda sampai ada kebutuhan.
- Laporan index: `code.ddl.uploaded` = jumlah file upload yang dibaca.

Gerbang: gabungkan migrasi umami (`prisma/migrations/*/migration.sql`, berurutan) jadi satu
file, upload ke workspace uji, lalu index umami dengan folder `prisma/migrations` diabaikan.
Hasilnya harus sama dengan sekarang: jumlah tabel dan kolom, edge `reads_table`/`writes_table`,
dan tanda PII.

**Hasil W1 (2026-12-12): gerbang lulus.** Migrasi Prisma umami (29 file) digabung jadi satu
file upload, folder `prisma/migrations` dihapus dari salinan repo. Dibandingkan dengan index dari
repo: 472 simbol tabel/kolom beserta tanda PII sama, 352 edge `reads_table`/`writes_table` (SQL
mentah + Prisma) sama, 1 foreign key sama; 241 statement, 10 tidak ter-parse, di keduanya.
Gerbang dijalankan pada jalur DDL + edge (`index_ddl`, `table_edges`, `prisma_edges`), bukan
index penuh ke Postgres; alur upload → worker → index belum dicoba di Docker.

Beda dari rencana:

- Path simbol `workspace-schema/<nama>.sql`, bukan `schema/<nama>.sql`: repo bisa saja punya
  folder `schema/` sendiri, dan id simbol (`file#nama`) akan bentrok.
- File disimpan **flat** di BlobStore (`<nama>.sql`), bukan di kunci `schema/<nama>.sql`:
  `BlobStore.names()` menyembunyikan "subfolder", dan indexer dokumen sudah melewati `.sql`
  karena hanya membaca PDF/Markdown. Port tidak berubah.
- `GET /schema` hanya mengembalikan nama file. Ukuran dan waktu butuh method baru di port.
- File dibaca di `index_repo` lalu diteruskan ke `index_code` (parameter `schema`), bukan
  diambil di dalam `index_code`, supaya index tanpa bucket (CLI, tes) tetap jalan.

### W2: index ulang setelah skema berubah

- Upload atau hapus file mengantrekan index ulang semua repo di workspace (job `repo` yang
  sudah ada, satu per repo). Index ulang tanpa perubahan kode hanya membuat ringkasan dan
  embedding untuk simbol yang berubah, jadi biayanya kecil.
- `check_change` dan `find_symbol` tidak berubah.

**Hasil W2 (2026-12-12):** upload (dengan isi berbeda) dan hapus mengantrekan job `index_repo`
untuk setiap repo di workspace, dengan `trigger: "schema"` (tampil di riwayat index repo).
Repo yang job-nya masih antre dilewati, karena job itu akan membaca file baru. Repo yang job-nya
sedang berjalan tetap mendapat job baru, karena job itu mungkin sudah membaca file lama.
Upload dengan isi sama tidak mengantrekan apa pun. Kalau anggaran token harian habis, file
tetap disimpan tapi tidak ada job. `DELETE /schema/{name}` kini menjawab 200 dengan `jobs`, bukan
204. Biaya index ulang tanpa perubahan kode belum diukur di Docker.

### W3: tampilan dan sitasi

- Halaman Pipeline (atau Setup) mendapat bagian "Database schema": daftar file, tombol upload
  dan hapus.
- `read_file` membaca dari git di commit yang diindeks, jadi tidak bisa membuka
  `schema/<nama>.sql`. Pilihan: (a) `read_file` membaca path `schema/` dari BlobStore, atau
  (b) agent cukup memakai body simbol dari `find_symbol` (sudah berisi `CREATE TABLE`), dan
  `read_file` menjawab "uploaded schema file; use find_symbol". Usulan: (b) dulu.
- Docs: `docs/guides/repositories.md` (bagian SQL tables) dan referensi HTTP API.

**Hasil W3 (2026-12-12):** bagian "Database schema" di bawah daftar sumber di halaman Pipeline
(komponen `SchemaFiles`): daftar file dan hapus untuk maintainer, hapus dengan konfirmasi karena
mengindex ulang semua repo, dan job yang diantrekan langsung tampil di daftar repo. Upload ada di
drawer *Add source*, tab *Schema (.sql)* (owner 2026-12-12, setelah melihat versi pertama dengan
tombol upload di bagian itu: orang mencari upload di Add source). Viewer hanya melihat daftar. `read_file` pada `workspace-schema/...` yang tidak ada di Git
menjawab "an uploaded schema file, not in the repository; use find_symbol". Tampilan belum dicek
di browser; tes komponen (vitest) lulus.

## Keputusan owner (diputuskan 2026-12-12)

1. **Nama tabel sama di file upload dan di repo.** Diputuskan: digabung. keduanya dibaca, dan tabel dengan
   nama sama digabung dalam satu urutan (file repo dulu, lalu file upload), seperti dua file
   migrasi. Alternatif: file upload menggantikan file `.sql` repo sepenuhnya.
2. **Index ulang otomatis setelah upload (W2).** Diputuskan: ya, otomatis. Alternatif: tombol manual.
3. **Role untuk upload.** Diputuskan: maintainer.
4. **Sitasi file upload (W3).** Diputuskan: (b) dulu.

## Di luar cakupan

- Mengambil skema langsung dari database hidup (koneksi DB). Itu butuh kredensial dan jaringan
  ke database pengguna.
- `schema.prisma` atau entity TypeORM sebagai sumber tabel (sisa S4).
- Satu simbol tabel bersama lintas repo.
