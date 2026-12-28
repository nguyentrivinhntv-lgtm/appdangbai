"""
Import CHON_ANH_NOI_THAT.xlsx and compress/upload product images to Object Storage.

Examples:
  # 1. Dry-run check (no upload, no DB write):
  python scripts/import_products.py --dry-run

  # 2. Dry-run + test compress one category (e.g. BA = bàn ăn, TT = tủ thờ):
  python scripts/import_products.py --dry-run --category BA --compress-preview

  # 3. Upload images to Supabase Storage & import to DB:
  #    Requires env vars: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, DATABASE_URL
  python scripts/import_products.py --storage supabase --user-email shop@example.com

  # 4. Upload images to Cloudflare R2 & import to DB:
  #    Requires env vars: R2_ENDPOINT_URL, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY,
  #                       R2_BUCKET, R2_PUBLIC_BASE_URL, DATABASE_URL
  python scripts/import_products.py --storage r2 --user-email shop@example.com

  # 5. Import text/prices ONLY (no image upload yet):
  python scripts/import_products.py --storage none --user-email shop@example.com
"""
import argparse
import io
import os
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
load_dotenv(ROOT_DIR / ".env")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def index_images(images_dir: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    if not images_dir.exists():
        return index
    for path in images_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            index[path.name.lower()] = path
    return index


def compress_image(src_path: Path, max_side: int = 1280, quality: int = 82) -> bytes:
    from PIL import Image, ImageOps

    with Image.open(src_path) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()


def list_existing_supabase_objects(bucket: str, prefix: str = "products") -> set[str]:
    import httpx

    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not supabase_url or not service_key:
        return set()
    headers = {"apikey": service_key, "Content-Type": "application/json"}
    if not service_key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {service_key}"
    existing: set[str] = set()
    offset = 0
    while True:
        resp = httpx.post(
            f"{supabase_url}/storage/v1/object/list/{bucket}",
            headers=headers,
            json={"prefix": prefix, "limit": 1000, "offset": offset},
            timeout=30,
        )
        if resp.status_code >= 400:
            break
        batch = resp.json()
        if not isinstance(batch, list) or not batch:
            break
        for obj in batch:
            name = obj.get("name")
            if name:
                existing.add(f"{prefix}/{name}" if prefix else name)
        if len(batch) < 1000:
            break
        offset += 1000
    return existing


def upload_to_supabase(
    object_key: str,
    data: bytes,
    bucket: str,
    client: Optional["httpx.Client"] = None,
) -> str:
    import time
    import httpx

    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not supabase_url or not service_key:
        raise RuntimeError(
            "Thiếu biến môi trường SUPABASE_URL hoặc SUPABASE_SERVICE_ROLE_KEY."
        )

    upload_url = f"{supabase_url}/storage/v1/object/{bucket}/{object_key}"
    headers = {
        "apikey": service_key,
        "Content-Type": "image/jpeg",
        "x-upsert": "true",
        "Cache-Control": "31536000",
    }
    if not service_key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {service_key}"

    last_err = None
    for attempt in range(4):
        try:
            if client is not None:
                resp = client.post(upload_url, headers=headers, content=data, timeout=60)
            else:
                resp = httpx.post(upload_url, headers=headers, content=data, timeout=60)
            if resp.status_code < 400:
                return f"{supabase_url}/storage/v1/object/public/{bucket}/{object_key}"
            if resp.status_code in (429, 500, 502, 503, 504, 520, 522, 524):
                last_err = f"Supabase upload failed ({resp.status_code}): {resp.text[:250]}"
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise RuntimeError(f"Supabase upload failed ({resp.status_code}): {resp.text[:250]}")
        except httpx.RequestError as exc:
            last_err = str(exc)
            time.sleep(1.5 * (2 ** attempt))
    raise RuntimeError(last_err or "Supabase upload failed after retries")


def upload_to_r2(object_key: str, data: bytes) -> str:
    import boto3

    endpoint = os.getenv("R2_ENDPOINT_URL", "")
    access_key = os.getenv("R2_ACCESS_KEY_ID", "")
    secret_key = os.getenv("R2_SECRET_ACCESS_KEY", "")
    bucket = os.getenv("R2_BUCKET", "")
    public_base = os.getenv("R2_PUBLIC_BASE_URL", "").rstrip("/")
    if not all([endpoint, access_key, secret_key, bucket, public_base]):
        raise RuntimeError(
            "Thiếu biến môi trường R2_ENDPOINT_URL / R2_ACCESS_KEY_ID / "
            "R2_SECRET_ACCESS_KEY / R2_BUCKET / R2_PUBLIC_BASE_URL."
        )

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
    )
    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=data,
        ContentType="image/jpeg",
        CacheControl="public, max-age=31536000",
    )
    return f"{public_base}/{object_key}"


def write_backup_excel(src_xlsx: Path, dst_xlsx: Path, code_to_url: dict[str, str]) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(src_xlsx)
    ws = wb["CHỌN ẢNH"] if "CHỌN ẢNH" in wb.sheetnames else wb.active
    for row_idx in range(2, ws.max_row + 1):
        raw_code = ws.cell(row=row_idx, column=1).value
        if not raw_code:
            continue
        code = str(raw_code).strip().upper()
        if code in code_to_url:
            ws.cell(row=row_idx, column=18, value=code_to_url[code])  # Column R: LINK ẢNH
    wb.save(dst_xlsx)
    wb.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Import furniture catalog Excel & images.")
    parser.add_argument(
        "--excel",
        type=Path,
        default=ROOT_DIR / "CHON_ANH_NOI_THAT.xlsx",
        help="Path to CHON_ANH_NOI_THAT.xlsx",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=ROOT_DIR / "ảnh tất cả sản phẩm nội thất",
        help="Path to folder containing product images",
    )
    parser.add_argument(
        "--storage",
        choices=["supabase", "r2", "none"],
        default="supabase",
        help="Image upload target",
    )
    parser.add_argument(
        "--bucket",
        default=os.getenv("SUPABASE_STORAGE_BUCKET", "products"),
        help="Supabase Storage bucket name (default: products)",
    )
    parser.add_argument(
        "--category",
        default="",
        help="Comma-separated category codes to filter (e.g. TT or BA,TT)",
    )
    parser.add_argument(
        "--include-unselected",
        action="store_true",
        help="Also include rows without 'x' in CHỌN (x)",
    )
    parser.add_argument(
        "--max-side",
        type=int,
        default=1280,
        help="Max image width/height in pixels after compression",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=82,
        help="JPEG compression quality (1-95)",
    )
    parser.add_argument(
        "--user-email",
        default="",
        help="Target owner email in `users` table (defaults to first user)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate Excel & images without uploading or writing DB",
    )
    parser.add_argument(
        "--compress-preview",
        action="store_true",
        help="During --dry-run, actually compress images in memory to measure final size",
    )
    args = parser.parse_args()

    from app.routers.products import parse_excel_rows

    if not args.excel.exists():
        print(f"[ERROR] Không tìm thấy file Excel: {args.excel}")
        return 1

    raw_xlsx = args.excel.read_bytes()
    items = parse_excel_rows(raw_xlsx)
    if args.category:
        allowed = {c.strip().upper() for c in args.category.split(",") if c.strip()}
        items = [it for it in items if (it["category_code"] or "").upper() in allowed]
    if not args.include_unselected:
        items = [it for it in items if it["is_selected"]]

    image_index = index_images(args.images_dir)
    print(f"Excel rows selected: {len(items)}")
    print(f"Image files indexed: {len(image_index)} (from {args.images_dir})")

    missing_images = []
    missing_price = []
    orig_total_bytes = 0
    compressed_total_bytes = 0
    code_to_url: dict[str, str] = {}
    uploaded_count = 0

    to_upload: list[tuple[dict, Path]] = []
    for it in items:
        code = it["code"]
        fname = (it["image_filename"] or "").lower()
        img_path = image_index.get(fname)
        if not img_path:
            missing_images.append(f"{code} ({it['image_filename']})")
        else:
            orig_total_bytes += img_path.stat().st_size
            if args.dry_run:
                if args.compress_preview:
                    cbytes = compress_image(img_path, max_side=args.max_side, quality=args.quality)
                    compressed_total_bytes += len(cbytes)
            elif args.storage != "none":
                to_upload.append((it, img_path))

        if not any(v.get("price") is not None for v in it["variants"]):
            missing_price.append(code)

    if to_upload:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import httpx

        existing_keys: set[str] = set()
        if args.storage == "supabase":
            existing_keys = list_existing_supabase_objects(args.bucket, prefix="products")
            if existing_keys:
                supabase_base = os.getenv("SUPABASE_URL", "").rstrip("/")
                remaining: list[tuple[dict, Path]] = []
                for it, img_path in to_upload:
                    obj_key = f"products/{it['code']}.jpg"
                    if obj_key in existing_keys:
                        url = f"{supabase_base}/storage/v1/object/public/{args.bucket}/{obj_key}"
                        it["image_url"] = url
                        code_to_url[it["code"]] = url
                    else:
                        remaining.append((it, img_path))
                print(f"Đã có sẵn {len(to_upload) - len(remaining)} ảnh trên Supabase, còn {len(remaining)} ảnh cần upload...", flush=True)
                to_upload = remaining

    if to_upload:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import httpx

        print(f"Đang nén & upload song song {len(to_upload)} ảnh lên {args.storage}...", flush=True)
        http_client = httpx.Client(timeout=60) if args.storage == "supabase" else None

        def _process_one(pair: tuple[dict, Path]) -> tuple[dict, int, str]:
            it, img_path = pair
            code = it["code"]
            cbytes = compress_image(img_path, max_side=args.max_side, quality=args.quality)
            obj_key = f"products/{code}.jpg"
            if args.storage == "supabase":
                url = upload_to_supabase(obj_key, cbytes, bucket=args.bucket, client=http_client)
            else:
                url = upload_to_r2(obj_key, cbytes)
            return it, len(cbytes), url

        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(_process_one, pair) for pair in to_upload]
                for fut in as_completed(futures):
                    it, clen, url = fut.result()
                    compressed_total_bytes += clen
                    it["image_url"] = url
                    code_to_url[it["code"]] = url
                    uploaded_count += 1
                    if uploaded_count % 25 == 0 or uploaded_count == len(to_upload):
                        print(f"  Uploaded {uploaded_count}/{len(to_upload)} images...", flush=True)
        finally:
            if http_client is not None:
                http_client.close()

    print("\n--- BÁO CÁO ---")
    print(f"Tổng mẫu xử lý:       {len(items)}")
    print(f"Thiếu file ảnh:       {len(missing_images)}")
    print(f"Chưa có giá:          {len(missing_price)}")
    print(f"Dung lượng ảnh gốc:   {orig_total_bytes / (1024 * 1024):.2f} MB")
    if compressed_total_bytes > 0:
        print(f"Dung lượng sau nén:   {compressed_total_bytes / (1024 * 1024):.2f} MB")
    if missing_images[:10]:
        print("Mẫu thiếu ảnh (10 đầu):", ", ".join(missing_images[:10]))
    if missing_price[:10]:
        print("Mẫu chưa có giá (10 đầu):", ", ".join(missing_price[:10]))

    if args.dry_run:
        print("\n[DRY-RUN] Chưa upload ảnh và chưa ghi database.")
        return 0

    # Upsert into DB
    from sqlalchemy.orm import joinedload
    from app.database import SessionLocal, ensure_schema
    from app import models, product_search

    ensure_schema()
    db = SessionLocal()
    try:
        if args.user_email:
            user = db.query(models.User).filter_by(email=args.user_email.strip()).first()
            if not user:
                print(f"[ERROR] Không tìm thấy user email: {args.user_email}")
                return 1
        else:
            user = db.query(models.User).order_by(models.User.id.asc()).first()
            if not user:
                print("[ERROR] Database chưa có user nào. Hãy đăng ký tài khoản trước.")
                return 1

        existing_by_code = {
            p.code: p
            for p in db.query(models.Product)
            .options(joinedload(models.Product.variants))
            .filter_by(user_id=user.id)
            .all()
        }
        created = 0
        updated = 0
        for it in items:
            existing = existing_by_code.get(it["code"])
            sizes = [v["size"] for v in it["variants"] if v.get("size")]
            search_text = product_search.build_search_text(
                it["code"], it["category"], it["line_name"], it["sample_name"], it["note"], sizes
            )
            if existing:
                existing.category_code = it["category_code"]
                existing.category = it["category"]
                existing.line_name = it["line_name"]
                existing.sample_name = it["sample_name"]
                existing.image_filename = it["image_filename"]
                existing.note = it["note"]
                existing.is_selected = it["is_selected"]
                if it["image_url"]:
                    existing.image_url = it["image_url"]
                existing.search_text = search_text
                existing.variants.clear()
                for v in it["variants"]:
                    existing.variants.append(models.ProductVariant(**v))
                updated += 1
            else:
                prod = models.Product(
                    user_id=user.id,
                    code=it["code"],
                    category_code=it["category_code"],
                    category=it["category"],
                    line_name=it["line_name"],
                    sample_name=it["sample_name"],
                    image_filename=it["image_filename"],
                    image_url=it["image_url"],
                    note=it["note"],
                    is_selected=it["is_selected"],
                    is_active=True,
                    search_text=search_text,
                )
                for v in it["variants"]:
                    prod.variants.append(models.ProductVariant(**v))
                db.add(prod)
                created += 1

        db.commit()
        print(f"DB upsert hoàn tất cho user '{user.email}': tạo mới {created}, cập nhật {updated}.")
    finally:
        db.close()

    if code_to_url:
        backup_path = args.excel.parent / "CHON_ANH_NOI_THAT_CO_LINK.xlsx"
        write_backup_excel(args.excel, backup_path, code_to_url)
        print(f"Đã xuất file backup có cột LINK ẢNH: {backup_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
