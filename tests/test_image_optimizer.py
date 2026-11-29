"""Tests for optional image optimization."""

from io import BytesIO

from PIL import Image

from converter import image_optimizer
from converter.image_optimizer import is_pillow_available, optimize_image


def _noisy_jpeg(tmp_path):
    path = tmp_path / "big.jpg"
    Image.effect_noise((400, 400), 60).convert("RGB").save(path, format="JPEG", quality=95)
    return path


def test_resized_jpeg_stays_jpeg(tmp_path):
    path = _noisy_jpeg(tmp_path)
    result = optimize_image(path, max_width=50, quality=85)
    assert result is not None
    data, original_size, new_size = result
    assert data[:2] == b"\xff\xd8"
    assert Image.open(BytesIO(data)).format == "JPEG"
    assert new_size < original_size


def test_small_image_is_not_optimized(tmp_path):
    path = tmp_path / "tiny.png"
    Image.new("RGB", (10, 10), (255, 0, 0)).save(path, format="PNG")
    assert optimize_image(path) is None


def _large_png(tmp_path):
    path = tmp_path / "gradient.png"
    gradient = Image.linear_gradient("L").resize((1200, 1200)).convert("RGB")
    gradient.save(path, format="PNG", compress_level=0)
    return path


def test_png_is_resized_and_recompressed_without_changing_format(tmp_path):
    path = _large_png(tmp_path)
    assert path.stat().st_size > 50 * 1024

    result = optimize_image(path, max_width=200)

    assert result is not None
    data, original_size, new_size = result
    assert new_size < original_size
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    optimized = Image.open(BytesIO(data))
    assert optimized.format == "PNG"
    assert optimized.size == (200, 200)


def test_jpeg_is_recompressed_at_the_requested_quality(tmp_path):
    path = tmp_path / "noise.jpg"
    Image.effect_noise((500, 500), 60).convert("RGB").save(
        path, format="JPEG", quality=95, optimize=False
    )

    result = optimize_image(path, quality=70)

    assert result is not None
    data, original_size, new_size = result
    assert new_size < original_size
    assert Image.open(BytesIO(data)).format == "JPEG"
    assert Image.open(BytesIO(data)).size == (500, 500)


def test_unsupported_image_format_is_skipped(tmp_path):
    path = tmp_path / "picture.bmp"
    Image.new("RGB", (200, 200), (1, 2, 3)).save(path, format="BMP")
    assert path.stat().st_size > 50 * 1024

    assert optimize_image(path) is None


def test_corrupt_image_file_is_skipped(tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not an image" * 5000)

    assert optimize_image(path) is None


def test_optimization_is_skipped_when_pillow_is_unavailable(tmp_path, monkeypatch):
    path = _large_png(tmp_path)
    monkeypatch.setattr(image_optimizer, "PILLOW_AVAILABLE", False)

    assert optimize_image(path) is None
    assert is_pillow_available() is False

    monkeypatch.setattr(image_optimizer, "PILLOW_AVAILABLE", True)
    assert is_pillow_available() is True


def test_recompression_that_does_not_shrink_is_discarded(tmp_path, monkeypatch):
    path = _large_png(tmp_path)
    real_save = Image.Image.save

    def padded_save(self, fp, *args, **kwargs):
        real_save(self, fp, *args, **kwargs)
        fp.write(b"\0" * (path.stat().st_size + 1000))

    monkeypatch.setattr(Image.Image, "save", padded_save)

    assert optimize_image(path, max_width=200) is None
