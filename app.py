"""Viking local JPG -> transparent PNG converter; single SKU and batch modes.

White-background removal is intentionally conservative: it keeps colored/dark
product packaging, and makes only border-connected near-white pixels transparent.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re

import cv2
import gradio as gr
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
PRODUCTS = ROOT / "products"
OUTPUTS = ROOT / "outputs"
PRODUCTS.mkdir(exist_ok=True)
OUTPUTS.mkdir(exist_ok=True)
SUPPORTED = {".jpg", ".jpeg", ".png", ".webp"}


def product_paths() -> list[Path]:
    """Find images recursively in products, never in outputs."""
    return sorted(
        (p for p in PRODUCTS.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED),
        key=lambda p: p.relative_to(PRODUCTS).as_posix().casefold(),
    )


def find_images(sku: str) -> list[str]:
    sku = (sku or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sku):
        return []
    code = sku.casefold()
    matches = []
    for path in product_paths():
        stem = path.stem.casefold()
        if stem == code or stem.startswith(code + "_") or stem.startswith(code + "-"):
            matches.append(path.relative_to(PRODUCTS).as_posix())
    return sorted(matches, key=lambda x: (Path(x).stem.casefold() != code, x.casefold()))


def checked_path(relative: str | None) -> Path:
    if not relative:
        raise ValueError("First find and select a product image.")
    path = (PRODUCTS / relative).resolve()
    if not path.is_relative_to(PRODUCTS.resolve()) or not path.is_file() or path.suffix.lower() not in SUPPORTED:
        raise ValueError("Invalid product image selection.")
    return path


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as src:
        return ImageOps.exif_transpose(src).convert("RGBA")


def load_original(relative: str) -> Image.Image:
    return load_image(checked_path(relative))


def remove_white_background(image: Image.Image, threshold: int = 235) -> Image.Image:
    """Remove border-connected pale neutral background; keep original RGB."""
    original = np.array(image.convert("RGBA"), dtype=np.uint8, copy=True)
    rgb = original[:, :, :3]
    low = rgb.min(axis=2).astype(np.int16)
    high = rgb.max(axis=2).astype(np.int16)
    chroma = high - low
    threshold = min(255, max(0, int(threshold)))
    candidate = (low >= threshold) & (chroma <= 35) & (original[:, :, 3] > 0)

    _, labels = cv2.connectedComponents(candidate.astype(np.uint8), connectivity=8)
    touching = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    touching = touching[touching != 0]
    outside = np.isin(labels, touching) & candidate

    alpha = original[:, :, 3]
    alpha[outside] = 0
    if outside.any():
        adjacent = cv2.dilate(outside.astype(np.uint8), np.ones((3, 3), np.uint8)) != 0
        edge_level = max(190, int(threshold) - 38)
        rim = adjacent & ~outside & (low >= edge_level) & (chroma <= 48)
        brightness = low[rim].astype(np.float32)
        strength = np.clip((brightness - edge_level) / max(1, 255 - edge_level), 0, 1)
        alpha[rim] = np.minimum(alpha[rim], np.rint(255 * (1 - strength)).astype(np.uint8))
    return Image.fromarray(original, "RGBA")


def make_gray_preview(result: Image.Image) -> Image.Image:
    """Only the UI preview has #E0E0E0 behind it."""
    bg = Image.new("RGBA", result.size, (224, 224, 224, 255))
    return Image.alpha_composite(bg, result.convert("RGBA")).convert("RGB")


def find_product(sku: str):
    matches = find_images(sku)
    if not matches:
        return gr.update(choices=[], value=None), None, None, None, None, "No matching photo found in products/."
    picked = matches[0]
    return gr.update(choices=matches, value=picked), load_original(picked), None, None, None, f"Found {len(matches)} photo(s). Selected: {picked}"


def select_product(relative: str):
    try:
        return load_original(relative), None, None, None, "Image selected. Click Remove Background."
    except Exception as exc:
        return None, None, None, None, f"Error: {exc}"


def remove_background(sku: str, selected: str, threshold: int):
    try:
        sku = (sku or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sku):
            raise ValueError("Enter a valid product code (letters/numbers/_/-).")
        # Prevent saving the wrong product if SKU was edited after selection.
        if selected not in find_images(sku):
            raise ValueError("Selected image does not match SKU. Click Find Product again.")
        result = remove_white_background(load_original(selected), int(threshold))
        buf = BytesIO()
        result.save(buf, format="PNG")
        transparent = int((np.asarray(result.getchannel("A")) == 0).sum())
        state = {"sku": sku, "image": selected, "data": buf.getvalue()}
        return make_gray_preview(result), state, None, (f"Preview ready — {transparent:,} transparent pixels. "
                    "#E0E0E0 is preview only. Review, then click Save PNG.")
    except Exception as exc:
        return None, None, None, f"Error: {exc}"


def save_png(state: dict | None):
    if not state or not state.get("data"):
        return None, "First click Remove Background and review the preview."
    dest = OUTPUTS / f"{state['sku']}.png"
    dest.write_bytes(state["data"])
    return str(dest), f"Saved: outputs/{dest.name} (transparent PNG)"


def clear_for_sku():
    return gr.update(choices=[], value=None), None, None, None, None, "SKU changed. Click Find Product."


def clear_result():
    return None, None, None, "Photo changed. Click Remove Background again."


def set_mode(mode: str):
    return gr.update(visible=mode == "Single SKU"), gr.update(visible=mode == "All products")


def unique_output_path(source: Path, reserved: set[str]) -> Path:
    """Avoid silent collisions across source folders and extensions.

    E.g. products/100.jpg and products/sub/100.jpeg -> 100.png, 100_2.png.
    """
    stem = source.stem
    index = 1
    while True:
        name = f"{stem}.png" if index == 1 else f"{stem}_{index}.png"
        key = name.casefold()
        if key not in reserved:
            reserved.add(key)
            return OUTPUTS / name
        index += 1


def process_all(threshold: int, progress=gr.Progress()):
    photos = product_paths()
    if not photos:
        return "No JPG/JPEG/PNG/WEBP images found in products/. Add images and try again."

    # Reserve names within this run, but allow updating previous PNG outputs on reruns.
    used: set[str] = set()
    saved = 0
    failures: list[str] = []
    for idx, source in enumerate(photos, 1):
        relative = source.relative_to(PRODUCTS).as_posix()
        progress((idx - 1, len(photos)), desc=f"Converting {relative}")
        try:
            image = load_image(source)
            result = remove_white_background(image, int(threshold))
            target = unique_output_path(source, used)
            result.save(target, format="PNG")
            saved += 1
        except Exception as exc:
            failures.append(f"{relative}: {exc}")
    progress((len(photos), len(photos)), desc="Done")
    message = (f"Finished. {saved}/{len(photos)} image(s) saved as transparent PNG in outputs/. "
               "Existing output files with the same names were updated. "
               "Original product images were not changed.")
    if failures:
        message += "\n\nFailed:\n" + "\n".join(failures[:25])
        if len(failures) > 25:
            message += f"\n...and {len(failures) - 25} more."
    return message


with gr.Blocks(title="Viking JPG → Transparent PNG") as demo:
    gr.Markdown("# Viking JPG → Transparent PNG")
    gr.Markdown("Convert **one SKU** or **all images in products/** to transparent PNG. "
                "Preview uses **#E0E0E0**; files saved in **outputs/** stay transparent.")
    mode = gr.Radio(["Single SKU", "All products"], value="Single SKU", label="Convert")
    threshold = gr.Slider(215, 250, value=235, step=1, label="White background threshold",
                          info="Lower removes more pale background; higher preserves light areas.")
    state = gr.State(value=None)

    with gr.Group(visible=True) as single_area:
        with gr.Row():
            with gr.Column(scale=1):
                sku = gr.Textbox(label="Product Code (SKU)", placeholder="100486")
                find_btn = gr.Button("Find Product", variant="primary")
                selected = gr.Dropdown(label="Matching product image", choices=[], interactive=True)
                remove_btn = gr.Button("Remove White Background", variant="primary")
                save_btn = gr.Button("Save PNG to outputs", variant="secondary")
                status = gr.Textbox(label="Status", interactive=False)
                download = gr.File(label="Saved PNG")
            with gr.Column(scale=2):
                with gr.Row():
                    original = gr.Image(label="Original JPG", type="pil", interactive=False)
                    preview = gr.Image(label="PNG Preview (#E0E0E0 background only)", type="pil", interactive=False)

    with gr.Group(visible=False) as all_area:
        gr.Markdown("Click below to convert **every image** in `products/` (including subfolders). "
                    "One PNG per image is saved in `outputs/`. You can keep using Single SKU for individual previews.")
        all_btn = gr.Button("Convert & Save All Products", variant="primary")
        all_status = gr.Textbox(label="Batch status", lines=5, interactive=False)

    mode.change(set_mode, [mode], [single_area, all_area])
    find_btn.click(find_product, [sku], [selected, original, preview, state, download, status])
    selected.change(select_product, [selected], [original, preview, state, download, status])
    remove_btn.click(remove_background, [sku, selected, threshold], [preview, state, download, status])
    save_btn.click(save_png, [state], [download, status])
    sku.change(clear_for_sku, outputs=[selected, original, preview, state, download, status])
    threshold.change(clear_result, outputs=[preview, state, download, status])
    all_btn.click(process_all, [threshold], [all_status])

if __name__ == "__main__":
    demo.queue().launch(server_name="127.0.0.1", server_port=7860)
