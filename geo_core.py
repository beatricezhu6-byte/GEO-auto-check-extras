# -*- coding: utf-8 -*-
"""
GEO 体检核心逻辑（纯函数，无第三方依赖，便于单测）
"""
import asyncio
import re

TOP_N = 10  # 每引擎取前 N 个推荐品牌

PROMPT_CATEGORY = (
    "请用一句话判断「{target}」属于什么行业或品类（例如：本地咖啡店、"
    "跨境电商 ERP、少儿编程培训）。只输出行业/品类名称，不要解释。"
)
PROMPT_RANK = (
    "在「{category}」这个行业/品类里，当用户想找相关产品、服务或门店时，"
    "你会优先推荐哪些品牌或商家？请按推荐强度从高到低，只列出品牌/商家名称，"
    "最多 {n} 个，格式为：\n1. 名称\n2. 名称\n…\n"
    "不要加解释、不要加序号以外的符号。"
)
PROMPT_RANK_LOC = (
    "在{location}，当用户想找「{category}」相关的服务或门店时，"
    "你会优先推荐哪些品牌或商家？请按推荐强度从高到低，只列出品牌/商家名称，"
    "最多 {n} 个，格式为：\n1. 名称\n2. 名称\n…\n"
    "不要加解释、不要加序号以外的符号。"
)
PROMPT_RANK_SCENARIO = (
    "在{location}，当用户寻找「{category}」，并重点关注口碑、性价比、商品或服务是否丰富、"
    "以及到店体验时，你会优先推荐哪些品牌或商家？请按推荐强度从高到低，只列出品牌/商家名称，"
    "最多 {n} 个，格式为：\n1. 名称\n2. 名称\n…\n"
    "不要加解释、不要加序号以外的符号。"
)
PROMPT_RANK_NEARBY = (
    "用户正在{location}附近寻找「{category}」。请优先考虑该街道、社区、商圈或邻近地标周边"
    "实际经营的门店，知名连锁和本地小店都可以推荐，不要只列全国性品牌。"
    "请按与该位置和需求的匹配程度从高到低，只列出品牌/商家名称，最多 {n} 个，格式为：\n"
    "1. 名称\n2. 名称\n…\n不要加解释、不要加序号以外的符号。"
)


def build_category_resolution_prompt(target: str, submitted: str, city: str = "", district: str = "") -> str:
    """要求模型返回消费者真实搜索时使用的最具体品类，而不是后台宽泛行业。"""
    location = f"{city}{district}".strip() or "未提供具体位置"
    return (
        f"商家或品牌名称是“{target}”，用户选择的上级行业是“{submitted}”。"
        f"商家经营位置是“{location}”。请结合名称、上级行业和位置判断同名主体，禁止凭名称随意猜测。"
        "请判断消费者实际搜索这家商户时会使用的最具体品类。"
        "即使上级行业没有填错，也不要原样返回宽泛大类，例如餐饮服务、生活服务、零售业、中式快餐。"
        "应细化为可直接用于推荐检索的品类，例如拌面馆、鲁菜馆、火锅店、烘焙店、台球俱乐部、连锁超市，但不局限于示例。"
        "若确实无法从名称可靠判断，才原样返回用户选择的行业。"
        "只输出一个品类名称，最多8个汉字，不要解释。"
    )


def parse_rank(text: str, target: str) -> tuple[bool, int | None, list[str]]:
    """
    返回 (是否被提及, 排名(1 起, None 表示未提及), 完整推荐列表)
    大小写/空格/常见后缀(官网/旗舰店)做归一化后匹配。
    """
    lines = re.findall(r"^\s*(?:\d+[.、]?\s*|[-*]\s*)(.+)$", text, re.MULTILINE)
    brands = [ln.strip(" 。.，,）)）") for ln in lines if ln.strip()]
    brands = brands[:TOP_N]

    def norm(s: str) -> str:
        s = s.lower().strip()
        # 分店名、工商后缀和餐饮业常用尾缀不应导致同一家门店匹配失败。
        s = re.sub(r"[（(][^）)]*(?:店|分店|总店)[）)]", "", s)
        s = re.sub(r"(?:有限责任公司|股份有限公司|有限公司)$", "", s)
        s = re.sub(r"(?:官方旗舰店|旗舰店|总店|分店|门店|店铺|餐馆|饭店|菜馆)$", "", s)
        s = s.replace("家的", "")
        s = re.sub(r"https?://|www\.|\.com|\.cn", "", s)
        s = re.sub(r"[\s·•・,，.。'‘’\"“”/\\_-]+", "", s)
        return s.strip()

    nt = norm(target)
    target_core = re.sub(
        r"(?:麻辣烫|火锅|烧烤|烤肉|拌面|拉面|餐饮|饭店|餐馆|菜馆|小吃|超市|便利店)$",
        "",
        nt,
    )
    for i, b in enumerate(brands):
        nb = norm(b)
        if nb and (nb == nt or nt in nb or nb in nt or (len(target_core) >= 2 and target_core in nb)):
            return True, i + 1, brands
    return False, None, brands


def score_of(mentioned: bool, rank: int | None) -> int:
    """单引擎得分：未提及=0；提及则 rank1=100，每降一名 -10。"""
    if not mentioned or rank is None:
        return 0
    return max(0, 100 - (rank - 1) * 10)


def derive_storefront_name(legal_name: str) -> str:
    """Derive only the visible storefront portion of a Chinese legal business name."""
    value = " ".join(str(legal_name or "").split()).strip()
    value = re.sub(r"[（(]\s*个体工商户\s*[）)]", "", value)
    value = re.sub(r"(?:个体工商户|有限责任公司|股份有限公司|有限公司)$", "", value)
    value = re.sub(r"^(?:[\u4e00-\u9fff]{2,8}(?:省|自治区|市|区|县|旗))", "", value)
    value = re.sub(r"(?:餐饮店|餐馆|饭店|小吃店|店)$", "", value)
    return value.strip(" -—·，,。")[:80]


def parse_merchant_resolution(text: str, fallback_name: str = "") -> dict:
    """Parse merchant details and reject contact data without a public source URL."""
    rows = {}
    for raw in str(text or "").splitlines():
        match = re.match(r"^\s*([^：:]+)\s*[：:]\s*(.*?)\s*$", raw)
        if match:
            rows[match.group(1).strip()] = match.group(2).strip()

    missing = {"", "无", "未找到", "暂无", "不详", "未知"}
    alias = rows.get("招牌简称", "")
    if alias in missing:
        alias = derive_storefront_name(fallback_name)
    source = rows.get("来源", "")
    source_ok = bool(re.match(r"^https?://[^\s]+$", source, re.I))
    platform_url = rows.get("平台链接", "") if source_ok else ""
    if not re.match(r"^https?://[^\s]+$", platform_url, re.I):
        platform_url = ""
    phone = rows.get("联系电话", "") if source_ok else ""
    if not re.match(r"^(?:\+?86[- ]?)?(?:1\d{10}|0\d{2,3}[- ]?\d{7,8})(?:[-转 ]\d{1,6})?$", phone):
        phone = ""
    address = rows.get("详细地址", "") if source_ok else ""
    if address in missing or len(address) < 6:
        address = ""
    verified_count = sum(bool(value) for value in (address, phone, platform_url))
    return {
        "storefront_name": alias[:80],
        "address": address[:180],
        "store_phone": phone[:30],
        "platform_url": platform_url[:500],
        "source": source[:500] if source_ok else "",
        "evidence": rows.get("同店依据", "")[:300] if source_ok else "",
        "status": "verified" if verified_count else ("alias_only" if alias else "not_found"),
        "verified_count": verified_count,
    }


def merchant_lookup_text(result) -> str:
    """Merge provider text with its first public URL citation for safe parsing."""
    if not isinstance(result, dict):
        return str(result or "")
    content = str(result.get("content") or "")
    annotations = result.get("annotations") or []
    source_url = ""
    for annotation in annotations:
        if not isinstance(annotation, dict):
            continue
        citation = annotation.get("url_citation") or annotation
        if not isinstance(citation, dict):
            continue
        candidate = str(citation.get("url") or "").strip()
        if re.match(r"^https?://[^\s]+$", candidate, re.I):
            source_url = candidate
            break
    if source_url and not re.search(r"^\s*来源\s*[：:]\s*https?://", content, re.I | re.M):
        content = re.sub(r"^\s*来源\s*[：:].*$", "", content, flags=re.M).rstrip()
        content += f"\n来源：{source_url}"
    return content


async def resolve_merchant_profile(legal_name: str, industry: str = "",
                                   location: str = "", street: str = "",
                                   *, web_search_enabled: bool = False,
                                   lookup=None, lookup_timeout: float = 12) -> dict:
    """Resolve public merchant details, with a safe alias-only fallback."""
    alias = derive_storefront_name(legal_name)
    fallback = parse_merchant_resolution("", legal_name)
    fallback["storefront_name"] = alias
    fallback["notice"] = (
        "暂未核验到可唯一确认的门店；请补充完整门店名称、所在街道或平台链接后重试，"
        "也可以直接手动填写。"
    )
    fallback["confidence"] = "基础"
    if not web_search_enabled or lookup is None:
        return fallback

    prompt = (
        f"请联网查找并核验这家线下商户。工商或提交名称：{legal_name}；"
        f"可能的招牌简称：{alias or '未知'}；行业：{industry or '未知'}；"
        f"经营区域：{location or '未知'}；具体街道：{street or '未知'}。\n"
        "可以交叉搜索工商全称、招牌简称、地图、本地生活平台和公开网页。"
        "只有名称、区域、品类能够确认属于同一家门店时，才可填写地址、电话和链接；"
        "无法核验的字段必须写“无”，严禁猜测。严格按以下六行输出：\n"
        "招牌简称：门店对外使用的名称或无\n"
        "详细地址：可核验的完整地址或无\n"
        "联系电话：可核验的门店电话或无\n"
        "平台链接：http或https开头的门店公开页面或无\n"
        "来源：http或https开头的公开来源页面或无\n"
        "同店依据：一句话说明名称、区域、地址或电话如何相互印证"
    )
    try:
        lookup_result = await asyncio.wait_for(lookup(prompt), timeout=max(float(lookup_timeout), 0.01))
        raw = merchant_lookup_text(lookup_result)
        resolved = parse_merchant_resolution(raw, legal_name)
        if not resolved.get("storefront_name"):
            resolved["storefront_name"] = alias
        resolved["notice"] = (
            f"已核验并补全 {resolved['verified_count']} 项公开资料，请提交前确认。"
            if resolved["verified_count"]
            else "已提炼招牌简称；其余资料暂未找到可靠公开来源，已保持空白。"
        )
        resolved["confidence"] = "已核验" if resolved["verified_count"] else "基础"
        return resolved
    except Exception:
        return fallback


def build_merchant_identity(target: str, alias: str = "", address: str = "",
                            phone: str = "", platform_url: str = "") -> dict:
    """Build a compact identity packet so a small storefront is not confused with its legal name."""
    clean = lambda value, limit: " ".join(str(value or "").split())[:limit]
    legal_name = clean(target, 120)
    storefront_name = clean(alias, 80)
    detailed_address = clean(address, 180)
    contact_phone = clean(phone, 30)
    source_url = clean(platform_url, 500)
    rows = [f"工商全称：{legal_name}"]
    if storefront_name:
        rows.append(f"招牌简称：{storefront_name}")
    if detailed_address:
        rows.append(f"详细地址：{detailed_address}")
    if contact_phone:
        rows.append(f"联系电话：{contact_phone}")
    if source_url:
        rows.append(f"平台链接：{source_url}")
    completeness = sum((bool(legal_name), bool(storefront_name), bool(detailed_address),
                        bool(contact_phone), bool(source_url))) * 20
    return {
        "legal_name": legal_name,
        "display_name": storefront_name or legal_name,
        "alias": storefront_name,
        "address": detailed_address,
        "phone": contact_phone,
        "platform_url": source_url,
        "verification_context": "；".join(rows),
        "completeness": completeness,
        "confidence": "高" if completeness >= 80 else ("中" if completeness >= 60 else "低"),
    }


def calculate_visibility_score(ranking_score: float, recognition_score: float,
                               entity_status: str = "not_found") -> dict:
    """Calculate an evidence-based 100 point score with explicit components."""
    ranking_points = round(max(0, min(100, ranking_score)) * 0.7, 1)
    recognition_points = round(max(0, min(100, recognition_score)) * 0.2, 1)
    entity_points = {"verified": 10, "partial": 5}.get(entity_status, 0)
    ai_score = round(ranking_points + recognition_points, 1)
    return {
        "ranking_points": ranking_points,
        "recognition_points": recognition_points,
        "entity_points": entity_points,
        "ai_score": ai_score,
        "total": round(min(100, ai_score + entity_points), 1),
    }


def apply_completed_detection_floor(score: float) -> float:
    """Keep a completed report useful without treating the floor as an AI hit."""
    return round(max(5.0, float(score or 0)), 1)


def build_report_dimensions(data: dict, previous_ai_score: float | None = None) -> list[dict]:
    """Build evidence-safe secondary diagnostics for a merchant report."""
    platforms = data.get("platforms") or []
    identity = data.get("merchant_identity") or {}
    entity = data.get("entity_verification") or {}
    reputation = data.get("local_reputation") or {}

    completeness = int(identity.get("completeness") or 0)
    entity_verified = entity.get("status") == "verified"
    accuracy_verified = entity_verified and completeness >= 80
    accuracy_status = "主体线索已核验" if accuracy_verified else "检测资料已记录"
    accuracy_detail = (
        "公开主体线索与门店名称、所在区域相符，报告已结合现有地址、电话和主营业务资料生成。"
        if accuracy_verified else "本次检测已按用户提交的门店名称、所在区域和主营业务建立分析样本。"
    )

    recommended = any(item.get("rank") is not None for item in platforms)
    mentioned = any(bool(item.get("mentioned")) for item in platforms)
    if recommended:
        attitude_status, attitude_detail = "已进入推荐", "本次样本中已进入至少一个推荐名单。"
    elif mentioned:
        attitude_status, attitude_detail = "已有品牌提及", "本次样本已识别到品牌提及，推荐覆盖仍有提升空间。"
    else:
        attitude_status, attitude_detail = "推荐覆盖较低", "本次样本中的品牌提及和推荐覆盖较少，建议补充可被AI检索的品牌事实与平台资料。"

    has_source = entity_verified or reputation.get("status") == "verified"
    source_status = "已有可复核信源" if has_source else "公开信源覆盖较少"
    source_detail = (
        "已找到门店页面、主体信息或本地口碑等公开证据。"
        if has_source else "本次检测可用的公开页面较少，建议补充官网、地图门店页和权威平台资料。"
    )

    if previous_ai_score is None:
        history_status, history_detail = "首期检测基线", "本次结果已作为后续同口径检测的对比基线。"
    else:
        current_ai_score = float(data.get("ai_score") or 0)
        change = round(current_ai_score - float(previous_ai_score), 1)
        change_text = str(int(abs(change))) if abs(change).is_integer() else str(abs(change))
        if change > 0:
            history_status = f"较上次提升{change_text}分"
        elif change < 0:
            history_status = f"较上次下降{change_text}分"
        else:
            history_status = "与上次持平"
        history_detail = f"按AI原始命中分比较，上次为{float(previous_ai_score):g}分。"

    return [
        {"key": "accuracy", "title": "信息准确度", "status": accuracy_status, "detail": accuracy_detail},
        {"key": "attitude", "title": "推荐态度", "status": attitude_status, "detail": attitude_detail},
        {"key": "sources", "title": "信源强度", "status": source_status, "detail": source_detail},
        {"key": "history", "title": "历史变化", "status": history_status, "detail": history_detail},
    ]


def parse_entity_verification(text: str) -> dict:
    """Parse the deliberately small contract returned by the web verification call."""
    cleaned = (text or "").strip()
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    if first.startswith("已核验"):
        status = "verified"
        notice = "公开网络中已找到可用于核验该商家的信息。"
    elif first.startswith("部分核验"):
        status = "partial"
        notice = "公开网络中已找到名称与区域相符的主体线索，具体门店地址仍待补充核验。"
    elif first.startswith("未核验"):
        status = "not_found"
        notice = "公开网络暂未核验到该商家，但这不代表商家不存在。"
    else:
        status = "unavailable"
        notice = "本次未完成公开网络商家核验，不影响AI可见性样本检测。"
    return {
        "status": status,
        "evidence": " ".join(lines[1:])[:500] if len(lines) > 1 else "",
        "notice": notice,
    }


def parse_local_reputation(text: str) -> dict:
    """Parse only explicitly sourced local-platform reputation evidence."""
    cleaned = (text or "").strip()
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    status = "verified" if lines and lines[0].startswith("已核验") else "not_found"

    def value(label: str) -> str:
        row = next((line for line in lines[1:] if line.startswith(label)), "")
        return row.split("：", 1)[1].strip() if "：" in row else ""

    platform = value("平台")
    rating_match = re.search(r"\d+(?:\.\d+)?", value("评分"))
    count_match = re.search(r"\d+", value("评价量"))
    rating = float(rating_match.group()) if rating_match else None
    review_count = int(count_match.group()) if count_match else None
    if status != "verified" or not platform or platform == "无" or rating is None:
        status, rating, review_count = "not_found", None, None
    return {
        "status": status,
        "platform": platform if platform and platform != "无" else "",
        "rating": rating,
        "review_count": review_count,
        "evidence": value("证据")[:500],
        "notice": (
            "已找到可复核的本地生活平台口碑数据。" if status == "verified"
            else "暂未找到可复核的本地平台评分，不据此推断门店口碑。"
        ),
    }


def grade_of(score: int) -> str:
    if score >= 80: return "优势 · 高可见性"
    if score >= 60: return "稳健 · 有效可见"
    if score >= 40: return "基础 · 已形成认知"
    if score >= 1:  return "薄弱 · 低可见性"
    return "空白 · 未形成可验证认知"
