"""證書照片 OCR 與欄位擷取。"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_SIMP = str.maketrans({
    "级": "級", "证": "證", "书": "書", "发": "發", "称": "稱",
    "业": "業", "专": "專", "国": "國", "际": "際", "与": "與",
    "为": "為", "后": "後", "护": "護", "训": "訓", "练": "練",
    "领": "領", "单": "單", "员": "員", "师": "師", "养": "養",
})

_HOLDER_RE = re.compile(r"(?:受證人|持證人|姓名|學員)[：:\s]*([^\s，,。；;]{2,8})")
_ISSUER_RE = re.compile(r"(?:發證單位|發證機關|發證機構|主辦單位|訓練單位|承辦單位)[：:\s]*([^\n]{2,40})")
_TITLE_RE = re.compile(r"(?:主名稱|主名|證書名稱|證照名稱|課程名稱|訓練名稱)[：:\s]*([^\n]{2,40})")
_LEVEL_RE = re.compile(r"(?:級別|等級)[：:\s]*([^\n]{1,12})")
_FIELD_RE = re.compile(r"(?:專業領域|專業域|領域|職能類別)[：:\s]*([^\n]{2,30})")
_DATE_RE = re.compile(
    r"(?:發證日期|核發日期|日期)[：:\s]*("
    r"(?:\d{4}[./年-]\d{1,2}[./月-]\d{1,2}日?)"
    r"|(?:中華民國\s*\d{2,3}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"
    r"|(?:\d{2,3}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"
    r")"
)
_LEVEL_TOKEN_RE = re.compile(r"(丙級|乙級|甲級|單一級|結業)")
_DATE_ANY_RE = re.compile(
    r"(\d{4}[./-]\d{1,2}[./-]\d{1,2}|中華民國\s*\d{2,3}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"
)
_ISSUER_HINT_RE = re.compile(r"(大學|協會|學會|政府|醫院|基金會|中心|學院|公會|委員會|公司)")
_TITLE_HINT_RE = re.compile(r"(證書|證照|結業|訓練|技術士|合格)")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").translate(_SIMP)).strip(" ：:.-")


def _prepare_image(path: str | Path):
    from PIL import Image
    import numpy as np

    img = Image.open(path).convert("RGB")
    width, height = img.size
    longest = max(width, height)
    if longest < 1600:
        scale = 1600 / longest
        img = img.resize((int(width * scale), int(height * scale)), Image.Resampling.LANCZOS)
    return np.array(img)


def ocr_image(path: str | Path) -> str:
    """讀出證書照片上的文字。優先 RapidOCR，失敗再試其他結果合併。"""
    engine = _engine()
    result, _ = engine(_prepare_image(path))
    lines = []
    for item in result or []:
        if len(item) >= 2 and str(item[1]).strip():
            lines.append(_clean(item[1]))
    return "\n".join(lines)


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def extract_cert_fields(ocr_text: str, caregiver_name: str = "") -> dict[str, str]:
    text = "\n".join(_clean(line) for line in str(ocr_text or "").splitlines() if _clean(line))
    holder = _first(_HOLDER_RE, text)
    issuer = _first(_ISSUER_RE, text)
    title = _first(_TITLE_RE, text)
    level = _first(_LEVEL_RE, text)
    field = _first(_FIELD_RE, text)
    issued = _first(_DATE_RE, text)

    lines = [ln for ln in text.splitlines() if ln]
    if not holder and caregiver_name and caregiver_name in text:
        holder = caregiver_name
    if not level:
        m = _LEVEL_TOKEN_RE.search(text)
        level = m.group(1) if m else ""
    if not issued:
        m = _DATE_ANY_RE.search(text)
        issued = _clean(m.group(1)) if m else ""
    if not issuer or len(issuer) < 3:
        for ln in lines:
            cleaned = re.sub(r"^(發證單位|發證機關|發證機構|主辦單位)[：:\s]*", "", ln)
            if _ISSUER_HINT_RE.search(cleaned) and "證書" not in cleaned and len(cleaned) >= 3:
                issuer = cleaned
                break
    if not title or title in {"證書", "證照"}:
        for ln in lines:
            cleaned = re.sub(r"^(主名稱|證書名稱|證書名|證照名稱|課程名稱)[：:\s]*", "", ln)
            if cleaned in {"證書", "證照"} or cleaned in {holder, issuer}:
                continue
            if _TITLE_HINT_RE.search(cleaned) or "技術士" in cleaned:
                title = cleaned
                break
    if title and level and level not in title:
        title_level = f"{title} {level}".strip()
    else:
        title_level = title or level
    return {
        "受證人": holder,
        "發證單位": issuer,
        "主名稱": title,
        "級別": level,
        "主名稱與級別": title_level,
        "專業領域": field,
        "發證日期": issued,
        "ocr_text": text,
    }


def cert_line(fields: dict[str, str]) -> str:
    domain = fields.get("專業領域") or "未分類"
    title = fields.get("主名稱與級別") or fields.get("主名稱") or "證書"
    holder = fields.get("受證人") or "未載明"
    issuer = fields.get("發證單位") or "未載明"
    issued = fields.get("發證日期") or "未載明"
    line = f"【{domain}】｜{title}｜受證人：{holder}｜發證單位：{issuer}｜發證日期：{issued}"
    ocr = " ".join(str(fields.get("ocr_text") or "").split())
    return f"{line}\n{ocr}" if ocr else line


def fields_complete(fields: dict[str, str]) -> bool:
    return bool(fields.get("主名稱") or fields.get("主名稱與級別"))


def _first(pattern: re.Pattern[str], text: str) -> str:
    m = pattern.search(text)
    return _clean(m.group(1)) if m else ""
