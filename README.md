# Viking JPG to Transparent PNG — Single SKU + All Products

A local/offline Gradio app using the same conservative white-background removal as the previous Keep Box / light-gray preview version (no AI model).

## Installation

Replace only your existing `app.py` with this new file. Keep your existing `.venv`, `products/`, `outputs/` folders. No new dependencies beyond the previous version.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open http://127.0.0.1:7860. If the port is occupied, close the previous app process first.

## Single SKU

Select **Single SKU**, enter `100486`, click **Find Product**, **Remove White Background**, inspect the preview, then **Save PNG to outputs**. It writes `outputs/100486.png` only after you click Save.

## All products

Select **All products** and click **Convert & Save All Products**. It scans `products/` and subfolders for `.jpg`, `.jpeg`, `.png`, `.webp`. Every source image generates a PNG in `outputs/`; files are named after their original stems (`100486.jpg` → `100486.png`). For duplicate source stems, names get `_2`, `_3` etc. An existing output with the same target name is overwritten on a rerun. Source images are never modified. The UI shows progress and a final success/error count.

**Preview background:** `#E0E0E0` applies to the single-SKU preview only. Files on disk keep transparency (RGBA).

**Limitations:** This color-based algorithm removes light, neutral regions that connect to the image border; it deliberately preserves black gift boxes and product details. It may leave shadows/gray backgrounds or light halos and cannot perfectly separate white products from identical white backgrounds. Check batch results before using them in designs.
