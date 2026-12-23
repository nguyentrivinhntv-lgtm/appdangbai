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
            if reply:
                return {"reply": reply, "quick_replies": quick_replies}
    except ValueError:
        pass
    return {"reply": cleaned or "Cảm ơn bạn đã liên hệ! Shop sẽ hỗ trợ bạn ngay nhé.", "quick_replies": fallback_quick_replies[:3]}


def _build_instruction(system_prompt: Optional[str], source: str, commenter_name: Optional[str]) -> str:
    base = (system_prompt or DEFAULT_SYSTEM_PROMPT).strip()
    channel = "tin nhắn Messenger" if source == "messenger" else "bình luận bài viết Facebook"
    name = (commenter_name or "bạn").strip()
    return (
        f"{base}\n\n"
        f"Bạn đang trả lời {channel} của khách tên '{name}'. "
        "CHỈ trả về JSON hợp lệ theo đúng cấu trúc sau (không thêm văn bản ngoài JSON):\n"
        '{"reply": "câu trả lời ngắn gọn tiếng Việt", "quick_replies": ["gợi ý 1", "gợi ý 2", "gợi ý 3"]}\n'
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
) -> dict:
    provider_norm = (provider or "gemini").lower()
    if provider_norm != "ollama" and (not api_key or not api_key.strip()):
        raise AIServiceError("Chưa cấu hình API Key AI.")

    instruction = _build_instruction(system_prompt, source, commenter_name)
    fb_qr = [q.strip()[:20] for q in (fallback_quick_replies or []) if q.strip()]
    default_base, default_model = PROVIDER_DEFAULTS.get(provider_norm, ("https://api.openai.com/v1", "gpt-4o-mini"))
    model_name = (model or ("gemini-2.5-flash" if provider_norm == "gemini" else default_model)).strip()

    try:
        if provider_norm == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            r = httpx.post(
                url,
                params={"key": api_key.strip()},
                json={
                    "system_instruction": {"parts": [{"text": instruction}]},
                    "contents": [{"role": "user", "parts": [{"text": user_message}]}],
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
                    {"role": "user", "content": user_message},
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
