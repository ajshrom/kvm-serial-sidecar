import pytest

from kvm_serial.capture import (
    CaptureRegion,
    normalize_capture_region,
    viewport_to_source_point,
)


def test_viewport_mapping_accounts_for_vertical_letterboxing():
    center = viewport_to_source_point(800, 600, 1600, 1200, 1920, 1080)
    top_left = viewport_to_source_point(0, 150, 1600, 1200, 1920, 1080)
    bottom_right = viewport_to_source_point(1600, 1050, 1600, 1200, 1920, 1080)

    assert center == pytest.approx((960, 540))
    assert top_left == pytest.approx((0, 0))
    assert bottom_right == pytest.approx((1920, 1080))


def test_viewport_mapping_clamps_points_outside_image():
    assert viewport_to_source_point(-100, -100, 800, 800, 1920, 1080) == (0, 0)
    assert viewport_to_source_point(900, 900, 800, 800, 1920, 1080) == (1920, 1080)


def test_normalize_capture_region_reverses_and_clamps_selection():
    region = normalize_capture_region(500.8, 300.2, -20.0, 290.1, 1920, 1080)

    assert region == CaptureRegion(x=0, y=290, width=501, height=11)


def test_normalize_capture_region_rejects_empty_selection():
    assert normalize_capture_region(10, 20, 10, 20, 1920, 1080) is None


@pytest.mark.parametrize(
    ("viewport_width", "viewport_height", "source_width", "source_height"),
    [(0, 100, 100, 100), (100, 0, 100, 100), (100, 100, 0, 100), (100, 100, 100, 0)],
)
def test_viewport_mapping_rejects_invalid_dimensions(
    viewport_width, viewport_height, source_width, source_height
):
    with pytest.raises(ValueError):
        viewport_to_source_point(
            0,
            0,
            viewport_width,
            viewport_height,
            source_width,
            source_height,
        )
