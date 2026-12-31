"""依四類人員總覽對照，把證書歸到職能類別。"""
from __future__ import annotations

ROLES = ("月嫂", "托育保母", "育嬰師", "幼兒管家")

# 層級、類別、各角色門檻。判斷依據對齊總覽對照表。
BOARD_ROWS: list[dict] = [
    {
        "id": "gate_care",
        "level": "共通門檻",
        "name": "托育人員資格（含 4 個月以上嬰幼兒日常照護）",
        "short": "托育人員資格",
        "roles": {"月嫂": "必備", "托育保母": "必備", "育嬰師": "必備", "幼兒管家": "必備"},
    },
    {
        "id": "gate_safety",
        "level": "共通門檻",
        "name": "居家安全與急救意識",
        "short": "居家安全與急救意識",
        "roles": {"月嫂": "必備", "托育保母": "必備", "育嬰師": "必備", "幼兒管家": "必備"},
    },
    {
        "id": "skill_postpartum",
        "level": "能力職能",
        "name": "產後母體照護",
        "short": "產後母體照護",
        "roles": {"月嫂": "必備", "托育保母": "—", "育嬰師": "—", "幼兒管家": "—"},
    },
    {
        "id": "skill_meal",
        "level": "能力職能",
        "name": "月子膳食調理",
        "short": "月子膳食調理",
        "roles": {"月嫂": "必備", "托育保母": "—", "育嬰師": "—", "幼兒管家": "—"},
    },
    {
        "id": "skill_newborn",
        "level": "能力職能",
        "name": "新生兒照護（0～3 個月）",
        "short": "新生兒照護",
        "roles": {"月嫂": "必備", "托育保母": "—", "育嬰師": "—", "幼兒管家": "—"},
    },
    {
        "id": "skill_weaning",
        "level": "能力職能",
        "name": "嬰幼兒飲食與副食品備製",
        "short": "嬰幼兒飲食與副食品備製",
        "roles": {"月嫂": "—", "托育保母": "必備", "育嬰師": "必備", "幼兒管家": "必備"},
    },
    {
        "id": "skill_sensory",
        "level": "能力職能",
        "name": "感覺統整與個差教案規劃",
        "short": "感覺統整與個差教案規劃",
        "roles": {"月嫂": "—", "托育保母": "—", "育嬰師": "必備", "幼兒管家": "—"},
    },
    {
        "id": "skill_cook",
        "level": "能力職能",
        "name": "家庭餐食烹調",
        "short": "家庭餐食烹調",
        "roles": {"月嫂": "—", "托育保母": "—", "育嬰師": "—", "幼兒管家": "必備"},
    },
    {
        "id": "skill_home",
        "level": "能力職能",
        "name": "居家家務與環境管理",
        "short": "居家家務與環境管理",
        "roles": {"月嫂": "不易扣分", "托育保母": "—", "育嬰師": "—", "幼兒管家": "必備"},
    },
    {
        "id": "bonus_license",
        "level": "隱性加分",
        "name": "專業人士執照",
        "short": "專業人士執照",
        "roles": {"月嫂": "加分標記", "托育保母": "加分標記", "育嬰師": "加分標記", "幼兒管家": "加分標記"},
    },
    {
        "id": "bonus_cert",
        "level": "隱性加分",
        "name": "相關專業證量（非執照）",
        "short": "相關專業證量",
        "roles": {"月嫂": "加分標記", "托育保母": "加分標記", "育嬰師": "加分標記", "幼兒管家": "加分標記"},
    },
    {
        "id": "unsorted",
        "level": "尚未歸類",
        "name": "還沒對上類別",
        "short": "還沒對上類別",
        "roles": {"月嫂": "—", "托育保母": "—", "育嬰師": "—", "幼兒管家": "—"},
    },
]

_ROW_BY_ID = {row["id"]: row for row in BOARD_ROWS}

# 先對較具體的類，再落到加分或尚未歸類。
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("gate_safety", ("CPR", "AED", "BLS", "基本救命", "急救", "哈姆立克", "異物梗塞", "居家安全", "嬰兒猝死", "睡眠安全")),
    ("gate_care", (
        "保母人員技術士", "托育人員技術士", "保母技術士", "托育技術士", "保母單一級", "托育單一級",
        "保母證", "托育人員資格", "保母人員專業訓練", "托育人員專業訓練", "保母結業", "托育結業", "126小時",
    )),
    ("skill_meal", ("月子餐", "月子膳食", "月子料理", "產後膳食", "產後料理", "產後飲食", "月子菜單", "發奶")),
    ("skill_postpartum", (
        "產後照護", "產後護理", "產後調理", "產後修復", "產婦照護", "坐月子", "泌乳", "通乳",
        "母乳哺育", "哺乳指導", "骨盆修復", "惡露", "月嫂培訓", "月嫂班", "月子服務",
    )),
    ("skill_weaning", ("副食品", "嬰幼兒飲食", "嬰幼兒營養", "離乳")),
    ("skill_sensory", ("感覺統合", "感覺統整", "個差教案", "教案規劃")),
    ("skill_cook", ("中餐烹調", "西餐烹調", "中餐丙級", "中餐乙級", "中餐葷食", "中餐", "家庭餐食", "烹調技術士", "廚師")),
    ("skill_home", ("家務", "環境管理", "居家清潔", "收納")),
    ("skill_newborn", ("新生兒", "嬰兒照護", "嬰兒護理", "嬰兒按摩", "臍帶", "月子中心新生兒")),
    ("bonus_license", ("護理師", "護士", "醫師", "營養師", "物理治療", "職能治療", "語言治療", "執照", "師證書")),
    ("bonus_cert", ("結業", "研習", "訓練", "證書", "證照", "合格")),
]


def board_rows() -> list[dict]:
    return [dict(row) for row in BOARD_ROWS]


def category_meta(category_id: str) -> dict:
    return dict(_ROW_BY_ID.get(category_id) or _ROW_BY_ID["unsorted"])


FIXED_SHORT_NAMES = tuple(
    str(row.get("short") or "")
    for row in BOARD_ROWS
    if row.get("id") != "unsorted" and row.get("short")
)

_RULE_WORDS = {category_id: words for category_id, words in _RULES}


def category_guide_text() -> str:
    """給判讀模型用的類別名與描述。"""
    lines = []
    for row in BOARD_ROWS:
        short = str(row.get("short") or "")
        name = str(row.get("name") or "")
        level = str(row.get("level") or "")
        words = _RULE_WORDS.get(str(row.get("id") or ""), ())
        desc = name if name == short else f"{name}"
        hint = "、".join(words) if words else "對不上其他類時才用"
        lines.append(f"- {short}：{desc}。層級：{level}。相關內容：{hint}")
    return "\n".join(lines)


def category_short_name(category_id: str) -> str:
    meta = category_meta(category_id)
    short = str(meta.get("short") or "")
    return short if short in FIXED_SHORT_NAMES else ""


def valid_category(category_id: str) -> bool:
    return category_id in _ROW_BY_ID


def classify_cert(*parts: str) -> str:
    text = " ".join(str(part or "") for part in parts).upper()
    if not text.strip():
        return "unsorted"
    for category_id, keywords in _RULES:
        for word in keywords:
            if word.upper() in text:
                return category_id
    return "unsorted"


def sort_key_issued(issued_on: str) -> str:
    digits = "".join(ch for ch in str(issued_on or "") if ch.isdigit())
    return digits.ljust(8, "0")
