"""Download and verify product images for the NIKEE storefront.

Run manually when you want to pre-cache images:
    python prepare_images.py
"""
import nikee_core
import nikee_images

rows = nikee_images.run_pipeline(
    nikee_core.PRODUCTS,
    nikee_core.ASSET_DIR,
    overrides=nikee_core.IMAGE_OVERRIDES,
)
problems, _ = nikee_images.verify_assets(nikee_core.PRODUCTS, nikee_core.ASSET_DIR)
print(f"{len(rows) - len(problems)}/{len(rows)} product images ready.")
if problems:
    print("Some images could not be downloaded:", problems)
