# TraceMap CYBER

TraceMap CYBER memvisualisasikan koneksi jaringan keluar pada peta dunia melalui antarmuka Tkinter. Aplikasi menyediakan daftar koneksi dan alamat IP, pencarian/filter, tampilan tema, serta penyimpanan log CSV. Kode proyek: **919**.

## Tampilan

Contoh tampilan peta dunia dari Termux:X11.

![TraceMap CYBER menampilkan peta trafik dunia di Termux:X11](assets/tracemap-world-map.jpg)

Tampilan panel daftar IP dan peta:

![Panel daftar IP dan peta trafik TraceMap CYBER](assets/tracemap-ip-panel.jpg)

## Fitur dan sumber data

- `auto` (default): mencoba `psutil`, lalu `/proc/net` di Linux.
- `psutil`: koneksi TCP yang terlihat oleh sistem operasi, termasuk nama proses jika tersedia.
- `proc`: membaca `/proc/net` di Linux.
- `adb`: membaca tabel koneksi perangkat Android yang sudah terhubung melalui ADB.
- `rethink`: memuat koneksi dari berkas ekspor/log RethinkDNS (CSV, JSON, TXT, atau ZIP).
- Geolokasi dapat menggunakan layanan online secara default atau basis data MaxMind lokal dengan `--mmdb`.

Koneksi ke IP lokal/privat disembunyikan secara default. Lihat bagian [Privasi dan jaringan](#privasi-dan-jaringan) sebelum menjalankan aplikasi.

## Kemungkinan pengembangan

- [ ] **Dukungan berbagai bahasa** — gagasan untuk menerjemahkan antarmuka aplikasi ke bahasa dari berbagai negara agar lebih mudah dipahami. Cara pengelolaannya, termasuk kemungkinan menggunakan berkas terjemahan terpisah, masih dalam tahap eksplorasi. Rencana ini belum dipastikan dan belum tentu akan dibuat.

## Linux

Unduh source proyek dari terminal:

```bash
git clone https://github.com/azzamsyarif919-cyber/tracemap-cyber.git
cd tracemap-cyber
```

Setelah itu pasang paket sistem untuk distro Anda, lalu buat virtual environment dan pasang dependensi Python seperti dijelaskan di tiap bagian.

### Debian dan Ubuntu

Pasang Python 3, Tkinter, Git, dan dukungan virtual environment:

```bash
sudo apt update
sudo apt install git python3 python3-tk python3-venv
```

Debian/Ubuntu bisa menandai Python sistem sebagai *externally managed*. Karena itu, pasang pustaka Python di virtual environment, bukan dengan `sudo pip`:

```bash
cd tracemap-cyber
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python tracemap_cyber.py
```

### Fedora

```bash
sudo dnf install git python3 python3-tkinter
cd tracemap-cyber
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python tracemap_cyber.py
```

### Arch Linux

```bash
sudo pacman -S git python tk
cd tracemap-cyber
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python tracemap_cyber.py
```

Desktop Linux harus memiliki sesi grafis X11 atau Wayland. Di sesi headless, aplikasi GUI tidak dapat dibuka kecuali menggunakan server display seperti X forwarding.

### openSUSE

```bash
sudo zypper install git python3 python3-tk
cd tracemap-cyber
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python tracemap_cyber.py
```

### Tkinter tidak tersedia

Tkinter merupakan binding Python untuk Tcl/Tk dan dipasang melalui paket sistem operasi di atas; biasanya tidak dipasang menggunakan `pip`. Jika Python berasal dari instalasi khusus, pastikan instalasi tersebut menyertakan Tk/Tcl.

## Windows

1. Pasang Python 3.10 atau lebih baru dari [python.org](https://www.python.org/downloads/windows/). Pada installer, aktifkan opsi **tcl/tk and IDLE**. Aktifkan juga **Python Launcher** agar perintah `py` tersedia.
2. Buka PowerShell di folder proyek dan jalankan:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python .\tracemap_cyber.py
```

Jika PowerShell menolak aktivasi karena kebijakan skrip, aktivasi tidak wajib. Jalankan pip dan aplikasi melalui Python di virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\tracemap_cyber.py
```

`psutil` diperlukan agar Windows dapat mengumpulkan koneksi proses/sistem. Mode `proc` tidak tersedia di Windows; `auto` menggunakan `psutil` jika terpasang. Pastikan Python dipasang dengan Tcl/Tk supaya `tkinter` tersedia.

## Dependensi Python

`requirements.txt` memasang `psutil`, yang direkomendasikan dan diperlukan untuk pengumpulan koneksi Windows:

```bash
python -m pip install -r requirements.txt
```

Dependensi tambahan:

- **MaxMind offline GeoIP** (opsional): `python -m pip install maxminddb`. Unduh basis data GeoLite2 City dan, jika diperlukan, GeoLite2 ASN secara terpisah dari MaxMind. Contoh:

  ```bash
  python tracemap_cyber.py --mmdb /path/GeoLite2-City.mmdb --asn-mmdb /path/GeoLite2-ASN.mmdb
  ```

- **ADB Android** (opsional): pasang Android SDK Platform-Tools dan pastikan `adb` ada di `PATH`. Aktifkan USB debugging pada perangkat milik Anda dan otorisasi komputer tersebut. Lihat contoh di bawah.

## Termux:X11 (Android)

TraceMap berjalan sebagai aplikasi desktop Tkinter melalui Termux:X11. Pasang aplikasi **Termux** dan aplikasi pendamping **Termux:X11** dari sumber resmi Termux, lalu buka Termux dan jalankan:

```bash
pkg update
pkg upgrade
pkg install x11-repo
pkg install git python python-tkinter termux-x11-nightly
git clone https://github.com/azzamsyarif919-cyber/tracemap-cyber.git
cd tracemap-cyber
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Mulai server X11, buka aplikasi Termux:X11 di Android, lalu jalankan TraceMap dari sesi Termux:

```bash
termux-x11 :0 &
export DISPLAY=:0
python tracemap_cyber.py --panel 330
```

Jika `psutil` gagal dipasang di Termux, aplikasi masih dapat dijalankan dengan `--source rethink` untuk membaca log RethinkDNS. Untuk membaca koneksi Android melalui ADB, pasang alat Android di Termux dan otorisasi perangkat:

```bash
pkg install android-tools
adb pair localhost:PORT
adb connect localhost:PORT
python tracemap_cyber.py --source adb
```

Ganti `PORT` dengan port pairing yang ditampilkan Android. Dukungan akses koneksi Android dapat berbeda menurut versi Android dan izin sistem. Jangan jalankan perintah `adb pair` contoh sebelum mengganti port dengan nilai aktual.

## Penggunaan

```bash
python tracemap_cyber.py --help
python tracemap_cyber.py
python tracemap_cyber.py --source psutil --interval 2
python tracemap_cyber.py --home "-5.14,119.41" --no-rdns
python tracemap_cyber.py --rethink koneksi.csv
python tracemap_cyber.py --log koneksi.csv
```

Opsi sumber `rethink` dapat ditulis sebagai `--rethink FILE` atau `--source rethink --rethink FILE`. Berkas log yang didukung: CSV, JSON, TXT, dan ZIP yang berisi salah satu format tersebut.

Untuk memakai Android melalui ADB, hubungkan perangkat yang Anda miliki dan setujui dialog otorisasi di perangkat:

```bash
adb devices
python tracemap_cyber.py --source adb
```

Untuk perangkat tertentu, tambahkan `--adb-serial SERIAL`. Pada Android yang memblokir `/proc/net`, ADB atau log RethinkDNS dapat menjadi alternatif. Ketersediaan koneksi tetap bergantung pada versi Android, izin, dan konfigurasi perangkat.

## Privasi dan jaringan

- Tanpa `--mmdb`, alamat IP tujuan yang terlihat aplikasi dikirim ke **ip-api.com** untuk geolokasi. Aplikasi juga meminta lokasi IP publik asal dari layanan tersebut dan mengunduh peta dunia GeoJSON saat cache peta belum tersedia.
- Reverse DNS aktif secara default dan membuat permintaan DNS untuk IP tujuan yang diamati. Gunakan `--no-rdns` untuk mematikannya.
- Untuk menghindari permintaan geolokasi online, gunakan `--mmdb` dengan basis data lokal. Peta dunia tetap diunduh saat cache belum tersedia; setelah peta tersimpan, aplikasi dapat memakai cache tersebut.
- Log CSV dan snapshot dapat berisi alamat IP, nama aplikasi/proses, host, serta informasi geolokasi. Simpan dan bagikan berkas tersebut dengan hati-hati.
- Gunakan pemantauan hanya pada komputer, perangkat, dan jaringan yang Anda miliki atau berwenang untuk pantau.

## Pemecahan masalah

- **`No module named tkinter`**: pasang paket Tkinter sistem operasi (Linux) atau instal ulang Python Windows dengan komponen Tcl/Tk.
- **`DISPLAY tidak ditemukan`**: jalankan aplikasi dalam sesi desktop Linux/Termux:X11, bukan terminal headless biasa.
- **`psutil` tidak terpasang**: aktifkan virtual environment lalu jalankan `python -m pip install -r requirements.txt`.
- **Tidak ada koneksi atau proses bernama `?`**: beberapa sistem membatasi visibilitas koneksi/proses. Coba jalankan dengan izin yang sesuai atau gunakan sumber data alternatif.
- **Geolokasi tidak tersedia**: periksa akses jaringan dan pembatasan layanan. `--mmdb` menggunakan basis data lokal yang harus diunduh secara terpisah.

## Lisensi

Proyek ini dilisensikan di bawah [MIT License](LICENSE).
