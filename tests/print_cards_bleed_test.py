"""Bleed-into-gap placement for cardconjurer / custom-art renders.

Cardconjurer renders carry CardConjurer's "Include Template Margins" bleed (anisotropic:
``marginX=0.044``, ``marginY=1/35``). On the negative ``--border_crop`` cutting flow the card
content must land **exactly** on the 63x88 mm slot while the bleed extends *into the gap*
between cards — so a slightly-off cut never reveals the black background. On positive/zero
crop the bleed was already trimmed by ``--custom-art-bleed-crop`` and the image is placed at
the slot with no scale-up (the sticker flow stays byte-identical).

These assert on the captured ``pdf.image`` placement geometry — measured, not eyeballed.
"""

from __future__ import annotations

import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

# CardConjurer card size (mm) and the anisotropic margin scale; duplicated here rather than
# imported at module level (``mtg_proxies`` is banned as a module-level import) so the assertions
# are independent of the implementation constants.
_CARD_SIZE_MM = np.array([63.0, 88.0])
_MARGIN_SCALE_X = 1 + 2 * 0.044
_MARGIN_SCALE_Y = 1 + 2 / 35


class _CapturingPdf:
    """Minimal FPDF stand-in that records ``image`` placement args + the image objects."""

    placements: list[tuple[float, float, float, float]]
    images: list[object]

    def __init__(self, *_a: object, **_k: object) -> None:
        pass

    def add_page(self) -> None:
        pass

    def set_fill_color(self, *_a: object, **_k: object) -> None:
        pass

    def rect(self, *_a: object, **_k: object) -> None:
        pass

    def set_line_width(self, *_a: object, **_k: object) -> None:
        pass

    def set_draw_color(self, *_a: object, **_k: object) -> None:
        pass

    def line(self, *_a: object, **_k: object) -> None:
        pass

    def image(self, image: object, *, x: float, y: float, w: float, h: float) -> None:
        self.placements.append((x, y, w, h))
        self.images.append(image)

    def output(self, _path: str) -> None:
        pass


def _capture(
    images: list[str], *, border_crop: int, bleed_images: set[str], tmp: Path
) -> list[tuple[float, float, float, float]]:
    from mtg_proxies.print_cards import print_cards_fpdf

    placements: list[tuple[float, float, float, float]] = []
    _CapturingPdf.placements = placements
    _CapturingPdf.images = []
    with patch("fpdf.FPDF", _CapturingPdf):
        print_cards_fpdf(
            images,
            filepath=str(tmp / "out.pdf"),
            border_crop=border_crop,
            cropmarks=False,
            bleed_images=bleed_images,
        )
    return placements


def _save_card(path: Path) -> str:
    Image.fromarray(np.full((1040, 745, 3), 128, dtype=np.uint8)).save(path)
    return str(path)


def test_custom_art_bleed_scaled_into_gap_on_negative_crop(tmp_path: Path) -> None:
    """Negative crop: a custom-art bleed render is placed so the card rect is exactly 63x88.

    The placed image is the card scaled by CC's anisotropic margin; it is centred on the
    slot so the 63x88 card content lands on the slot and the bleed extends symmetrically
    into the gap on every side.
    """
    img = _save_card(tmp_path / "kadena.png")
    (x, y, w, h) = _capture([img], border_crop=-50, bleed_images={img}, tmp=tmp_path)[0]

    slot_w, slot_h = _CARD_SIZE_MM
    assert math.isclose(w, slot_w * _MARGIN_SCALE_X, abs_tol=0.01)
    assert math.isclose(h, slot_h * _MARGIN_SCALE_Y, abs_tol=0.01)
    # Card content rect (the centred 63x88 region) must sit exactly on the slot, to 0.05 mm.
    card_lo_x, card_lo_y = x + (w - slot_w) / 2, y + (h - slot_h) / 2
    assert math.isclose(card_lo_x + slot_w / 2, x + w / 2, abs_tol=0.05)  # centred
    assert math.isclose(card_lo_y + slot_h / 2, y + h / 2, abs_tol=0.05)


def test_custom_art_not_scaled_on_positive_crop(tmp_path: Path) -> None:
    """Positive crop: custom-art is placed at the (cropped) slot with NO scale-up.

    The sticker flow keeps its slot placement — the margin is stripped, never margin-scaled.
    """
    img = _save_card(tmp_path / "kadena.png")
    (_x, _y, w, h) = _capture([img], border_crop=34, bleed_images={img}, tmp=tmp_path)[0]

    image_size = np.array([745, 1040])
    expected = _CARD_SIZE_MM * (image_size - 34) / image_size
    assert math.isclose(w, expected[0], abs_tol=0.01)
    assert math.isclose(h, expected[1], abs_tol=0.01)
    # Must NOT be the bleed-scaled size.
    assert not math.isclose(w, _CARD_SIZE_MM[0] * _MARGIN_SCALE_X, abs_tol=0.01)


def test_custom_art_no_aspect_stretch_on_positive_crop(tmp_path: Path) -> None:
    """Positive crop: the placed image keeps the TRUE card aspect — no stretch.

    A real cardconjurer render is the card content grown by CC's anisotropic margin
    (``_MARGIN_SCALE_*``). print_cards strips exactly that margin, so the image handed to fpdf
    has the card's own aspect ratio (it draws stretched to the slot, so a wrong aspect here
    would stretch the card). This is the regression guard against the uniform-percent over-trim.
    """
    from mtg_proxies.print_cards import print_cards_fpdf

    card_w, card_h = 2010, 2814  # true card content
    margined = (round(card_w * _MARGIN_SCALE_X), round(card_h * _MARGIN_SCALE_Y))
    img = tmp_path / "kadena.png"
    Image.fromarray(np.full((margined[1], margined[0], 3), 128, dtype=np.uint8)).save(img)

    _CapturingPdf.placements = []
    _CapturingPdf.images = []
    with patch("fpdf.FPDF", _CapturingPdf):
        print_cards_fpdf(
            [str(img)], filepath=str(tmp_path / "out.pdf"), border_crop=0, cropmarks=False, bleed_images={str(img)}
        )

    placed = _CapturingPdf.images[0]
    pw, ph = placed.size  # a PIL.Image — the margin-stripped card content
    card_aspect = card_w / card_h
    assert math.isclose(pw / ph, card_aspect, abs_tol=0.002), f"placed aspect {pw / ph:.4f} != card {card_aspect:.4f}"
    # And definitely not the margined (un-stripped) aspect, which would stretch the card.
    assert not math.isclose(pw / ph, margined[0] / margined[1], abs_tol=0.01)


def test_plain_scan_not_scaled_on_negative_crop(tmp_path: Path) -> None:
    """Negative crop: a plain Scryfall scan (not in bleed_images) is placed at full slot size.

    This protects the normal ``--border_crop -50`` gap flow — bleedless scans must keep their
    exact 63x88 size and the nice inter-card gap, never get oversized by the bleed scale.
    """
    img = _save_card(tmp_path / "scryfall_scan.png")
    (_x, _y, w, h) = _capture([img], border_crop=-50, bleed_images=set(), tmp=tmp_path)[0]

    assert math.isclose(w, _CARD_SIZE_MM[0], abs_tol=0.01)
    assert math.isclose(h, _CARD_SIZE_MM[1], abs_tol=0.01)


def test_cards_are_upsampled_to_target_dpi_without_moving(tmp_path: Path) -> None:
    """A 745 px scan is resampled up to PDF_TARGET_DPI (720) at its placed width; placement is unchanged."""
    from mtg_proxies.print_cards import PDF_TARGET_DPI

    img = _save_card(tmp_path / "scan.png")
    (_, _, w, h) = _capture([img], border_crop=0, bleed_images=set(), tmp=tmp_path)[0]
    embedded = _CapturingPdf.images[0]

    assert PDF_TARGET_DPI == 720
    assert isinstance(embedded, Image.Image)
    assert embedded.width == round(w / 25.4 * PDF_TARGET_DPI)
    # Aspect kept: no stretch beyond what pdf.image's box already did before.
    assert math.isclose(embedded.width / embedded.height, 745 / 1040, rel_tol=1e-3)
    assert (w, h) == tuple(_CARD_SIZE_MM)


def test_high_dpi_images_are_downsampled_to_target_dpi(tmp_path: Path) -> None:
    """A 1200 dpi source (e.g. MPCFill render) is Lanczos-downsampled to PDF_TARGET_DPI without moving."""
    from mtg_proxies.print_cards import PDF_TARGET_DPI

    path = tmp_path / "mpcfill_1200dpi.png"
    Image.fromarray(np.full((4440, 3264, 3), 128, dtype=np.uint8)).save(path)

    (_, _, w, h) = _capture([str(path)], border_crop=0, bleed_images=set(), tmp=tmp_path)[0]
    embedded = _CapturingPdf.images[0]

    assert isinstance(embedded, Image.Image)
    assert embedded.width == round(w / 25.4 * PDF_TARGET_DPI)
    assert math.isclose(embedded.width / embedded.height, 3264 / 4440, rel_tol=1e-3)
    assert (w, h) == tuple(_CARD_SIZE_MM)


def test_images_already_at_target_dpi_are_embedded_as_is(tmp_path: Path) -> None:
    """A source already at the exact target width is passed through untouched (still a path)."""
    from mtg_proxies.print_cards import PDF_TARGET_DPI

    target_w = round(float(_CARD_SIZE_MM[0]) / 25.4 * PDF_TARGET_DPI)
    target_h = round(float(_CARD_SIZE_MM[1]) / 25.4 * PDF_TARGET_DPI)
    path = tmp_path / "exact.png"
    Image.fromarray(np.full((target_h, target_w, 3), 128, dtype=np.uint8)).save(path)

    _capture([str(path)], border_crop=0, bleed_images=set(), tmp=tmp_path)

    assert _CapturingPdf.images[0] == str(path)


def test_palette_images_are_resampled_in_rgba(tmp_path: Path) -> None:
    """Lanczos can't run on palette images; they're converted rather than resampled nearest-neighbour."""
    from mtg_proxies.print_cards import PDF_TARGET_DPI, _resample_to_dpi

    path = tmp_path / "palette.png"
    Image.new("P", (745, 1040)).save(path)

    resampled = _resample_to_dpi(str(path), np.array([63.0, 88.0]), PDF_TARGET_DPI)

    assert isinstance(resampled, Image.Image)
    assert resampled.mode == "RGBA"
