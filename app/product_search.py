import re
import unicodedata
from typing import Optional
from sqlalchemy.orm import Session, joinedload
from app import models

_PRODUCT_CODE_RE = re.compile(r"\b([A-Za-z]{2}-\d{2}-\d{2})\b")
_SIZE_RE = re.compile(r"\b(\d\s*m\s*\d{0,2}(?:\s*[xX×]\s*\d\s*m\s*\d{0,2})?)\b", re.IGNORECASE)
_STOPWORDS = {
    "cho", "xem", "em", "anh", "chi", "shop", "ad", "oi", "minh", "co", "khong",
    "ko", "k", "gia", "bao", "nhieu", "nhiu", "vay", "a", "nha", "nhe", "voi",
    "va", "cua", "mau", "cai", "chiec", "di", "la", "o", "dau",
    "ben", "van", "hoi", "muon", "mua", "dat", "tim", "can", "loai", "nao",
    "dep", "gui", "hinh", "lai", "them", "khac", "nua", "duoi",
    "tren", "khoang", "trieu", "tr", "dong", "vnd", "tui", "toi", "chup",
}


def strip_accents(text: str) -> str:
    """Lowercase and strip Vietnamese diacritics for accent-insensitive search."""
    if not text:
        return ""
    s = text.replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.lower().strip()


def build_search_text(
    code: str,
    category: Optional[str],
    line_name: Optional[str],
    sample_name: Optional[str],
    note: Optional[str],
    sizes: list[str],
) -> str:
    parts = [code or "", category or "", line_name or "", sample_name or "", note or "", " ".join(sizes)]
    raw = " ".join(p for p in parts if p).strip().lower()
    norm = strip_accents(raw)
    return f"{raw} | {norm}"


def extract_budget_range(message: str) -> tuple[Optional[int], Optional[int]]:
    """
    Parse Vietnamese price hints like:
    - "dưới 10 triệu" / "< 10tr" -> (None, 10_000_000)
    - "trên 20 triệu" -> (20_000_000, None)
    - "25-30 triệu" / "từ 20 đến 30 tr" -> (25_000_000, 30_000_000)
    - "tầm 15 triệu" / "khoảng 15tr" -> (11_000_000, 19_000_000)
    """
    norm = strip_accents(message)

    # Range: 25-30 trieu / tu 20 den 30 tr
    m_range = re.search(
        r"(?:tu\s*)?(\d+(?:[.,]\d+)?)\s*(?:-|den|toi)\s*(\d+(?:[.,]\d+)?)\s*(?:trieu|tr)\b",
        norm,
    )
    if m_range:
        lo = float(m_range.group(1).replace(",", "."))
        hi = float(m_range.group(2).replace(",", "."))
        if lo > hi:
            lo, hi = hi, lo
        return int(lo * 1_000_000), int(hi * 1_000_000)

    # Under: duoi 10 trieu / < 10tr
    m_under = re.search(r"(?:duoi|<|<=)\s*(\d+(?:[.,]\d+)?)\s*(?:trieu|tr)\b", norm)
    if m_under:
        hi = float(m_under.group(1).replace(",", "."))
        return None, int(hi * 1_000_000)

    # Over: tren 20 trieu / > 20tr
    m_over = re.search(r"(?:tren|>|>=)\s*(\d+(?:[.,]\d+)?)\s*(?:trieu|tr)\b", norm)
    if m_over:
        lo = float(m_over.group(1).replace(",", "."))
        return int(lo * 1_000_000), None

    # Around: tam 15 trieu / khoang 15tr
    m_around = re.search(r"(?:tam|khoang|~)\s*(\d+(?:[.,]\d+)?)\s*(?:trieu|tr)\b", norm)
    if m_around:
        val = float(m_around.group(1).replace(",", "."))
        return int(max(0.0, val - 4.0) * 1_000_000), int((val + 4.0) * 1_000_000)

    return None, None


def _extract_tokens(message: str) -> list[str]:
    norm = strip_accents(message)
    raw_tokens = re.findall(r"[a-z0-9]+", norm)
    return [t for t in raw_tokens if (len(t) >= 2 or t.isdigit()) and t not in _STOPWORDS]


def _format_vnd(price: Optional[int]) -> str:
    if price is None:
        return "Liên hệ báo giá"
    return f"{price:,}".replace(",", ".") + "đ"


def search_products(
    db: Session,
    user_id: int,
    message: str,
    limit: int = 10,
    exclude_codes: Optional[set[str]] = None,
) -> list[models.Product]:
    """
    Lightweight RAG-style SQL/keyword retrieval over a user's product catalog.
    Returns up to `limit` best-matching active & selected products.
    """
    if not message or not message.strip():
        return []

    all_products = (
        db.query(models.Product)
        .options(joinedload(models.Product.variants))
        .filter_by(user_id=user_id, is_active=True, is_selected=True)
        .all()
    )
    if not all_products:
        return []

    # 1. Exact product code lookup (e.g. BA-03-01)
    mentioned_codes = {c.upper() for c in _PRODUCT_CODE_RE.findall(message)}
    exact_matches = [p for p in all_products if (p.code or "").upper() in mentioned_codes]
    if exact_matches and len(exact_matches) >= limit:
        return exact_matches[:limit]

    norm_msg = strip_accents(message)
    tokens = _extract_tokens(message)
    sizes = [re.sub(r"\s+", "", s.lower()).replace("×", "x") for s in _SIZE_RE.findall(norm_msg)]
    min_price, max_price = extract_budget_range(message)

    scored: list[tuple[float, models.Product]] = []
    exact_ids = {p.id for p in exact_matches}

    for prod in all_products:
        if prod.id in exact_ids:
            scored.append((1000.0, prod))
            continue

        score = 0.0
        haystack = prod.search_text or build_search_text(
            prod.code,
            prod.category,
            prod.line_name,
            prod.sample_name,
            prod.note,
            [v.size for v in prod.variants if v.size],
        )
        cat_norm = strip_accents(prod.category or "")
        line_norm = strip_accents(prod.line_name or "")
        sample_norm = strip_accents(prod.sample_name or "")

        # Category / line phrase boost
        if cat_norm and cat_norm in norm_msg:
            score += 20.0
        if line_norm and line_norm in norm_msg:
            score += 25.0

        # Token matching with field weights
        matched_tokens = 0
        for tok in tokens:
            hit = False
            if tok in cat_norm:
                score += 6.0
                hit = True
            if tok in line_norm:
                score += 5.0
                hit = True
            if tok in sample_norm:
                score += 3.0
                hit = True
            if not hit and tok in haystack:
                score += 1.5
                hit = True
            if hit:
                matched_tokens += 1

        if matched_tokens == 0 and not sizes and min_price is None and max_price is None:
            continue

        # Size boost
        if sizes:
            prod_sizes = [
                re.sub(r"\s+", "", strip_accents(v.size or "")).replace("×", "x")
                for v in prod.variants
                if v.size
            ]
            for sz in sizes:
                if any(sz in ps for ps in prod_sizes):
                    score += 8.0

        # Budget boost / soft filter
        if min_price is not None or max_price is not None:
            prices = [v.price for v in prod.variants if v.price is not None]
            if prices:
                in_range = any(
                    (min_price is None or pr >= min_price)
                    and (max_price is None or pr <= max_price)
                    for pr in prices
                )
                if in_range:
                    score += 7.0
                else:
                    score -= 4.0

        # Slight preference for products that already have an uploaded image URL
        if prod.image_url:
            score += 0.5

        # Penalize products already sent to this customer so "Xem mẫu khác" flips to a fresh sample
        if exclude_codes and (prod.code or "").upper() in exclude_codes:
            score -= 50.0

        if score > 0 or (exclude_codes and (prod.code or "").upper() in exclude_codes and matched_tokens > 0):
            scored.append((score, prod))

    scored.sort(key=lambda item: (-item[0], item[1].code or ""))
    return [prod for _, prod in scored[:limit]]


def format_categories_summary(db: Session, user_id: int) -> str:
    """Compact summary of all available furniture categories when no specific product matched."""
    rows = (
        db.query(models.Product.category_code, models.Product.category)
        .filter_by(user_id=user_id, is_active=True, is_selected=True)
        .all()
    )
    if not rows:
        return ""
    counts: dict[str, tuple[str, int]] = {}
    for code, cat in rows:
        key = code or "KHAC"
        name, cnt = counts.get(key, (cat or key, 0))
        counts[key] = (name, cnt + 1)
    lines = ["DANH MỤC NỘI THẤT HIỆN CÓ CỦA SHOP (hỏi khách muốn xem nhóm nào cụ thể):"]
    for key in sorted(counts):
        name, cnt = counts[key]
        lines.append(f"- {name} ({cnt} mẫu)")
    return "\n".join(lines)


def format_products_for_prompt(products: list[models.Product]) -> str:
    """Format matched products compactly for LLM prompt injection."""
    if not products:
        return ""
    lines = ["DANH SÁCH SẢN PHẨM PHÙ HỢP TRONG KHO (chỉ dùng đúng thông tin này):"]
    for p in products:
        header = f"- [{p.code}] {p.line_name or p.category or 'Sản phẩm'}"
        if p.sample_name:
            header += f" | Mẫu: {p.sample_name}"
        lines.append(header)

        if p.variants:
            v_parts = []
            for v in p.variants:
                size_str = v.size or "tiêu chuẩn"
                v_parts.append(f"{size_str}: {_format_vnd(v.price)}")
            lines.append("  Kích thước & Giá: " + "; ".join(v_parts))
        else:
            lines.append("  Kích thước & Giá: Chưa cập nhật (nhắn khách liên hệ báo giá theo yêu cầu)")

        if p.note:
            lines.append(f"  Ghi chú: {p.note}")
        lines.append(f"  Có ảnh sẵn: {'Có' if p.image_url else 'Chưa có'}")
    return "\n".join(lines)
