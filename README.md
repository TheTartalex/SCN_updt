# SCN

**Free, open-source scanning app for photo archives, film and documents.**
Put the prints on the glass, press **SCAN ALL**: SCN finds every photo, scans it, straightens it and cuts it out along the real edge of the paper — deckled, torn, rounded or white-bordered. It converts colour and black-and-white negatives and slides with colour that stays consistent across the roll, cleans dust, restores faded prints, matches every back to its front and turns written pages into clean PDFs.

Windows 10/11 · macOS 14+ (Apple Silicon and Intel) · Linux — English, Italiano, Français, Español, Deutsch.
Made by Critical Hit Club · GPL-3.0-or-later · **[Download the latest release](../../releases/latest)**

> **SCN is just getting started.** This is the first public release and we are completely open to improving it and turning it into a more complete piece of software. Tell us what doesn't work, what's missing and which scanner you use: every report, issue and idea is read, and SCN is updated regularly.

---

## Contents

- [Why SCN](#why-scn)
- [Download and install](#download-and-install)
- [Quick start](#quick-start)
- [What it does](#what-it-does)
  - [Prints: detection and cutting](#prints-detection-and-cutting)
  - [Fronts and backs](#fronts-and-backs)
  - [Cut lab](#cut-lab)
  - [Film: negatives and slides](#film-negatives-and-slides)
  - [Restoration](#restoration)
  - [Expert mode](#expert-mode)
  - [Documents and PDF](#documents-and-pdf)
  - [Reading (text recognition)](#reading-text-recognition)
  - [People](#people)
  - [Colour management](#colour-management)
  - [Inbox folder, other scanners and cameras](#inbox-folder-other-scanners-and-cameras)
- [Supported scanners](#supported-scanners)
- [Files and archive layout](#files-and-archive-layout)
- [Privacy and network](#privacy-and-network)
- [What SCN changes on Windows](#what-scn-changes-on-windows)
- [Architecture](#architecture)
- [Running from source](#running-from-source)
- [Building the packages](#building-the-packages)
- [Updating](#updating)
- [Problems and reports](#problems-and-reports)
- [License and credits](#license-and-credits)

---

## Why SCN

Scanning a family archive with the software that comes with a flatbed means one crop at a time, one dialog at a time. SCN was built for the opposite: a box of old prints, a few film strips, a pile of letters — and an afternoon. The scanner does one preview, SCN does the rest:

- **many prints per pass**, each found, straightened and cut out on its own;
- **real edges**, not rectangles: deckled borders, torn corners, round and oval prints, Polaroid-style frames, card mounts;
- **film without guesswork**: frame detection on the holder, density-based inversion measured on the whole roll;
- **no lost originals**: every raw scan is kept untouched; cuts, colour and restoration are always redone from it;
- **one window, no setup**: drivers, Python and models ship inside the package.

Everything runs on your computer. Nothing is uploaded.

---

## Download and install

Go to **[Releases](../../releases/latest)** and download the zip for your system.

| File | System | Size |
|---|---|---|
| `SCN_<version>_win64_setup.exe` | Windows installer, everything inside, no internet needed | ~250 MB |
| `SCN_<version>_win64_light_setup.exe` | Windows installer, downloads what is missing | ~4 MB |
| `SCN_<version>_win64.zip` | Windows, no installer | ~250 MB |
| `SCN_<version>_mac.zip` | macOS 14 or newer, Apple Silicon and Intel | ~370 MB |
| `SCN_<version>_linux.zip` | Linux | ~2 MB (downloads its runtime on first start) |
| `SCN_sorgenti_SANE_1.4.0.zip` | Source code of the SANE drivers shipped in the Windows package (GPL) | ~300 MB |

### Windows

Windows 10 64-bit version 1809 or newer, or Windows 11. On ARM computers: Windows 11 (SCN runs in x64 emulation, llama.cpp runs natively).

**With the installer**: double-click it. SCN goes into *Program Files*, with a shortcut and an entry in *Settings → Apps*. If SCN is open, it asks to close it and opens it again at the end. The light one uses the 64-bit Python 3.12, 3.13 or 3.14 already on the computer, or downloads one; every file is checked against its SHA-256. Uninstalling removes the program and undoes what it changed in the registry and in the firewall; photos stay where they are.

**With the zip**:

1. Unzip the **whole** archive into a folder you can write to (for example `Desktop\SCN`). Do not run it from inside the zip.
2. Double-click **SCN** (the red icon, `SCN.exe`). If Windows shows *"Windows protected your PC"*: **More info → Run anyway** (SCN is not code-signed yet).
3. The first start puts an SCN shortcut on your desktop.

Python, OpenCV, the SANE drivers, the TWAIN helper and the models are already inside the folder — nothing to install.

### macOS

1. Double-click the zip. You get a folder with **Install SCN**, a short video showing every step, and a README.
2. Double-click **Install SCN**. macOS stops it the first time (SCN is not notarized yet): press **Done**, then **System Settings → Privacy & Security → Open Anyway**.
3. *Install SCN* copies SCN into Applications and opens it. From then on, open SCN from Applications.
4. On first start SCN asks where to keep your scans (Desktop, Documents, Pictures, Downloads or another folder) and creates the `SCANS` folder there.

The app bundles its own Python runtimes for arm64 and x86-64 and downloads nothing at start.

### Linux

```sh
unzip SCN_<version>_linux.zip && cd SCN
sh SCN.sh
```

The first start prepares a private Python runtime (python-build-standalone 3.13 if no Python 3.12 or 3.13 is installed) and the packages from PyPI, at fixed versions — it needs internet and a few minutes. USB scanners need SANE (`sudo apt install sane-utils` or your distribution's equivalent). SCN opens in your web browser.

---

## Quick start

1. **Turn on the scanner**, put the photos on the glass with some space between them, close the lid.
2. **SCAN ALL.** The line above the button says what will happen (*preview → detect → scan*, *preview → frames → 3200 dpi*, *inbox empty → detect → crop*…). SCN previews, finds each item, scans it at the chosen resolution and cuts it out. Before scanning you can drag the corners and sides of any box on the preview.
3. **Backs:** set *side* to **BACK** (or leave **AUTO**), turn the same prints over and press SCAN ALL again. Each back is matched to its front.
4. **Film:** choose the source (or AUTO), put the holder on the glass, press **PREVIEW ONLY** to see the frames, then **SCAN ALL**.
5. **Documents:** switch the top tab to **DOCUMENTS**, scan the pages (glass or feeder), then **MAKE PDF**.
6. **Not happy with a cut?** Press **CUT LAB** on the photo's card.

---

## What it does

### Prints: detection and cutting

The cutting engine (`engine.py`, ~8,300 lines) works on the uncut scan and is deterministic: the same raw scan always gives the same cut, pixel for pixel.

- **Detection on the preview.** One low-resolution pass of the whole glass; SCN separates each print from the scanner bed by colour, texture and edge evidence, and proposes one box per item. Boxes can be moved, resized, added or deleted by hand before the real scan.
- **One high-resolution scan per item** (or the whole glass, depending on the scanner). The resolution follows the scanner: when the driver declares its real steps (eSCL, WSD, SANE, most WIA) only those are offered, and the maximum is the scanner's real one (film up to 6400 dpi).
- **Straightening** from the paper edges, then **cutting along the real outline**. Shape families:
  - *straight* rectangles, *white border* prints (keeps the border), *deckled* edges (keeps every tooth), *follow edge* for any irregular outline, *polygon* for cut-down prints, *instant* (Polaroid-type frames), *card mount* (cabinet cards, CDVs), *torn pieces* (each fragment kept), and *by hand*.
  - Round and oval prints are cut on their real shape; PNG files keep transparency outside the paper.
- **Never worse than the scan.** The engine is tuned to keep paper rather than lose it: when the paper is as white as the scanner lid, SCN prefers a safe margin to eating into the border.
- **Depth and passes** for prints: 24-bit or 48-bit, and 1, 2 or 4 passes (the scanner reads the photo several times and SCN averages them: smoother shadows and skies).
- **Parallel cutting.** `cutworker.py` runs the cutter in as many separate processes as the machine allows, so the photos of one pass are cut at the same time. The protocol is length-prefixed pickle messages over stdin/stdout.
- **Recut.** Every cut can be redone from the untouched raw scan (`uncut`), with different settings, at any time.
- **Outline SVG** (optional): the outline of each cut photo saved as a vector file, for printing, laser cutting or layout.
- **Orientation.** An image classifier (PP-ResNet50, OpenCV Zoo) proposes the right way up for each photo; your rotations are remembered as corrections.

### Fronts and backs

- *side* = FRONT, BACK or AUTO. Each back is matched to its front by comparing the outline of the paper, mirrored, to a tenth of a millimetre; uncertain matches are flagged (`_back_TO_CHECK`) and can be picked by hand in a side-by-side chooser.
- A back is saved with the name of its front plus `_back`, so the two always travel together.
- Backs get their own processing: lighter paper, darker writing, pen and stamp colours kept.

### Cut lab

A full-screen editor for a single photo, working on its raw scan:

- **Shape** (the families above), **edge** controls — *detail* (every tooth ↔ smooth), *offset* (tighter ↔ looser, in mm) and *detection* (only sharp edges ↔ faint edges too) — per-side offsets in mm with **find edge**, and per-corner choices.
- Tools: **frame** (drag sides, corners, the middle; rotate with the round handle), **side** (lock one side on a straight edge of the scan), **corner**, **add**, **erase**, **snap**, **zone** (tell SCN what is inside a box), **pick** (sample the paper or the background), **smooth**, **level** (draw a line that should be horizontal or vertical: the photo is straightened to it).
- Views: raw scan + cut, result, before/after, edge map, zoom. Undo/redo. **Next weak spot** jumps to the part of the outline the engine is least sure about. **Apply** recuts from the raw scan.

### Film: negatives and slides

Film is handled by `film.py` and scanned through the scanner's transparency unit (lid light).

- **Formats.** 35 mm: 24×36, half frame, panoramic. 120: 6×4.5, 6×6, 6×7, 6×8, 6×9, 6×12, 6×17. **Custom** frame length from 12 to 250 mm for anything else. AUTO detects the format from the holder.
- **Frame detection** on a quick preview of the holder: frames, gaps and rebates are found from density profiles; frames can be added, straightened, re-detected, snapped, deleted, with undo/redo.
- **Colour negatives — density inversion.** The orange mask is measured on the film base (the clear rebate between frames), then each channel is converted to density and normalised with **roll statistics**: black and white points per channel measured across all the good frames of the roll, so every frame of a roll shares the same colour. Frames that are under- or over-exposed, fogged or flat do not vote on the roll's light and colour; a frame much warmer than the rest (tungsten light) is corrected more. Tone can be set **per frame** or for the **whole roll**.
- **Black and white negatives and slides** are handled separately (b/w keeps its neutral tone; slides are not inverted).
- **Image controls**: exposure (−2…+2 stops), contrast, temp, tint (green ↔ magenta), sharpen. Double-click resets.
- **Depth and passes**: 24-bit or 48-bit (16 bits per channel) scans; 1 or 2 passes (aligned and averaged: less noise in dense shadows, useful for slides and very dark negatives).
- **Dust cleaning with infrared** where the scanner has an IR channel: the IR image is aligned to the red channel, defects are rebuilt from their surroundings and grain is put back over the repair. IR is never used on silver black-and-white film (it is opaque to IR).
- **Output**: a 16-bit TIFF and a JPEG per frame, plus, optionally, the **raw negative** (linear, uninverted) for your own conversion.
- **Continue a roll**: a new holder can be added to the roll of the previous one, so its statistics keep growing.
- **Epson lid light without Epson Scan**: on scanners whose full driver exists only as 32-bit TWAIN (e.g. Perfection V600), a small 32-bit helper (`twain_bridge.py`) switches on the transparency unit and scans the film zones directly.

### Restoration

Optional, per print (`restore.py`). Always applied to a **copy**: the scanned original is never modified, and a **before/after** view (*before*, *after*, *compare* with a sliding split) shows the difference.

- **Dust and scratches**: only small specks and thin lines that stand out from their surroundings much more than the photo's grain are rebuilt; faces are detected (YuNet) and protected — eyes, teeth and highlights are never touched.
- **Faded colours**: per-channel levels (the cyan that fades first leaves prints red/magenta), a little saturation back. Black-and-white and sepia prints keep their tone.
- The restore panel exposes every parameter, with reset per group.

### Expert mode

On by default; turn it off in **SETTINGS → way of working → expert mode**. Every photo and film frame has the red button with the star; it opens the before/after panel with more sections (`esperto.py`). All the maths is 16-bit, and the original is never modified.

- **Levels**, all channels or R, G, B: black point, gamma, white point, output range; eyedroppers for black, grey and white; automatic, with or without colour correction; a view of what is clipped.
- **Curves** per channel: up to 16 points, monotone between points.
- **Noise and sharpness**: luma and colour noise, unsharp mask with radius and threshold, a 1:1 detail view. **Clean with AI** runs the [SCUNet](https://github.com/cszn/SCUNet) network on the computer: a 77 MB model, downloaded on request; it takes minutes, shows the time left and can be stopped.
- **Photos**: red eyes (found on faces, or by a click), halftone dots of printed pictures.
- **Text**: evens out the paper, darkens faded ink.
- **Film**: each frame keeps the exposure, contrast, temperature, tint and sharpening it was scanned with. The panel shows those values and changes them without a new scan, because the conversion after the roll measurements is one curve per channel and can be redone. With *linked* on, applying also sets the film controls for the next frames; the panel can also take the values the controls have now. What was already pure white or black stays so. Frames scanned before 5.33 start from zero.

### Documents and PDF

The DOCUMENTS tab treats written pages as pages, not photographs (`documenti.py`, `pdfout.py`):

- from the glass or from the **feeder** (WIA feeders on Windows and network scanners over eSCL / WSD, single- or double-sided);
- **deskew** from the text lines, **blank page** detection (the empty back of a one-sided sheet), **clean paper** (yellowed background, shadows and folds go white, ink stays — colour, grey or black and white), **punch-hole removal** along the margins, small slips (receipts, tickets) cropped to their content;
- **MAKE PDF**: A4 portrait pages (landscape only for originals that would not fit at their real size), each original at its **true size**, centred; full-page documents fill the page. The writer streams one page at a time, so even a whole archive does not fill the memory.

### Reading (text recognition)

**READING** reads the text on documents and on the photos in the archive, entirely on your computer, and writes it into `catalog.csv` so the archive becomes searchable in any spreadsheet.

- **Standard reader**: PP-OCRv6 through RapidOCR on ONNX Runtime (~30 MB of models) — stamps, printed text, photo studios, cities, paper brands, dates. 1–3 seconds per page.
- **Optional readers** for difficult handwriting, downloaded only if you choose one, run locally with [llama.cpp](https://github.com/ggml-org/llama.cpp) (Vulkan on any GPU brand, CPU fallback): **ITA-OCR** (~1.2 GB, Italian), **German HW** (LightOnOCR, ~1.5 GB, historic German handwriting), **PaddleOCR-VL** (~2 GB, multilingual), **olmOCR 2** (~6 GB), **Qwen3.5 9B** (~6.5 GB, also extracts dates, places and names).

### People

**PEOPLE** groups the faces found in your finished photos so you can sort the archive by person (`volti.py`). Two small OpenCV Zoo networks run inside OpenCV, no GPU needed: **YuNet** finds faces and landmarks, **SFace** computes a face embedding; similar embeddings are clustered into *proposals*. You give the names, merge and split groups. SCN never names anyone by itself and never searches outside your archive.

### Colour management

- Output colour space **sRGB** or **Adobe RGB**, with the ICC profile embedded in every file (`colour.py`).
- **IT8 calibration**: scan an IT8 target (reflective on the glass, or the slide target as SLIDE), pick the reference file that came with it; SCN finds the patches by itself, fits a 3×3 correction matrix (white stays white) and shows ΔE before and after. Calibration is stored per medium (prints, slides).
- File formats: **PNG** (default, transparency for shaped photos), **TIFF**, **JPEG**, **JPEG XL** (when available); 24-bit or 48-bit.

### Inbox folder, other scanners and cameras

- **Inbox** (`SCANS/inbox`): anything saved there — by another scanner program, a phone, a network folder — is picked up as soon as its size is stable, then detected and cut like a scan from the glass. Prints get a resolution guessed from an A4 glass; film goes through the film pipeline.
- **Camera RAW** files (DNG, CR2, CR3, NEF, ARW, ORF, RW2, RAF, PEF, SRW) are read with rawpy/LibRaw.
- **Camera scanning** (prints and documents): point your camera's tethering app (EOS Utility, NX Tether, Imaging Edge, X Acquire, Lumix Tether, digiCamControl…) at the inbox folder and each shot appears in SCN as it is taken. Film photographed with a camera is not supported yet: film goes through the scanner's transparency unit.

---

## Supported scanners

SCN talks to scanners through several back-ends and picks the best one automatically. The **SCANNER** window lists what it finds, shows status, real optical limits and lets you choose.

| Back-end | Systems | Notes |
|---|---|---|
| **WIA** | Windows | Native Windows Image Acquisition; flatbed and feeder; full error decoding and automatic recovery of the scanner service. |
| **TWAIN 64-bit** | Windows | Through `scanengine` (MIT). |
| **TWAIN 32-bit helper** | Windows | `twain_bridge.py` in a bundled 32-bit Python with pytwain, run as a separate process; used for drivers that only exist as 32-bit TWAIN (e.g. Epson Scan for the Perfection V600) — lid light, film zones, 16-bit. |
| **SANE** | Windows, macOS, Linux | Over 2,000 scanner models by name. On Windows SCN ships the MSYS2 build of SANE 1.4 (~60 back-ends: epson2, coolscan2/3, genesys, gt68xx, plustek…), which revives many scanners that no longer have a Windows 10/11 driver (Nikon Coolscan, older Epson Perfection, Canon LiDE, Plustek OpticFilm…); USB scanners need Microsoft's generic WinUSB driver, and SCN explains how to assign it in Device Manager. On Linux and macOS SCN uses the system SANE (`sane-utils` / `brew install sane-backends`). |
| **eSCL / AirScan (Mopria)** | all | Driverless network scanning for most multifunction printers of the last decade (HP, Canon, Epson, Brother, Kyocera, Xerox, Ricoh…), found by Bonjour/mDNS (`_uscan._tcp`); also over USB with pyusb + libusb. Glass and document feeder; 48-bit prints when the scanner offers RGB48; also through private networks such as Tailscale. |
| **WSD, IPP Scan** | Windows | Network scanners that speak a public protocol, through `scanengine`. |
| **Image Capture (ICA)** | macOS | Through ImageCaptureCore. |
| **Shared scanner** | all | A scanner plugged into another computer, through the SCN that runs there: see [Sharing a scanner](#sharing-a-scanner). |
| **Inbox folder** | all | Any device or program that can save a file. |

Developed and tested daily on the **Epson Perfection V600**, tested on the **Epson Perfection V850** and, by the beta testers, on office multifunction printers over the network and on Linux. A *speed* profile is measured per scanner so progress estimates match the hardware.

### Sharing a scanner

One scanner on one computer, used by several SCN on the same network, whatever their system (`condivisione.py`).

1. On the computer with the scanner: **SCANNER → shared scanner → SHARE THIS SCANNER**, then **NEW PAIRING CODE**. SCN must stay open there.
2. On the other computer: **FIND** (or type the address), type the code, **PAIR**. The scanner is now in the list like any other.

The pass is made by the SCN that has the scanner, with its own driver, and the finished image is sent over: no USB driver to install and no raw USB over the network. Glass, document feeder and 48-bit prints; one pass at a time, the others wait in a queue. Film is still scanned from the computer with the scanner.

Security: off until you turn it on; local network and Tailscale-like addresses only; a code works once and for 10 minutes, then each computer has its own random 256-bit key that you can **REMOVE**; everything runs in TLS 1.2 with a pre-shared key (ECDHE-PSK, ChaCha20-Poly1305). It works with the Python inside every package (3.12 on Windows, 3.13 on Mac and Linux). Ports: TCP 8790, UDP 8791 (search). The main page of SCN stays closed inside the computer.

**With LAN USB and other USB/IP programs** (`vicini.py`): if [LAN USB](https://github.com/TheTartalex/USB_SHARE_ON_LAN) shares the same scanner, SCN asks it for the scanner, waits for its turn and gives it back when it has finished. If the scanner is lent through USB/IP (LAN USB, usbipd-win, Linux usbip), SCN says to whom. A scanner that arrives through USB/IP is used like one plugged in here.

---

## Files and archive layout

New archives use English names; archives made with earlier versions (`SCANSIONI`, `pronte`, `grezze`…) keep their names and keep working (`layout.py`).

```
SCANS/
  cut/          finished photos, fronts and backs (a back = its front's name + _back)
  uncut/        every scan exactly as it came from the scanner: no colour, no dust removal, not cut
  documents/    document pages
  inbox/        files from other programs, cameras, phones
  export/       copies exported as TIFF / JPEG and PDFs (appears when used)
  log.csv       one line per scan
  catalog.csv   what is written on the photos (and catalog_backs.csv for the backs)
  .scn/         thumbnails, faces and names, cut settings, unrestored copies — keep it with the archive
```

- Windows and Linux: `SCANS` is next to the program. macOS: in the folder chosen on first start. The archive folder can be moved from **FOLDER → archive → CHOOSE FOLDER**.
- `log.txt` (program folder) is the technical log.

---

## Privacy and network

Your photos, scans, faces and text are **never uploaded**. SCN works offline and sends **no statistics**. It goes online only in these cases:

- **New versions**: at start SCN asks GitHub once (`api.github.com/repos/criticalhitclub/SCN/releases/latest`) which is the latest release and shows a notice if there is a newer one. Nothing about you or your photos is sent; **DOWNLOAD** opens the zip in your browser. The new version is downloaded from the same release and installed when you close SCN (see [Updating](#updating)); with **SETTINGS → updates → MANUAL** SCN only shows the notice. Turn the check off in **SETTINGS → updates → OFF**.
- **Linux** (and Mac when SCN.sh is run by hand), first start: Python 3.13 from python-build-standalone (~25 MB) if needed, and numpy, opencv-python-headless, Pillow, onnxruntime from PyPI (optional pyusb, rawpy).
- **Photo orientation model** (~100 MB, OpenCV Zoo on GitHub): inside the Windows and Mac packages; downloaded in the background on Linux.
- **Reading** engine (rapidocr, onnxruntime) from PyPI if missing; **optional readers**: llama.cpp from GitHub and the chosen model from Hugging Face (1–7 GB), only when you choose one.
- **Clean with AI** (expert mode): the SCUNet model (77 MB) from Hugging Face, only when you ask for it.
- **Light Windows installer**: Python (if missing) from GitHub and the libraries from PyPI, during installation.
- **People**, first use: two face models (~39 MB) from Hugging Face.
- **Windows**: the 32-bit Python and pytwain for the TWAIN helper, and the SANE drivers from the MSYS2 mirror, only if their folders are missing.
- **REPORT**: only when you press it (see below).

Programs and models are fetched at fixed versions and checked against the size and SHA-256 written in `verifica.py` (SANE packages against the MSYS2 index): an interrupted or different file is discarded, never used.
- Network scanners (eSCL, WSD) and shared scanners are searched on the **local** network only.
- **LAN USB**: SCN asks for the scanner on `127.0.0.1:7340`, inside the computer.

---

## What SCN changes on Windows

- **First start**: turns off *USB selective suspend* in the active power plan (`powercfg`, no admin rights), so Windows does not cut power to the scanner's USB port.
- **ALWAYS ON** (SCANNER window, only if you press it; Windows asks for admin rights once): sets the scanner service (`stisvc`) to start automatically and restart after a crash, disables USB selective suspend, turns off power saving for the scanner and its USB port and for USB hubs. What was changed is listed in `sempre_attivo.txt`; there is no automatic undo (Services, Power Options, Device Manager).
- If the scanner stops answering, SCN may restart the Windows scanner service (and the Epson service); if that needs admin rights, Windows asks first.
- While scanning, SCN keeps the computer awake (all systems), until the scan ends.

On macOS and Linux SCN changes no system setting.

---

## Architecture

```
window.py ──(pywebview: WebView2 on Windows, WKWebView on macOS)──┐
                                                                   ▼
                     ui.html  ◄── HTTP + Server-Sent Events ──►  server.py  (127.0.0.1:8765)
                     single page, no framework                   │
                                                                 ├─ core.py        archive, scan jobs, settings, inbox watcher
                                                                 ├─ scanners.py    back-end selection (WIA, TWAIN, SANE, eSCL, WSD, ICA)
                                                                 │    ├─ scan_proc.py      one scanner pass in its own process
                                                                 │    ├─ twain_bridge.py   32-bit TWAIN helper (py32)
                                                                 │    ├─ sane.py, escl.py, scanengine_lite.py, scandrivers_pubblici.py, condivisione.py, vicini.py
                                                                 ├─ engine.py      detection, straightening, cutting   ◄── cutworker.py ×N
                                                                 ├─ film.py        frames, density inversion, roll statistics
                                                                 ├─ restore.py     dust, scratches, fading; esperto.py  expert mode
                                                                 ├─ documenti.py   pages; pdfout.py  PDF writer
                                                                 ├─ colour.py      ICC output, IT8 calibration
                                                                 ├─ ocr.py, deep.py  reading; volti.py  people
                                                                 └─ layout.py      archive names
```

- **Process model.** `window.py` opens the native window in about a second and shows a splash while `server.py` (the engine) starts as a separate process; the window switches to the app as soon as the engine answers. Scanner passes (`scan_proc.py`), the TWAIN helper and the cutters run in their own processes so they can be stopped, and a stuck driver never freezes the interface. If no native web view is available, SCN opens in the default browser.
- **Stack.** Python 3.13, NumPy, OpenCV, Pillow, ONNX Runtime; the interface is one self-contained HTML file (`ui.html`) with runtime translation (`lingue/*.json`, 5 languages) and CSS themes (`temi/`). Light or dark follows the system at every start.
- **Robustness.** Watchdog and health checks on the scanner, automatic retry and recovery of WIA errors, a crash marker that offers a report on the next start, queued reports when offline.

---

## Running from source

```sh
git clone https://github.com/criticalhitclub/SCN.git
cd SCN
python3 -m venv .venv && . .venv/bin/activate      # Python 3.12 or 3.13
pip install -r requirements.txt                    # numpy, opencv-python-headless, Pillow, onnxruntime
pip install rawpy==0.28.0 pywebview==6.2.1         # optional: camera RAW, native window
python server.py                                   # or: python window.py   (native window)
```

Then open `http://127.0.0.1:8765/` if the browser does not open by itself. On Linux and macOS `sh SCN.sh` does all of this for you. Scanner access needs the relevant system pieces (SANE on Linux; on Windows WIA works out of the box, TWAIN 32-bit needs the `py32` helper runtime that the Windows package ships).

---

## Building the packages

`crea_pacchetto.py` builds the three release zips from a working copy:

```sh
python3 crea_pacchetto.py --unix                                  # Linux zip
python3 crea_pacchetto.py --riusa <previous win zip> --tempo 140   # Windows zip (reuses unchanged, already-compressed files)
python3 crea_pacchetto.py --mac --riusa <previous mac app zip>     # macOS zip (signed SCN.app inside "Install SCN")
```

`crea_installer.py <win zip>` makes the two Windows installers from the zip (needs NSIS, also on Linux), and `SHA256SUMS.txt`; `strumenti/librerie_windows.py` refreshes the library list of the light one.

Packages never contain the builder's archive, logs or personal corrections. `strumenti/prepara_mac_runtime.py` prepares the embedded Python runtimes for the Mac app.

---

## Updating

SCN tells you when a new release is out (see [Privacy and network](#privacy-and-network)).

**By itself** (`aggiorna.py`), the default (**SETTINGS → updates → AUTOMATIC**). SCN downloads the zip in the background, checks its SHA-256 (the one GitHub shows next to the file, or a `SHA256SUMS.txt` in the release), and installs it when you close SCN, or at once with **RESTART AND UPDATE**; never during a scan. Only the changed files are replaced; if the new version does not load, the previous one is put back. A release without a SHA-256 is never installed by itself. A version that did not install (for example because Windows was not given the permission) is not tried again by itself. The checksum stops a damaged file, not a stolen GitHub account.

To try it without publishing: `strumenti/prova_aggiornamento.py` makes a fake newer release on this computer and opens SCN with it.

**By hand** (choose it in **SETTINGS → updates**):

- **Windows / Linux**: close SCN, unzip the new version **over the old one** and replace the files when asked. Your `SCANS` folder is not in the zip and is never touched.
- **macOS**: run the new **Install SCN**; it replaces the app in Applications. Your archive stays in the folder you chose.

---

## Problems and reports

- In SCN press **REPORT** (or LOG → *report a problem*). It builds a technical report — log, settings, scanner model, system information, **no photos**; your account name and computer name are removed from every file — and sends it to the SCN team, or, if no report address is configured in your copy, saves it as `SCN_report_<date>.zip` next to the archive so you can send it by hand. Reports made offline are queued and sent at the next start.
- **Windows**, if SCN does not open: run `programma\DIAGNOSI.bat` and send the `diagnosi.txt` it creates. `CHIUDI_SCN.bat` closes every running copy of SCN.
- **macOS**: send `install.log`, `avvio.log` and `log.txt` from the SCN folder in your home folder.
- **Linux**: send `programma/log.txt`.

Bug reports and ideas are also welcome as [GitHub issues](../../issues). We are fully open to suggestions: requests for new scanners, features and fixes are what shapes the next versions.

---

## License and credits

SCN is free software: you can redistribute it and/or modify it under the terms of the **GNU General Public License, version 3 or later** — see [`LICENSE`](LICENSE). Copyright © 2026 Critical Hit Club.

SCN stands on the work of many people:

- **filmscan** by TheTartalex (MIT) — ideas and thresholds for roll colour classes and infrared dust cleaning.
- **scanengine** (`scanengine_lite.py`, `scandrivers_pubblici.py`, MIT) — WIA, TWAIN, eSCL/AirScan and WSD acquisition.
- **SANE** and **MSYS2** — the scanner drivers shipped for Windows (GPL with the SANE exception). Their complete source code is published next to every release as `SCN_sorgenti_SANE_1.4.0.zip`.
- **Python**, **NumPy**, **OpenCV**, **Pillow**, **ONNX Runtime**, **RapidOCR / PaddleOCR**, **rawpy / LibRaw**, **pywebview**, **zeroconf** and the other packages in [`THIRD_PARTY_LICENSES.txt`](THIRD_PARTY_LICENSES.txt).
- **OpenCV Zoo** models: YuNet (Shiqi Yu), SFace, PP-ResNet50 (PaddlePaddle).
- Optional readers, downloaded on request: llama.cpp (ggml), Qwen3.5, ITA-OCR, olmOCR 2, LightOnOCR (Historic German Handwriting), PaddleOCR-VL.
- Fonts: **Inter** (SIL OFL 1.1), **Yellowtail** by Astigmatic (Apache 2.0).
- **pytwain** (GPL-2.0), used only by the separate 32-bit TWAIN helper process.

Full list with licences and copyright lines: [`CREDITS.txt`](CREDITS.txt), [`THIRD_PARTY_LICENSES.txt`](THIRD_PARTY_LICENSES.txt) and the `licenze/` folder. The full manual and change log, in Italian, is [`LEGGIMI.txt`](LEGGIMI.txt).

Epson, Perfection, Nikon, Coolscan, Canon, Plustek and the other names mentioned are trademarks of their owners; SCN is an independent project, not affiliated with them.
