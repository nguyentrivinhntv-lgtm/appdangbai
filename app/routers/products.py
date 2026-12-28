import io
import re
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app import models, security, product_search

router = APIRouter(prefix="/products", tags=["products"])


class ProductVariantOut(BaseModel):
    id: int
    size: Optional[str] = None
    price: Optional[int] = None
    sort_order: int = 0

    class Config:
        from_attributes = True


class ProductOut(BaseModel):
    id: int
    code: str
    category_code: Optional[str] = None
    category: Optional[str] = None
    line_name: Optional[str] = None
    sample_name: Optional[str] = None
    image_filename: Optional[str] = None
    image_url: Optional[str] = None
    note: Optional[str] = None
    is_selected: bool = True
    is_active: bool = True
    variants: list[ProductVariantOut] = []

    class Config:
        from_attributes = True


class ProductVariantUpdate(BaseModel):
    size: Optional[str] = None
    price: Optional[int] = None


class ProductUpdate(BaseModel):
    sample_name: Optional[str] = None
    note: Optional[str] = None
    image_url: Optional[str] = None
    is_selected: Optional[bool] = None
    is_active: Optional[bool] = None
    variants: Optional[list[ProductVariantUpdate]] = None


def parse_price_vnd(raw) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = int(round(raw))
        return val if val > 0 else None
    digits = re.sub(r"[^\d]", "", str(raw))
    if not digits:
        return None
    val = int(digits)
    return val if val > 0 else None


def parse_excel_rows(file_bytes: bytes, sheet_name: str = "CHỌN ẢNH") -> list[dict]:
    """Parse CHON_ANH_NOI_THAT.xlsx rows into normalized product dicts."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active

    rows_iter = ws.iter_rows(values_only=True)
    headers = next(rows_iter, None)
    if not headers:
        wb.close()
        return []

    def _clean(val) -> str:
        return str(val).strip() if val is not None else ""

    items: list[dict] = []
    for row in rows_iter:
        if not row or not row[0]:
            continue
        code = _clean(row[0]).upper()
        if not code or code == "MÃ":
            continue

        padded = list(row) + [None] * max(0, 18 - len(row))
        category = _clean(padded[1]) or None
        line_name = _clean(padded[2]) or None
        image_filename = _clean(padded[3]) or None
        is_selected = _clean(padded[4]).lower() == "x"
        sample_name = _clean(padded[5]) or None

        variants = []
        # Pairs (KÍCH THƯỚC 1..5, GIÁ 1..5) at columns G..P (indices 6..15)
        for pair_idx in range(5):
            size_col = 6 + pair_idx * 2
            price_col = size_col + 1
            size_val = _clean(padded[size_col]) or None
            price_val = parse_price_vnd(padded[price_col])
            if size_val or price_val is not None:
                variants.append({
                    "size": size_val,
                    "price": price_val,
                    "sort_order": pair_idx,
                })

        note = _clean(padded[16]) or None
        link_url = _clean(padded[17]) or None
        cat_code = code.split("-", 1)[0] if "-" in code else None

        items.append({
            "code": code,
            "category_code": cat_code,
            "category": category,
            "line_name": line_name,
            "image_filename": image_filename,
            "is_selected": is_selected,
            "sample_name": sample_name,
            "variants": variants,
            "note": note,
            "image_url": link_url if (link_url and link_url.startswith("http")) else None,
        })

    wb.close()
    return items


@router.get("/categories")
def list_categories(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    rows = (
        db.query(models.Product.category_code, models.Product.category)
        .filter_by(user_id=current_user.id, is_active=True)
        .all()
    )
    summary: dict[str, dict] = {}
    for code, name in rows:
        key = code or "OTHER"
        if key not in summary:
            summary[key] = {"category_code": key, "category": name or key, "count": 0}
        summary[key]["count"] += 1
    return sorted(summary.values(), key=lambda x: x["category_code"])


@router.get("", response_model=list[ProductOut])
def list_products(
    q: Optional[str] = Query(default=None, description="Search keyword or product code"),
    category_code: Optional[str] = Query(default=None),
    only_selected: bool = Query(default=False),
    missing_price: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    if q and q.strip():
        results = product_search.search_products(db, current_user.id, q.strip(), limit=limit)
        if category_code:
            cat_up = category_code.strip().upper()
            results = [p for p in results if (p.category_code or "").upper() == cat_up]
        if missing_price:
            results = [p for p in results if not any(v.price is not None for v in p.variants)]
        return results

    query = (
        db.query(models.Product)
        .options(joinedload(models.Product.variants))
        .filter_by(user_id=current_user.id)
    )
    if category_code:
        query = query.filter_by(category_code=category_code.strip().upper())
    if only_selected:
        query = query.filter_by(is_selected=True)
    products = query.order_by(models.Product.code.asc()).offset(offset).limit(limit).all()
    if missing_price:
        products = [p for p in products if not any(v.price is not None for v in p.variants)]
    return products


@router.get("/search-preview")
def search_preview(
    q: str = Query(..., min_length=1),
    limit: int = Query(default=8, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """Preview exactly what products & prompt context the AI receives for a customer message."""
    matched = product_search.search_products(db, current_user.id, q, limit=limit)
    return {
        "query": q,
        "count": len(matched),
        "codes": [p.code for p in matched],
        "prompt_context": product_search.format_products_for_prompt(matched),
    }


@router.put("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    prod = (
        db.query(models.Product)
        .options(joinedload(models.Product.variants))
        .filter_by(id=product_id, user_id=current_user.id)
        .first()
    )
    if not prod:
        raise HTTPException(404, "Không tìm thấy sản phẩm")

    if payload.sample_name is not None:
        prod.sample_name = payload.sample_name.strip() or None
    if payload.note is not None:
        prod.note = payload.note.strip() or None
    if payload.image_url is not None:
        prod.image_url = payload.image_url.strip() or None
    if payload.is_selected is not None:
        prod.is_selected = payload.is_selected
    if payload.is_active is not None:
        prod.is_active = payload.is_active

    if payload.variants is not None:
        prod.variants.clear()
        for idx, v in enumerate(payload.variants):
            prod.variants.append(
                models.ProductVariant(
                    size=(v.size or "").strip() or None,
                    price=v.price,
                    sort_order=idx,
                )
            )

    prod.search_text = product_search.build_search_text(
        prod.code,
        prod.category,
        prod.line_name,
        prod.sample_name,
        prod.note,
        [v.size for v in prod.variants if v.size],
    )
    db.commit()
    db.refresh(prod)
    return prod


@router.post("/import-excel")
async def import_excel_endpoint(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(security.get_current_user),
):
    """
    Re-import CHON_ANH_NOI_THAT.xlsx to update product info/prices/notes
    WITHOUT wiping already-uploaded image_url values.
    """
    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Chỉ hỗ trợ file Excel .xlsx")
    raw = await file.read()
    try:
        items = parse_excel_rows(raw)
    except Exception as exc:
        raise HTTPException(400, f"Không đọc được file Excel: {exc}")

    created = 0
    updated = 0
    for item in items:
        existing = (
            db.query(models.Product)
            .options(joinedload(models.Product.variants))
            .filter_by(user_id=current_user.id, code=item["code"])
            .first()
        )
        sizes = [v["size"] for v in item["variants"] if v.get("size")]
        search_text = product_search.build_search_text(
            item["code"],
            item["category"],
            item["line_name"],
            item["sample_name"],
            item["note"],
            sizes,
        )
        if existing:
            existing.category_code = item["category_code"]
            existing.category = item["category"]
            existing.line_name = item["line_name"]
            existing.sample_name = item["sample_name"]
            existing.image_filename = item["image_filename"]
            existing.note = item["note"]
            existing.is_selected = item["is_selected"]
            if item["image_url"]:
                existing.image_url = item["image_url"]
            existing.search_text = search_text
            existing.variants.clear()
            for v in item["variants"]:
                existing.variants.append(models.ProductVariant(**v))
            updated += 1
        else:
            prod = models.Product(
                user_id=current_user.id,
                code=item["code"],
                category_code=item["category_code"],
                category=item["category"],
                line_name=item["line_name"],
                sample_name=item["sample_name"],
                image_filename=item["image_filename"],
                image_url=item["image_url"],
                note=item["note"],
                is_selected=item["is_selected"],
                is_active=True,
                search_text=search_text,
            )
            for v in item["variants"]:
                prod.variants.append(models.ProductVariant(**v))
            db.add(prod)
            created += 1

    db.commit()
    return {
        "total_rows": len(items),
        "created": created,
        "updated": updated,
    }
