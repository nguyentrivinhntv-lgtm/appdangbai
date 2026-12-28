import json
import re
from typing import Optional
import httpx


class AIServiceError(Exception):
    pass


DEFAULT_SYSTEM_PROMPT = (
    "Bạn là trợ lý chăm sóc khách hàng của shop trên Facebook. "
    "Hãy trả lời ngắn gọn, lịch sự, tự nhiên bằng tiếng Việt."
)


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _parse_ai_json(raw_text: str, fallback_quick_replies: list[str]) -> dict:
    cleaned = _strip_code_fences(raw_text)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            reply = str(parsed.get("reply") or "").strip()
            qr = parsed.get("quick_replies")
            if isinstance(qr, list):
                quick_replies = [str(x).strip()[:20] for x in qr if str(x).strip()][:3]
            else:
                quick_replies = fallback_quick_replies[:3]
            raw_codes = parsed.get("send_product_codes")
            send_product_codes: list[str] = []
            if isinstance(raw_codes, list):
                for item in raw_codes:
                    c = str(item or "").strip().upper()
                    if c and c.lower() not in ("null", "none", "n/a") and c not in send_product_codes:
                        send_product_codes.append(c)
                        if len(send_product_codes) >= 3:
                            break
            if not send_product_codes:
                raw_code = parsed.get("send_product_code")
                if raw_code and str(raw_code).strip().lower() not in ("null", "none", "n/a", ""):
                    send_product_codes = [str(raw_code).strip().upper()]

            if reply:
                return {
                    "reply": reply,
                    "quick_replies": quick_replies,
                    "send_product_codes": send_product_codes,
                    "send_product_code": send_product_codes[0] if send_product_codes else None,
                }
    except ValueError:
        pass
    return {
        "reply": cleaned or "Cảm ơn bạn đã liên hệ! Shop sẽ hỗ trợ bạn ngay nhé.",
        "quick_replies": fallback_quick_replies[:3],
        "send_product_codes": [],
        "send_product_code": None,
    }


def _build_instruction(
    system_prompt: Optional[str],
    source: str,
    commenter_name: Optional[str],
    product_context: Optional[str] = None,
) -> str:
    base = (system_prompt or DEFAULT_SYSTEM_PROMPT).strip()
    channel = "tin nhắn Messenger" if source == "messenger" else "bình luận bài viết Facebook"
    name = (commenter_name or "bạn").strip()
    catalog_block = ""
    if product_context and product_context.strip():
        catalog_block = (
            f"\n\n{product_context.strip()}\n\n"
            "QUY TẮC TƯ VẤN SẢN PHẨM:\n"
            "- CHỈ báo tên mẫu, mã sản phẩm, loại gỗ, kích thước và giá đúng như danh sách ở trên, TUYỆT ĐỐI không tự bịa mẫu, mã (như P001) hay giá.\n"
            "- KHI ĐÃ CÓ SẢN PHẨM KHỚP TRONG DANH SÁCH: BẮT BUỘC gửi ngay 2 đến 3 ảnh qua `send_product_codes` (chọn các mẫu ghi 'Có ảnh sẵn: Có'), KHÔNG hỏi vòng vo rồi mới gửi ảnh.\n"
            "- VĂN PHONG GIAO TIẾP TỰ NHIÊN: Tuyệt đối KHÔNG liệt kê kiểu bảng khô khan có dấu '|' (như 'Mã: ... | Tên mẫu: ... | Giá: ...'). Hãy viết như nhân viên tư vấn đang nhắn tin thật với khách, ngắn gọn, ấm áp, dễ đọc (mỗi mẫu 1–2 dòng tự nhiên kèm mã trong ngoặc, loại gỗ, kích thước, điểm nổi bật và giá tiền).\n"
            "- Sau khi gửi ảnh mới hỏi ngắn 1 câu ở cuối: anh/chị thích mẫu nào để em chốt, hoặc cần kích thước / chất liệu gỗ / tầm giá khoảng bao nhiêu để em lọc thêm mẫu khác cho mình nhé.\n"
            "- Nếu khách nói chưa ưng / không thích: hỏi nhẹ nhàng thêm kích thước, loại gỗ, tầm giá khách muốn và gửi tiếp 2-3 ảnh mẫu mới."
        )
    else:
        catalog_block = (
            "\n\nLƯU Ý QUAN TRỌNG: Chưa có sản phẩm cụ thể nào khớp với câu hỏi này. "
            "TUYỆT ĐỐI KHÔNG tự bịa tên sản phẩm, mã sản phẩm (như P001), kích thước hay giá. "
            "Hãy hỏi khách quan tâm sản phẩm gì (tủ thờ, tủ áo, bàn ăn, giường ngủ, salon, kệ tivi...), kích thước, loại gỗ và tầm giá bao nhiêu, và đặt send_product_codes là []."
        )
    return (
        f"{base}{catalog_block}\n\n"
        f"Bạn đang trả lời {channel} của khách tên '{name}'. "
        "CHỈ trả về JSON hợp lệ theo đúng cấu trúc sau (không thêm văn bản ngoài JSON):\n"
        '{"reply": "câu trả lời tiếng Việt đầy đủ thông tin sản phẩm", "quick_replies": ["gợi ý 1", "gợi ý 2", "gợi ý 3"], '
        '"send_product_codes": ["MÃ_1", "MÃ_2", "MÃ_3"]}\n'
        "Mỗi mục trong quick_replies phải ngắn gọn tối đa 20 ký tự."
    )


PROVIDER_DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "ollama": ("http://localhost:11434/v1", "llama3.2"),
}


def generate_chatbot_reply(
    provider: str,
    api_key: str,
    model: str,
    system_prompt: Optional[str],
    user_message: str,
    source: str = "messenger",
    commenter_name: Optional[str] = None,
    api_base_url: Optional[str] = None,
    fallback_quick_replies: Optional[list[str]] = None,
    product_context: Optional[str] = None,
    chat_history: Optional[list[dict]] = None,
) -> dict:
    provider_norm = (provider or "gemini").lower()
    if provider_norm != "ollama" and (not api_key or not api_key.strip()):
        raise AIServiceError("Chưa cấu hình API Key AI.")

    instruction = _build_instruction(system_prompt, source, commenter_name, product_context=product_context)
    fb_qr = [q.strip()[:20] for q in (fallback_quick_replies or []) if q.strip()]
    default_base, default_model = PROVIDER_DEFAULTS.get(provider_norm, ("https://api.openai.com/v1", "gpt-4o-mini"))
    model_name = (model or ("gemini-2.5-flash" if provider_norm == "gemini" else default_model)).strip()

    try:
        history_block = ""
        if chat_history:
            hist_lines = []
            for turn in chat_history[-6:]:
                u_txt = (turn.get("user") or "").strip()
                b_txt = (turn.get("bot") or "").strip()
                if u_txt:
                    hist_lines.append(f"Khách: {u_txt}")
                if b_txt:
                    hist_lines.append(f"Shop: {b_txt[:220]}")
            if hist_lines:
                history_block = "LỊCH SỬ CHAT GẦN NHẤT (để hiểu ngữ cảnh khách nói 'mẫu khác', 'không thích', 'chốt mẫu 2'...):\n" + "\n".join(hist_lines) + "\n\n"

        full_user_message = f"{history_block}Tin nhắn mới nhất của khách: {user_message}" if history_block else user_message

        if provider_norm == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            r = httpx.post(
                url,
                params={"key": api_key.strip()},
                json={
                    "system_instruction": {"parts": [{"text": instruction}]},
                    "contents": [{"role": "user", "parts": [{"text": full_user_message}]}],
                    "generationConfig": {
                        "temperature": 0.4,
                        "responseMimeType": "application/json",
                    },
                },
                timeout=30,
            )
            data = r.json()
            if r.status_code >= 400 or "error" in data:
                err = data.get("error", {})
                msg = err.get("message", r.text[:200]) if isinstance(err, dict) else str(err)
                raise AIServiceError(f"Gemini error ({r.status_code}): {msg}")
            candidates = data.get("candidates") or []
            if not candidates:
                raise AIServiceError("Gemini không trả về phản hồi.")
            parts = ((candidates[0].get("content") or {}).get("parts") or [])
            raw_text = "".join(p.get("text", "") for p in parts)
            return _parse_ai_json(raw_text, fb_qr)

        # OpenAI or OpenAI-compatible (Groq / DeepSeek / OpenRouter / Ollama / custom)
        base = (api_base_url or default_base).rstrip("/")
        if not base.endswith("/chat/completions"):
            url = f"{base}/chat/completions"
        else:
            url = base

        headers = {"Content-Type": "application/json"}
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

        r = httpx.post(
            url,
            headers=headers,
            json={
                "model": model_name,
                "temperature": 0.4,
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": full_user_message},
                ],
            },
            timeout=30,
        )
        data = r.json()
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            msg = err.get("message", r.text[:200]) if isinstance(err, dict) else str(err)
            raise AIServiceError(f"AI API error ({r.status_code}): {msg}")
        choices = data.get("choices") or []
        if not choices:
            raise AIServiceError("AI API không trả về phản hồi.")
        raw_text = ((choices[0].get("message") or {}).get("content") or "")
        return _parse_ai_json(raw_text, fb_qr)
    except AIServiceError:
        raise
    except Exception as e:
        raise AIServiceError(f"Không gọi được API AI: {e}")


def generate_text(
    provider: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    api_base_url: Optional[str] = None,
) -> str:
    provider_norm = (provider or "gemini").lower()
    if provider_norm != "ollama" and (not api_key or not api_key.strip()):
        raise AIServiceError("Chưa cấu hình API Key AI.")

    default_base, default_model = PROVIDER_DEFAULTS.get(
        provider_norm,
        ("https://api.openai.com/v1", "gpt-4o-mini"),
    )
    model_name = (
        model or ("gemini-2.5-flash" if provider_norm == "gemini" else default_model)
    ).strip()

    try:
        if provider_norm == "gemini":
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent"
            )
            response = httpx.post(
                url,
                params={"key": api_key.strip()},
                json={
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.7},
                },
                timeout=30,
            )
            data = response.json()
            if response.status_code >= 400 or "error" in data:
                err = data.get("error", {})
                msg = err.get("message", response.text[:200]) if isinstance(err, dict) else str(err)
                raise AIServiceError(f"Gemini error ({response.status_code}): {msg}")
            candidates = data.get("candidates") or []
            if not candidates:
                raise AIServiceError("Gemini không trả về phản hồi.")
            parts = ((candidates[0].get("content") or {}).get("parts") or [])
            text = "".join(part.get("text", "") for part in parts).strip()
            if not text:
                raise AIServiceError("Gemini không trả về nội dung.")
            return text

        base = (api_base_url or default_base).rstrip("/")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        response = httpx.post(
            url,
            headers=headers,
            json={
                "model": model_name,
                "temperature": 0.7,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=30,
        )
        data = response.json()
        if response.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            msg = err.get("message", response.text[:200]) if isinstance(err, dict) else str(err)
            raise AIServiceError(f"AI API error ({response.status_code}): {msg}")
        choices = data.get("choices") or []
        if not choices:
            raise AIServiceError("AI API không trả về phản hồi.")
        text = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise AIServiceError("AI API không trả về nội dung.")
        return text
    except AIServiceError:
        raise
    except Exception as exc:
        raise AIServiceError(f"Không gọi được API AI: {exc}")


_VN_PHONE_RE = re.compile(r"(?:\+84|0)(?:3|5|7|8|9)\d[\d\s.\-]{7,10}")
_ORDER_KEYWORDS = (
    "chốt", "chot", "đặt", "dat hang", "lấy mình", "lay minh", "lấy em", "lay em",
    "lấy cho", "lay cho", "lấy 1", "lấy 2", "lấy 3", "lấy 4", "lấy 5",
    "mua 1", "mua 2", "mua 3", "ship cho", "giao cho", "giao về", "lên đơn",
    "len don", "order", "ib chốt", "lấy áo", "lấy quần", "lấy váy", "lấy set",
)


def _extract_phone(text: str) -> Optional[str]:
    match = _VN_PHONE_RE.search(text or "")
    if not match:
        return None
    digits = re.sub(r"[^\d+]", "", match.group(0))
    if digits.startswith("+84"):
        digits = "0" + digits[3:]
    if 10 <= len(digits) <= 11:
        return digits
    return None


def detect_order_intent_heuristic(message: str) -> dict:
    """Fast fallback detector for Vietnamese purchase-confirmation comments/messages."""
    text = (message or "").strip()
    lower = text.lower()
    phone = _extract_phone(text)
    has_kw = any(kw in lower for kw in _ORDER_KEYWORDS)
    # Ignore pure price questions like "giá bao nhiêu?" unless they also give a phone number or say chốt
    is_pure_question = ("?" in text or "bao nhiêu" in lower or "gia sao" in lower or "báo giá" in lower) and not phone and "chốt" not in lower and "chot" not in lower

    if is_pure_question or (not has_kw and not phone):
        return {"is_order": False}

    qty = 1
    qty_match = re.search(r"(?:chốt|chot|lấy|lay|đặt|dat|mua|ship|giao)\s*(?:mình|em|anh|chị|cho)?\s*(\d{1,3})\b", lower)
    if qty_match:
        try:
            qty = max(1, min(int(qty_match.group(1)), 999))
        except ValueError:
            qty = 1

    return {
        "is_order": True,
        "product_summary": text[:200],
        "quantity": qty,
        "phone": phone,
        "address": None,
        "confidence": "high" if (has_kw and phone) else "medium",
        "detected_by": "keyword",
    }


def detect_order_intent_ai(
    provider: str,
    api_key: str,
    model: str,
    user_message: str,
    source: str = "comment",
    commenter_name: Optional[str] = None,
    api_base_url: Optional[str] = None,
) -> dict:
    """Use AI to detect whether a comment/message confirms a purchase and extract order details."""
    channel = "tin nhắn Messenger" if source == "messenger" else "bình luận Facebook"
    system_prompt = (
        "Bạn là hệ thống phân loại và trích xuất đơn hàng cho shop bán hàng tại Việt Nam. "
        f"Hãy đọc {channel} của khách và xác định khách có CHỐT MUA HÀNG / ĐẶT ĐƠN / LẤY HÀNG hay không.\n"
        "- Chỉ đặt is_order=true khi khách thể hiện rõ ý định mua/chốt/đặt/lấy hàng hoặc để lại SĐT/địa chỉ để giao.\n"
        "- Các câu hỏi giá, hỏi size, chào hỏi, khen đẹp, chấm '.' => is_order=false.\n"
        "CHỈ trả về JSON hợp lệ đúng cấu trúc sau (không thêm văn bản ngoài JSON):\n"
        '{"is_order": true/false, "product_summary": "mô tả ngắn sản phẩm/mẫu/size/màu hoặc null", '
        '"quantity": 1, "phone": "số điện thoại nếu có hoặc null", '
        '"address": "địa chỉ giao hàng nếu có hoặc null", '
        '"confidence": "high"|"medium"|"low"}'
    )
    user_prompt = f"Khách hàng: {commenter_name or 'Khách'}\nNội dung: {user_message.strip()}"
    raw = generate_text(
        provider=provider,
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        api_base_url=api_base_url,
    )
    cleaned = _strip_code_fences(raw)
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            return {"is_order": False}
        is_order = bool(parsed.get("is_order"))
        if not is_order:
            return {"is_order": False}
        raw_qty = parsed.get("quantity")
        try:
            qty = max(1, min(int(raw_qty), 999)) if raw_qty is not None else 1
        except (TypeError, ValueError):
            qty = 1
        phone = str(parsed.get("phone")).strip() if parsed.get("phone") else _extract_phone(user_message)
        if phone and phone.lower() in ("null", "none", "n/a"):
            phone = None
        address = str(parsed.get("address")).strip() if parsed.get("address") else None
        if address and address.lower() in ("null", "none", "n/a"):
            address = None
        product = str(parsed.get("product_summary")).strip() if parsed.get("product_summary") else None
        if product and product.lower() in ("null", "none", "n/a"):
            product = None
        conf = str(parsed.get("confidence") or "medium").lower()
        if conf not in ("high", "medium", "low"):
            conf = "medium"
        return {
            "is_order": True,
            "product_summary": product or user_message.strip()[:200],
            "quantity": qty,
            "phone": phone,
            "address": address,
            "confidence": conf,
            "detected_by": "ai",
        }
    except ValueError:
        return detect_order_intent_heuristic(user_message)
