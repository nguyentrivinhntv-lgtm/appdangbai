import sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from app import models, product_search, ai_service
from app.routers.products import parse_price_vnd, parse_excel_rows


def test_parse_price_vnd():
    assert parse_price_vnd(3900000) == 3900000
    assert parse_price_vnd("3,900,000") == 3900000
    assert parse_price_vnd("28.000.000đ") == 28000000
    assert parse_price_vnd("") is None
    assert parse_price_vnd(None) is None


def test_extract_budget_range():
    assert product_search.extract_budget_range("dưới 10 triệu") == (None, 10_000_000)
    assert product_search.extract_budget_range("từ 25-30 triệu") == (25_000_000, 30_000_000)
    assert product_search.extract_budget_range("trên 20tr") == (20_000_000, None)
    assert product_search.extract_budget_range("khoảng 15 triệu") == (11_000_000, 19_000_000)
    assert product_search.extract_budget_range("bàn ăn gỗ gõ đỏ") == (None, None)


def test_parse_ai_json_with_product_code():
    raw = '```json\n{"reply": "Dạ mẫu này đẹp lắm", "quick_replies": ["Xem mẫu khác"], "send_product_code": "ba-03-01"}\n```'
    parsed = ai_service._parse_ai_json(raw, [])
    assert parsed["reply"] == "Dạ mẫu này đẹp lắm"
    assert parsed["send_product_code"] == "BA-03-01"

    raw_null = '{"reply": "Chào bạn", "quick_replies": [], "send_product_code": null}'
    parsed_null = ai_service._parse_ai_json(raw_null, ["Tư vấn"])
    assert parsed_null["send_product_code"] is None


def test_search_products_sqlite_roundtrip():
    engine = create_engine("sqlite:///:memory:")
    models.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    user = models.User(email="test@example.com", hashed_password="x")
    db.add(user)
    db.commit()

    excel_path = ROOT_DIR / "CHON_ANH_NOI_THAT.xlsx"
    items = parse_excel_rows(excel_path.read_bytes())
    assert len(items) == 483

    for it in items:
        sizes = [v["size"] for v in it["variants"] if v.get("size")]
        prod = models.Product(
            user_id=user.id,
            code=it["code"],
            category_code=it["category_code"],
            category=it["category"],
            line_name=it["line_name"],
            sample_name=it["sample_name"],
            image_filename=it["image_filename"],
            image_url=f"https://example.com/{it['code']}.jpg" if it["is_selected"] else None,
            note=it["note"],
            is_selected=it["is_selected"],
            is_active=True,
            search_text=product_search.build_search_text(
                it["code"], it["category"], it["line_name"], it["sample_name"], it["note"], sizes
            ),
        )
        for v in it["variants"]:
            prod.variants.append(models.ProductVariant(**v))
        db.add(prod)
    db.commit()

    # Exact code match
    res_code = product_search.search_products(db, user.id, "gửi mình xem mẫu BA-03-01", limit=5)
    assert res_code[0].code == "BA-03-01"

    # Diacritic-insensitive search + budget
    res_ba = product_search.search_products(db, user.id, "ban an go do 8 ghe tam 30 trieu", limit=5)
    assert any(p.category_code == "BA" for p in res_ba)
    ctx = product_search.format_products_for_prompt(res_ba)
    assert "BA-" in ctx

    # Product with missing price (DG-01-04) should not crash and should say Chưa cập nhật / Liên hệ
    res_dg = product_search.search_products(db, user.id, "DG-01-04", limit=5)
    assert res_dg[0].code == "DG-01-04"
    ctx_dg = product_search.format_products_for_prompt(res_dg)
    assert "Chưa cập nhật" in ctx_dg or "Liên hệ" in ctx_dg

    db.close()


if __name__ == "__main__":
    test_parse_price_vnd()
    test_extract_budget_range()
    test_parse_ai_json_with_product_code()
    test_search_products_sqlite_roundtrip()
    print("ALL PRODUCT CATALOG TESTS PASSED!")
