# preprocessing/preprocess.py
# Cleans an invoice/receipt photo so an LLM can read it reliably.
# Pipeline: grayscale -> deskew -> denoise -> CLAHE contrast enhancement -> save.

import cv2
import numpy as np
import os
import glob

def deskew(gray_img: np.ndarray) -> np.ndarray:
    """Detects rotation in a grayscale image and straightens it."""
    thresh = cv2.threshold(gray_img, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]

    # cv2.findNonZero returns points directly as (x, y)
    pts = cv2.findNonZero(thresh)
    if pts is None:
        return gray_img  # Blank image check

    # Get rotated rectangle from (x, y) coordinates
    rect = cv2.minAreaRect(pts)
    angle = rect[-1]

    # Normalize OpenCV angle into standard rotation angle
    if angle < -45:
        angle = 90 + angle
    elif angle > 45:
        angle = angle - 90

    # Only deskew if there is actual minor tilt (e.g. between 0.5 deg and 15 deg).
    # Ignore angles outside this range to avoid flipping upright portrait documents.
    if abs(angle) < 0.5 or abs(angle) > 15.0:
        return gray_img

    (h, w) = gray_img.shape[:2]
    center = (w // 2, h // 2)
    rot_matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated = cv2.warpAffine(
        gray_img, rot_matrix, (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE
    )
    return rotated


def preprocess_image(input_path: str, output_path: str) -> None:
    img = cv2.imread(input_path)
    if img is None:
        raise FileNotFoundError(f"Could not read image at {input_path}")

    original_dims = img.shape[:2]

    # Pipeline: Grayscale -> Deskew -> Denoise -> CLAHE
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    straightened = deskew(gray)
    denoised = cv2.fastNlMeansDenoising(straightened, h=10)

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    cv2.imwrite(output_path, enhanced)

    print(f"{os.path.basename(input_path)}: {original_dims} -> {enhanced.shape[:2]}")


if __name__ == "__main__":
    sample_paths = (
        glob.glob("data/samples/*.jpg") +
        glob.glob("data/samples/*.jpeg") +
        glob.glob("data/samples/*.png")
    )

    if not sample_paths:
        print("No sample images found in data/samples/")
    else:
        for path in sample_paths:
            filename = os.path.splitext(os.path.basename(path))[0]
            preprocess_image(path, f"data/processed/{filename}_clean.jpg")