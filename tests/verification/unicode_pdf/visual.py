"""Independent raster comparison, with fixed criteria and bounded alignment."""
from PIL import Image, ImageChops, ImageFilter

RADIUS = 2
MINIMUM_COVERAGE = 0.97
MAXIMUM_WIDTH_RATIO_ERROR = 0.03
MAXIMUM_HEIGHT_ERROR = 3


def ink_crop(path):
    with Image.open(path) as opened:
        gray = opened.convert('RGB').convert('L')
    mask = gray.point(lambda value: 255 if value < 200 else 0)
    box = mask.getbbox()
    return mask.crop(box) if box else None


def compare(reference, actual):
    """No scale, rotation, text inference or font/renderer introspection."""
    if reference is None or actual is None:
        return {'passed': False, 'reason': 'blank_raster'}, None
    width, height = max(reference.width, actual.width) + 12, max(reference.height, actual.height) + 12
    expected = Image.new('L', (width, height))
    expected.paste(reference, (6, 6))
    expected_pixels = expected.histogram()[255]
    expected_dilated = expected.filter(ImageFilter.MaxFilter(RADIUS * 2 + 1))
    best, chosen = None, None
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            observed = Image.new('L', (width, height))
            observed.paste(actual, (6 + dx, 6 + dy))
            observed_pixels = observed.histogram()[255]
            observed_dilated = observed.filter(ImageFilter.MaxFilter(RADIUS * 2 + 1))
            expected_coverage = ImageChops.multiply(expected, observed_dilated).histogram()[255] / expected_pixels
            actual_coverage = ImageChops.multiply(observed, expected_dilated).histogram()[255] / observed_pixels
            score = min(expected_coverage, actual_coverage)
            if best is None or score > best['minimum_coverage']:
                best = {'minimum_coverage': score, 'expected_coverage': expected_coverage,
                        'actual_coverage': actual_coverage, 'translation_px': [dx, dy]}
                chosen = observed
    width_error = abs(reference.width - actual.width) / max(reference.width, 1)
    height_error = abs(reference.height - actual.height)
    best.update(reference_ink_size=list(reference.size), actual_ink_size=list(actual.size),
                width_ratio_error=width_error, height_error_px=height_error,
                passed=(best['minimum_coverage'] >= MINIMUM_COVERAGE
                    and abs(reference.width - actual.width) <= max(2, reference.width * MAXIMUM_WIDTH_RATIO_ERROR)
                    and height_error <= MAXIMUM_HEIGHT_ERROR))
    # Blue means reference-only ink; red actual-only; overlap is dark.
    missing = ImageChops.subtract(expected, chosen)
    added = ImageChops.subtract(chosen, expected)
    overlap = ImageChops.multiply(expected, chosen)
    white = Image.new('L', (width, height), 255)
    red = ImageChops.subtract(white, ImageChops.lighter(missing, overlap))
    green = ImageChops.subtract(white, ImageChops.lighter(ImageChops.lighter(missing, added), overlap))
    blue = ImageChops.subtract(white, ImageChops.lighter(added, overlap))
    return best, Image.merge('RGB', (red, green, blue))
