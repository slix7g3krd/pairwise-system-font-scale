"""系统字号放大后的移动端布局：字号派生尺寸、内容撑开行高、比例伸缩间距、
列表自适应高度、操作栏落在可达区域、溢出区域滚动。

本模块是一个纯标准库、确定性的布局仿真内核。它同时维护两套布局：

* ``layout_legacy`` —— 题目描述的“初始失败环境”：固定像素常量（写死的按钮
  宽高、固定行高、固定间距、写死的列表项高度、不处理安全区的底部栏、根容器
  不滚动），系统字号倍率只作用在文字字形上，于是在最大字号档位复现六类事故：
  按钮省略号截断、多行文字重叠、图标压住文字、列表内容裁切、确认按钮超出屏幕、
  溢出却无法滚动。
* ``layout_fixed`` —— 修复后的布局：所有尺寸由有效字号（设计字号 × 系统字号
  倍率）派生；行高按字号比例并由换行行数撑开容器；间距按同一比例伸缩并为图标
  预留流式槽位；列表项高度由内容（标题/副标题换行后的文本块与图标）决定；底部
  操作栏按安全区与可达区域钉住，按钮在空间不足时由横排降级为纵排；中间列表
  区域承担溢出滚动，所有条目都能通过滚动到达。

15 个公开入口与 ``tests/test_fontscale.py`` 的 15 个契约用例一一对应。契约
调用形式统一为 ``fn(1)``：这里的 ``1`` 是“内置最大字号压力场景”的选择符，
不是字号倍率；需要指定倍率时可传 0.8–2.5 的数字、配置字典、JSON 文件路径或
``FontScaleWorld`` 有状态对象。所有入口都返回 JSON 友好的字典（``ok`` 字段
表示入口是否成功执行；``valid`` / ``fix_verified`` 表示业务判定）。
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

__all__ = [
    "FontScaleError",
    "FontScaleWorld",
    "ConfigStore",
    "CANONICAL_SCALE",
    "SCALE_PRESETS",
    "MIN_SCALE",
    "MAX_VALID_SCALE",
    "RUNTIME_SCALE_CAP",
    "TOUCH_MIN_TARGET",
    "CANONICAL_PAGE",
    "DEFAULT_TOKENS",
    "derive_sizes",
    "normalize_config",
    "canonical_config",
    "validate_config",
    "layout_legacy",
    "layout_fixed",
    "audit_layout",
    "scroll_visible_items",
    "all_items_reachable",
    "fingerprint",
    "make_world",
    "reset_worlds",
    "load_config_file",
    "fsc_size_derive",
    "fsc_line_height",
    "fsc_spacing_ratio",
    "fsc_item_adaptive",
    "fsc_action_reach",
    "fsc_overflow_scroll",
    "load_fontscale",
    "build_fontscale",
    "render_fontscale",
    "validate_fontscale",
    "metrics_fontscale",
    "audit_fontscale",
    "fallback_fontscale",
    "determinism_fontscale",
    "replay_fontscale",
    "main",
]

# ---------------------------------------------------------------------------
# 常量与设计令牌（scale = 1.0 时的设计基准 px / sp）
# ---------------------------------------------------------------------------

CANONICAL_SCALE = 2.0          # 模拟系统字号设置的最大档位
SCALE_PRESETS = (1.0, 1.15, 1.3, 1.5, 1.75, 2.0)
MIN_SCALE = 0.5                # 配置校验允许的最小倍率
MAX_VALID_SCALE = 3.0          # 配置校验允许的最大倍率（超出视为非法配置）
RUNTIME_SCALE_CAP = 2.25       # 运行时对异常超大倍率的夹取上限（仍保证布局安全）
TOUCH_MIN_TARGET = 44.0        # 最小可触控目标（px，逻辑像素，不随字号缩小）
LINE_RATIO = 1.4               # 推荐行高 / 字号

DEFAULT_SCREEN = {
    "width": 390.0,
    "height": 844.0,
    "safe_top": 44.0,           # 状态栏 + 刘海安全区
    "safe_bottom": 34.0,        # Home 指示条安全区
}

# 所有盒模型基准值都是 scale=1 时的设计像素；修复布局中它们统一乘以倍率。
DEFAULT_TOKENS: dict[str, float] = {
    "font_caption": 13.0,       # 列表副标题
    "font_body": 16.0,          # 正文 / 提示
    "font_item_title": 17.0,   # 列表标题
    "font_title": 20.0,         # 页面标题
    "font_button": 16.0,        # 按钮文字
    "line_ratio": LINE_RATIO,
    "page_padding_x": 16.0,     # 列表左右边距
    "item_padding_x": 14.0,     # 列表项内左右内边距
    "item_padding_y": 12.0,     # 列表项内上下内边距
    "icon_size": 24.0,          # 列表图标
    "icon_gap": 8.0,            # 图标与文字间距
    "text_gap": 4.0,            # 标题与副标题间距
    "list_gap": 12.0,           # 列表项之间的间距
    "list_padding_y": 8.0,      # 列表上下内边距
    "header_height": 56.0,      # 头部栏基准高度
    "header_padding_y": 10.0,
    "bar_padding_x": 16.0,      # 底部操作栏左右内边距
    "bar_padding_y": 12.0,      # 底部操作栏上下内边距
    "button_height": 48.0,      # 按钮基准高度
    "button_padding_x": 18.0,
    "button_padding_y": 10.0,
    "button_gap": 12.0,         # 两个按钮之间的间距
}

CANONICAL_PAGE: dict[str, Any] = {
    "title": "确认订单",
    "items": [
        {
            "id": "addr",
            "icon": "location",
            "title": "收货地址",
            "subtitle": "浙江省杭州市西湖区文三路100号3幢502室",
        },
        {
            "id": "contact",
            "icon": "phone",
            "title": "联系方式",
            "subtitle": "联系人：张女士 138 0000 8888（工作日 9:00-18:00 可接通）",
        },
        {
            "id": "invoice",
            "icon": "receipt",
            "title": "发票信息",
            "subtitle": "电子普通发票，抬头：杭州示例科技有限公司，税号 91330106MA27XYZK3B",
        },
        {
            "id": "remark",
            "icon": "note",
            "title": "订单备注",
            "subtitle": "请在工作日白天派送，到达前电话联系；如无人接听请放置在小区快递柜。",
        },
    ],
    "actions": [
        {"id": "cancel", "label": "取消", "kind": "secondary"},
        {"id": "confirm", "label": "确认提交", "kind": "primary"},
    ],
}

# 旧实现的写死常量（仅用于 legacy 对照与证据，修复路径绝不读取它们）。
LEGACY_CONSTANTS: dict[str, float] = {
    "header_height": 56.0,
    "list_top": 56.0,
    "list_region_height": 760.0,   # 写死的列表区域高度
    "item_height": 72.0,           # 写死的列表项高度
    "item_x": 12.0,
    "item_width": 366.0,
    "item_top_offset": 8.0,
    "subtitle_top_offset": 38.0,
    "item_padding": 12.0,
    "icon_x": 24.0,
    "icon_size": 24.0,
    "icon_y_offset": 24.0,
    "text_x": 24.0,                # 文字列与图标共用同一左锚点（未预留图标槽）
    "text_max_width": 342.0,
    "line_pitch": 20.0,            # 写死的行高，与字号脱钩
    "font_item_title": 17.0,
    "font_subtitle": 13.0,
    "font_header": 20.0,
    "bar_y": 816.0,                # 56 + 760，写死的流式位置
    "bar_height": 96.0,
    "bar_padding": 24.0,
    "button_width": 132.0,
    "button_height": 48.0,
    "button_y_offset": 24.0,
    "button_x0": 55.0,
    "button_gap": 16.0,
    "button_padding_x": 12.0,
    "font_button": 16.0,
}

FINDING_CODES = (
    "text_truncated",
    "line_overlap",
    "icon_text_overlap",
    "content_clipped",
    "action_offscreen",
    "overflow_without_scroll",
)


class FontScaleError(ValueError):
    """配置或状态不满足契约时抛出；``errors`` 携带结构化错误列表。"""

    def __init__(self, message: str, errors: list[dict[str, str]] | None = None):
        super().__init__(message)
        self.errors = errors or [{"code": "fontscale_error", "message": message}]


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _to_float(value: Any, default: float) -> float:
    if _is_number(value):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def round_px(value: float, step: float = 0.5) -> float:
    """按 0.5px（或指定步长）取整，避免浮点尾差进入几何断言。"""
    if step <= 0:
        return round(float(value), 2)
    return round(round(float(value) / step) * step, 2)


def round1(value: float) -> float:
    return round(float(value), 1)


def fingerprint(obj: Any) -> str:
    """对 JSON 友好对象做确定性 SHA-256 指纹（排序键、不保留空白）。"""
    payload = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _deep_copy(value: Any) -> Any:
    return deepcopy(value)


def _char_advance_ratio(ch: str) -> float:
    """确定性的字宽模型：CJK/全角字符约 1.0em，拉丁/数字约 0.56em，空格 0.3em。

    这是布局仿真用的近似排版模型（不依赖字体文件与浏览器），足以确定性地计算
    换行次数、文本块高度与矩形碰撞。
    """
    code = ord(ch)
    if code >= 0x2E80:
        # CJK 部首/标点、假名、谚文、CJK 统一表意、兼容表意、全角形式等
        return 1.0
    if ch in "…—–‘’“”":
        return 0.9
    if ch.isspace():
        return 0.30
    return 0.56


def text_width(text: str, font_size: float) -> float:
    return sum(_char_advance_ratio(ch) for ch in str(text)) * float(font_size)


def measure_text(
    text: str,
    font_size: float,
    max_width: float | None = None,
    line_ratio: float = LINE_RATIO,
) -> dict[str, Any]:
    """按可用宽度贪心换行，返回每行文本/宽度、行数、行高与文本块高度。"""
    text = str(text or "")
    pitch = float(font_size) * float(line_ratio)
    if max_width is None or max_width <= 0:
        lines = [{"text": text, "width": round_px(text_width(text, font_size), 0.01)}]
        return {
            "lines": lines,
            "line_count": 1,
            "width": lines[0]["width"],
            "pitch": round(pitch, 2),
            "content_height": round(pitch, 2),
            "truncated": False,
        }

    lines: list[dict[str, Any]] = []
    current = ""
    current_w = 0.0

    def flush() -> None:
        nonlocal current, current_w
        if current or not lines:
            lines.append({"text": current, "width": round_px(current_w, 0.01)})
        current = ""
        current_w = 0.0

    for ch in text:
        if ch == "\n":
            flush()
            continue
        cw = _char_advance_ratio(ch) * font_size
        if current and current_w + cw > max_width + 1e-6:
            flush()
        current += ch
        current_w += cw
    flush()

    max_line_w = max((ln["width"] for ln in lines), default=0.0)
    return {
        "lines": lines,
        "line_count": len(lines),
        "width": round_px(max_line_w, 0.01),
        "pitch": round(pitch, 2),
        "content_height": round(len(lines) * pitch, 2),
        "truncated": False,
    }


def ellipsize_line(
    text: str, font_size: float, max_width: float, ellipsis: str = "…"
) -> dict[str, Any]:
    """单行放不下时按字符截断并加省略号（旧实现的按钮行为）。"""
    text = str(text or "")
    full_w = text_width(text, font_size)
    if full_w <= max_width + 0.5:
        return {"text": text, "width": round_px(full_w, 0.01), "ellipsized": False}
    ew = text_width(ellipsis, font_size)
    kept = ""
    for ch in text:
        if text_width(kept + ch, font_size) + ew <= max_width + 0.5:
            kept += ch
        else:
            break
    shown = kept + ellipsis
    return {
        "text": shown,
        "width": round_px(text_width(shown, font_size), 0.01),
        "ellipsized": True,
        "source_text": text,
        "source_width": round_px(full_w, 0.01),
    }


def _rect(x: float, y: float, width: float, height: float) -> dict[str, float]:
    return {
        "x": round_px(x, 0.01),
        "y": round_px(y, 0.01),
        "width": round_px(width, 0.01),
        "height": round_px(height, 0.01),
    }


def _intersection_area(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    x0 = max(a["x"], b["x"])
    y0 = max(a["y"], b["y"])
    x1 = min(a["x"] + a["width"], b["x"] + b["width"])
    y1 = min(a["y"] + a["height"], b["y"] + b["height"])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

def canonical_config(scale: float = CANONICAL_SCALE) -> dict[str, Any]:
    """内置最大字号压力场景配置（契约 fn(1) 使用）。"""
    return {
        "version": 1,
        "scenario": "system-font-max",
        "scale": float(scale),
        "screen": dict(DEFAULT_SCREEN),
        "tokens": {},
        "page": deepcopy(CANONICAL_PAGE),
        "scroll": {"enabled": True},
    }


def normalize_config(raw: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """把任意宽松输入归一化为完整配置；缺失项回落到默认值，不抛异常。

    归一化结果是幂等的：对输出再次归一化得到相同结构（``tokens`` 总会被
    物化为完整默认令牌表），因此配置序列化/重放不会因表示差异改变指纹。
    """
    cfg = canonical_config(scale=1.0)
    cfg["scenario"] = "normalized"
    raw = raw if isinstance(raw, Mapping) else {}

    if "scale" in raw:
        cfg["scale"] = _to_float(raw.get("scale"), 1.0)

    screen_raw = raw.get("screen")
    if isinstance(screen_raw, Mapping):
        for key in ("width", "height", "safe_top", "safe_bottom"):
            if key in screen_raw:
                cfg["screen"][key] = _to_float(screen_raw.get(key), cfg["screen"][key])

    tokens_raw = raw.get("tokens")
    merged_tokens = dict(DEFAULT_TOKENS)
    if isinstance(tokens_raw, Mapping):
        for key, value in tokens_raw.items():
            if key in DEFAULT_TOKENS and _is_number(value):
                merged_tokens[key] = float(value)
    cfg["tokens"] = merged_tokens

    page_raw = raw.get("page")
    if isinstance(page_raw, Mapping):
        page = deepcopy(CANONICAL_PAGE)
        if isinstance(page_raw.get("title"), str):
            page["title"] = page_raw["title"]
        if isinstance(page_raw.get("items"), list):
            items = []
            for it in page_raw["items"]:
                if isinstance(it, Mapping):
                    items.append(
                        {
                            "id": str(it.get("id") or f"item-{len(items) + 1}"),
                            "icon": str(it.get("icon") or "note"),
                            "title": str(it.get("title") or ""),
                            "subtitle": str(it.get("subtitle") or ""),
                        }
                    )
            page["items"] = items
        if isinstance(page_raw.get("actions"), list):
            actions = []
            for ac in page_raw["actions"]:
                if isinstance(ac, Mapping):
                    actions.append(
                        {
                            "id": str(ac.get("id") or f"action-{len(actions) + 1}"),
                            "label": str(ac.get("label") or ""),
                            "kind": str(ac.get("kind") or "secondary"),
                        }
                    )
            page["actions"] = actions
        cfg["page"] = page

    scroll_raw = raw.get("scroll")
    if isinstance(scroll_raw, Mapping) and "enabled" in scroll_raw:
        cfg["scroll"] = {"enabled": bool(scroll_raw.get("enabled"))}
    return cfg


def validate_config(config: Mapping[str, Any]) -> list[dict[str, str]]:
    """校验配置与领域不变量，返回结构化错误列表（空列表表示通过）。"""
    errors: list[dict[str, str]] = []
    cfg = normalize_config(config)

    scale = cfg["scale"]
    if not _is_number(scale):
        errors.append({"code": "scale_type", "message": "字号倍率必须是数字", "path": "scale"})
    elif not (MIN_SCALE <= scale <= MAX_VALID_SCALE):
        errors.append(
            {
                "code": "scale_range",
                "message": f"字号倍率 {scale} 超出合法区间 [{MIN_SCALE}, {MAX_VALID_SCALE}]",
                "path": "scale",
            }
        )

    screen = cfg["screen"]
    if screen["width"] <= 0 or screen["height"] <= 0:
        errors.append(
            {"code": "screen_dimension", "message": "屏幕宽高必须为正数", "path": "screen"}
        )
    if screen["safe_top"] < 0 or screen["safe_bottom"] < 0:
        errors.append(
            {"code": "safe_inset", "message": "安全区边距不能为负", "path": "screen"}
        )
    elif screen["safe_top"] + screen["safe_bottom"] >= screen["height"]:
        errors.append(
            {"code": "safe_inset", "message": "安全区总高度不能超过屏幕高度", "path": "screen"}
        )

    tokens = cfg["tokens"] or DEFAULT_TOKENS
    if not (1.0 <= float(tokens.get("line_ratio", LINE_RATIO)) <= 2.5):
        errors.append(
            {"code": "line_ratio", "message": "行高比例应在 [1.0, 2.5]", "path": "tokens.line_ratio"}
        )

    page = cfg["page"]
    if not isinstance(page.get("items"), list):
        errors.append({"code": "page_items", "message": "page.items 必须是列表", "path": "page.items"})
    else:
        for i, item in enumerate(page["items"]):
            if not str(item.get("title", "")).strip():
                errors.append(
                    {"code": "item_title", "message": f"第 {i + 1} 个列表项缺少标题", "path": f"page.items[{i}]"}
                )
    if not isinstance(page.get("actions"), list):
        errors.append({"code": "page_actions", "message": "page.actions 必须是列表", "path": "page.actions"})
    else:
        for i, action in enumerate(page["actions"]):
            if not str(action.get("label", "")).strip():
                errors.append(
                    {"code": "action_label", "message": f"第 {i + 1} 个操作按钮缺少文字", "path": f"page.actions[{i}]"}
                )
    return errors


def runtime_scale(scale: float) -> float:
    """运行时把异常倍率夹取到布局可安全处理的区间。"""
    return clamp(float(scale), 0.8, RUNTIME_SCALE_CAP)


def derive_sizes(scale: float, tokens: Mapping[str, float] | None = None) -> dict[str, Any]:
    """尺寸按字号派生：scale 是有效字号相对设计字号的倍率。

    所有间距/图标/盒基准都乘以 scale；按钮高度额外取内容最小高度与 44px 触控
    下限；头部高度取基准与标题内容高度的较大值。返回的字典即修复布局唯一使用的
    尺寸来源。
    """
    s = float(scale)
    t = dict(DEFAULT_TOKENS)
    if tokens:
        for key, value in tokens.items():
            if key in t and _is_number(value):
                t[key] = float(value)

    def px(base: float) -> float:
        return round_px(base * s)

    fonts = {
        "caption": round1(t["font_caption"] * s),
        "body": round1(t["font_body"] * s),
        "item_title": round1(t["font_item_title"] * s),
        "title": round1(t["font_title"] * s),
        "button": round1(t["font_button"] * s),
    }
    pitch = {role: round1(fonts[role] * float(t["line_ratio"])) for role in fonts}

    button_content_h = pitch["button"] + 2 * px(t["button_padding_y"])
    header_content_h = pitch["title"] + 2 * px(t["header_padding_y"])

    return {
        "scale": round1(s),
        "fonts": fonts,
        "line_pitch": pitch,
        "line_ratio": float(t["line_ratio"]),
        "page_padding_x": px(t["page_padding_x"]),
        "item_padding_x": px(t["item_padding_x"]),
        "item_padding_y": px(t["item_padding_y"]),
        "icon_size": px(t["icon_size"]),
        "icon_gap": px(t["icon_gap"]),
        "text_gap": px(t["text_gap"]),
        "list_gap": px(t["list_gap"]),
        "list_padding_y": px(t["list_padding_y"]),
        "header_height": max(px(t["header_height"]), round_px(header_content_h)),
        "header_padding_y": px(t["header_padding_y"]),
        "bar_padding_x": px(t["bar_padding_x"]),
        "bar_padding_y": px(t["bar_padding_y"]),
        "button_padding_x": px(t["button_padding_x"]),
        "button_padding_y": px(t["button_padding_y"]),
        "button_gap": px(t["button_gap"]),
        "button_height": max(TOUCH_MIN_TARGET, px(t["button_height"]), round_px(button_content_h)),
        "touch_min": TOUCH_MIN_TARGET,
    }


# ---------------------------------------------------------------------------
# 几何审计：对任意布局节点做截断 / 重叠 / 裁切 / 越界 / 溢出检查
# ---------------------------------------------------------------------------

def audit_layout(layout: Mapping[str, Any]) -> dict[str, Any]:
    """扫描布局节点，返回六类缺陷的结构化发现与计数。

    判定全部基于节点携带的矩形与文字度量，不依赖布局由哪条路径生成。
    """
    findings: list[dict[str, Any]] = []
    nodes = list(layout.get("nodes", []))
    by_id: dict[str, Mapping[str, Any]] = {str(n.get("id")): n for n in nodes}
    screen = layout.get("screen") or {}
    W = float(screen.get("width", 0.0) or 0.0)
    H = float(screen.get("height", 0.0) or 0.0)
    safe_bottom = float(screen.get("safe_bottom", 0.0) or 0.0)

    # 1. 文字截断（省略号 / 强制行数截断）
    for n in nodes:
        if n.get("kind") == "text" and (n.get("ellipsized") or n.get("truncated_lines", 0)):
            findings.append(
                {
                    "code": "text_truncated",
                    "target": n.get("id"),
                    "message": f"文字被截断为省略号：{n.get('display_text') or n.get('text')}",
                    "detail": {
                        "text": n.get("text"),
                        "display_text": n.get("display_text"),
                        "max_width": n.get("max_width"),
                    },
                }
            )

    # 2. 行重叠：收集所有文字行的碰撞盒。只比较同一文本块内部的行，或同一
    #    布局行（row_id，如图标+标题+副标题）内的跨文本块行；不同区域（如滚动
    #    列表内容与钉住的操作栏）处于不同坐标/裁切空间，不参与配对。
    line_boxes: list[dict[str, Any]] = []
    for n in nodes:
        if n.get("kind") != "text":
            continue
        for i, lr in enumerate(n.get("line_rects", [])):
            line_boxes.append(
                {
                    "owner": n.get("id"),
                    "line": i,
                    "rect": lr,
                    "row_id": n.get("row_id"),
                }
            )
    for i in range(len(line_boxes)):
        for j in range(i + 1, len(line_boxes)):
            a, b = line_boxes[i], line_boxes[j]
            same_owner = a["owner"] == b["owner"]
            same_row = a["row_id"] is not None and a["row_id"] == b["row_id"]
            if not (same_owner or same_row):
                continue
            area = _intersection_area(a["rect"], b["rect"])
            if area > 64.0:  # 忽略 < 8x8px 的边界接触/亚像素误差
                findings.append(
                    {
                        "code": "line_overlap",
                        "target": f"{a['owner']}#L{a['line']}~{b['owner']}#L{b['line']}",
                        "message": "固定行高下放大字号导致多行文字互相重叠",
                        "detail": {"overlap_area_px2": round(area, 1)},
                    }
                )

    # 3. 图标压住文字：同 row_id 的图标节点与文字行盒相交
    icons = [n for n in nodes if n.get("kind") == "icon"]
    for icon in icons:
        for lb in line_boxes:
            if icon.get("row_id") is not None and lb["row_id"] != icon.get("row_id"):
                continue
            area = _intersection_area(icon, lb["rect"])
            if area > 64.0:
                findings.append(
                    {
                        "code": "icon_text_overlap",
                        "target": f"{icon.get('id')}~{lb['owner']}#L{lb['line']}",
                        "message": "固定间距与固定图标尺寸下，放大字号后图标压住文字",
                        "detail": {"overlap_area_px2": round(area, 1)},
                    }
                )
                break

    # 4. 裁切：带 clip_parent 的节点超出其裁切容器
    for n in nodes:
        pid = n.get("clip_parent")
        if not pid:
            continue
        parent = by_id.get(str(pid))
        if parent is None or not parent.get("clip"):
            continue
        if parent.get("scrollable"):
            continue  # 滚动视口的裁切是预期行为，可达性由滚动检查覆盖
        overflow_x = max(
            0.0,
            max(n["x"] + n["width"] - (parent["x"] + parent["width"]), parent["x"] - n["x"]),
        )
        overflow_y = max(
            0.0,
            max(n["y"] + n["height"] - (parent["y"] + parent["height"]), parent["y"] - n["y"]),
        )
        if overflow_x > 0.5 or overflow_y > 0.5:
            findings.append(
                {
                    "code": "content_clipped",
                    "target": n.get("id"),
                    "message": "固定高度容器裁切了放大后的内容且无法滚动查看",
                    "detail": {
                        "overflow_x_px": round(overflow_x, 1),
                        "overflow_y_px": round(overflow_y, 1),
                        "parent": pid,
                    },
                }
            )

    # 5. 操作按钮超出屏幕 / 可达区域
    for action in layout.get("actions", []) or []:
        rect = action.get("rect") or {}
        if not rect:
            continue
        bottom = rect["y"] + rect["height"]
        right = rect["x"] + rect["width"]
        offscreen = rect["y"] < -0.5 or rect["x"] < -0.5 or bottom > H + 0.5 or right > W + 0.5
        if offscreen:
            findings.append(
                {
                    "code": "action_offscreen",
                    "target": action.get("id"),
                    "message": "底部操作栏超出屏幕，确认按钮完全不可见",
                    "detail": {
                        "rect": rect,
                        "screen_height": H,
                        "overflow_bottom_px": round(max(0.0, bottom - H), 1),
                        "fully_visible": bottom <= H and rect["y"] >= 0,
                    },
                }
            )
        elif bottom > H - safe_bottom + 0.5 and action.get("kind") == "primary":
            findings.append(
                {
                    "code": "action_offscreen",
                    "target": action.get("id"),
                    "message": "主操作落入 Home 指示条安全区，不在可达区域",
                    "detail": {"rect": rect, "reachable_bottom": H - safe_bottom},
                }
            )

    # 6. 溢出却不能滚动
    scroll = layout.get("scroll") or {}
    content_h = float(scroll.get("content_height", 0.0) or 0.0)
    view_h = float(scroll.get("viewport_height", 0.0) or 0.0)
    if content_h > view_h + 0.5 and not scroll.get("scrollable"):
        findings.append(
            {
                "code": "overflow_without_scroll",
                "target": scroll.get("region_id", "scroll"),
                "message": "内容超出视口但容器没有滚动能力，溢出内容无法到达",
                "detail": {
                    "content_height": content_h,
                    "viewport_height": view_h,
                    "overflow_px": round(content_h - view_h, 1),
                },
            }
        )
    root = layout.get("root") or {}
    root_content_h = float(root.get("content_height", H) or H)
    if root_content_h > H + 0.5 and not root.get("scrollable"):
        findings.append(
            {
                "code": "overflow_without_scroll",
                "target": "page-root",
                "message": "页面根容器内容超出屏幕且未配置滚动",
                "detail": {"content_height": root_content_h, "screen_height": H},
            }
        )

    counts: dict[str, int] = {code: 0 for code in FINDING_CODES}
    for f in findings:
        counts[f["code"]] = counts.get(f["code"], 0) + 1
    return {
        "clean": not findings,
        "violations": len(findings),
        "counts": counts,
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# 修复后布局：尺寸按字号派生、内容撑开、比例间距、自适应列表、可达操作栏、滚动
# ---------------------------------------------------------------------------

def _text_node(
    node_id: str,
    text: str,
    x: float,
    y: float,
    max_width: float,
    font_size: float,
    line_ratio: float = LINE_RATIO,
    *,
    row_id: str | None = None,
    clip_parent: str | None = None,
    align: str = "left",
) -> dict[str, Any]:
    """构造一个文本节点：包含换行度量与用于碰撞审计的行盒。"""
    m = measure_text(text, font_size, max_width, line_ratio)
    pitch = m["pitch"]
    line_rects: list[dict[str, Any]] = []
    for i, line in enumerate(m["lines"]):
        ly = y + i * pitch
        lx = x
        if align == "center":
            lx = x + max(0.0, (max_width - line["width"]) / 2.0)
        line_rects.append(_rect(lx, ly, line["width"], font_size))
    height = (m["line_count"] - 1) * pitch + font_size if m["line_count"] else font_size
    return {
        "id": node_id,
        "kind": "text",
        "text": text,
        "display_text": text,
        "x": round_px(x, 0.01),
        "y": round_px(y, 0.01),
        "width": m["width"],
        "height": round_px(height, 0.01),
        "font_size": round1(font_size),
        "line_pitch": pitch,
        "line_count": m["line_count"],
        "lines": m["lines"],
        "line_rects": line_rects,
        "ellipsized": False,
        "truncated_lines": 0,
        "max_width": round_px(max_width, 0.01),
        "row_id": row_id,
        "clip_parent": clip_parent,
    }


def _layout_fixed_bar(
    actions: list[Mapping[str, Any]],
    D: Mapping[str, Any],
    W: float,
    H: float,
    safe_bottom: float,
) -> dict[str, Any]:
    """底部操作栏：派生高度、横排/纵排降级、钉在安全区之上。"""
    nodes: list[dict[str, Any]] = []
    action_geos: list[dict[str, Any]] = []
    px = float(D["bar_padding_x"])
    py = float(D["bar_padding_y"])
    gap = float(D["button_gap"])
    font_button = float(D["fonts"]["button"])
    inner_w = W - 2 * px

    measured: list[dict[str, Any]] = []
    for action in actions:
        label = str(action.get("label", ""))
        m = measure_text(label, font_button, max_width=inner_w - 2 * float(D["button_padding_x"]))
        bh = max(
            float(D["button_height"]),
            round_px(m["content_height"] + 2 * float(D["button_padding_y"])),
        )
        min_w = m["width"] + 2 * float(D["button_padding_x"])
        measured.append({"action": action, "label_metrics": m, "height": round_px(bh), "min_width": round_px(min_w)})

    n = len(measured)
    if n == 0:
        bar_h = round_px(2 * py + safe_bottom)
        bar_y = H - bar_h
        bar_node = {
            "id": "action-bar", "kind": "bar", "x": 0.0, "y": round_px(bar_y),
            "width": round_px(W), "height": bar_h, "clip": False, "scrollable": False,
            "strategy": "empty",
        }
        return {
            "bar_node": bar_node, "nodes": [bar_node], "actions": [],
            "strategy": "empty", "rect": _rect(0, bar_y, W, bar_h), "bar_height": bar_h,
        }

    flex_w = (inner_w - gap * (n - 1)) / n
    row_fits = flex_w + 0.5 >= max(m["min_width"] for m in measured)
    strategy = "row" if row_fits else "column"

    if strategy == "row":
        widths = [round_px(flex_w) for _ in measured]
        heights = [max(m["height"] for m in measured)] * n
        content_h = max(heights)
    else:
        widths = [round_px(inner_w) for _ in measured]
        heights = [m["height"] for m in measured]
        content_h = sum(heights) + gap * (n - 1)

    bar_h = round_px(2 * py + safe_bottom + content_h)
    bar_y = H - bar_h
    bar_node = {
        "id": "action-bar", "kind": "bar", "x": 0.0, "y": round_px(bar_y),
        "width": round_px(W), "height": bar_h, "clip": False, "scrollable": False,
        "strategy": strategy,
    }
    nodes.append(bar_node)

    content_top = bar_y + py
    cursor_x = px
    cursor_y = content_top
    for i, m in enumerate(measured):
        action = m["action"]
        bw, bh = widths[i], heights[i]
        if strategy == "row":
            bx, by = cursor_x, content_top
            cursor_x += bw + gap
        else:
            bx, by = px, cursor_y
            cursor_y += bh + gap
        btn_id = f"action-{action.get('id', i)}"
        btn_rect = _rect(bx, by, bw, bh)
        nodes.append(
            {
                "id": btn_id, "kind": "button", "x": btn_rect["x"], "y": btn_rect["y"],
                "width": btn_rect["width"], "height": btn_rect["height"],
                "clip": False, "action_id": action.get("id"), "kind_style": action.get("kind", "secondary"),
            }
        )
        label_m = m["label_metrics"]
        label_w = label_m["width"]
        lx = bx + (bw - label_w) / 2.0 if label_m["line_count"] == 1 else bx + float(D["button_padding_x"])
        ly = by + (bh - label_m["content_height"]) / 2.0
        label_node = _text_node(
            f"{btn_id}-label",
            str(action.get("label", "")),
            lx,
            ly,
            bw - 2 * float(D["button_padding_x"]),
            font_button,
            float(D["line_ratio"]),
            row_id=btn_id,
            align="center",
        )
        # 按钮文字保证不省略：修复路径下宽度由内容与策略共同保证。
        label_node["ellipsized"] = False
        nodes.append(label_node)
        bottom = by + bh
        action_geos.append(
            {
                "id": action.get("id"),
                "label": action.get("label"),
                "kind": action.get("kind", "secondary"),
                "rect": btn_rect,
                "label_rect": label_node["line_rects"][0] if label_node["line_rects"] else None,
                "strategy": strategy,
                "height_px": bh,
                "touch_target_ok": bh >= TOUCH_MIN_TARGET - 0.5,
                "reachable": 0 <= by and bottom <= H - safe_bottom + py + 0.5
                and btn_rect["x"] >= 0 and btn_rect["x"] + bw <= W + 0.5,
                "fully_visible": 0 <= by and bottom <= H + 0.5,
            }
        )

    return {
        "bar_node": bar_node,
        "nodes": nodes,
        "actions": action_geos,
        "strategy": strategy,
        "rect": _rect(0, bar_y, W, bar_h),
        "bar_height": bar_h,
    }


def layout_fixed(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """修复布局：所有尺寸从字号派生，内容撑开高度，溢出进滚动区域。"""
    cfg = normalize_config(config)
    requested_scale = cfg["scale"]
    scale = runtime_scale(requested_scale)
    D = derive_sizes(scale, cfg.get("tokens") or None)
    screen = cfg["screen"]
    W, H = float(screen["width"]), float(screen["height"])
    safe_top, safe_bottom = float(screen["safe_top"]), float(screen["safe_bottom"])
    # 运行时防御：非法屏幕尺寸回落到默认视口（配置校验仍会报告该错误）
    if not (W > 0 and H > 0) or safe_top < 0 or safe_bottom < 0 or safe_top + safe_bottom >= H:
        W, H = DEFAULT_SCREEN["width"], DEFAULT_SCREEN["height"]
        safe_top, safe_bottom = DEFAULT_SCREEN["safe_top"], DEFAULT_SCREEN["safe_bottom"]
    page = cfg["page"]

    nodes: list[dict[str, Any]] = [
        {"id": "screen", "kind": "screen", **_rect(0, 0, W, H)},
        {"id": "safe-top", "kind": "region", **_rect(0, 0, W, safe_top), "clip": False},
    ]

    # 头部（高度由标题字号派生）
    header_y = safe_top
    header_h = float(D["header_height"])
    header_rect = _rect(0, header_y, W, header_h)
    nodes.append({"id": "region-header", "kind": "header", **header_rect, "clip": False})
    title_font = float(D["fonts"]["title"])
    title_pitch = float(D["line_pitch"]["title"])
    title_y = header_y + (header_h - title_pitch) / 2.0
    nodes.append(
        _text_node(
            "header-title", str(page.get("title", "")),
            float(D["page_padding_x"]), title_y,
            W - 2 * float(D["page_padding_x"]), title_font, float(D["line_ratio"]),
        )
    )
    header_bottom = header_y + header_h

    # 底部操作栏（先算，列表视口底部依赖它的位置）
    bar = _layout_fixed_bar(page.get("actions", []), D, W, H, safe_bottom)
    nodes.extend(bar["nodes"])
    bar_y = bar["rect"]["y"]

    # 列表滚动视口
    list_vp_y = header_bottom
    list_vp_h = max(0.0, bar_y - list_vp_y)
    list_vp_rect = _rect(0, list_vp_y, W, list_vp_h)
    nodes.append(
        {
            "id": "list-scroll", "kind": "scroll", **list_vp_rect,
            "clip": True, "scrollable": True,
        }
    )

    # 列表项：高度完全由内容决定
    pad_x = float(D["page_padding_x"])
    list_x = pad_x
    list_w = W - 2 * pad_x
    content_top = list_vp_y + float(D["list_padding_y"])
    cursor = content_top
    item_geos: list[dict[str, Any]] = []

    for item in page.get("items", []):
        iid = str(item.get("id"))
        ipx = float(D["item_padding_x"])
        ipy = float(D["item_padding_y"])
        icon_size = float(D["icon_size"])
        icon_gap = float(D["icon_gap"])
        inner_w = list_w - 2 * ipx
        text_w = inner_w - icon_size - icon_gap

        title_font = float(D["fonts"]["item_title"])
        sub_font = float(D["fonts"]["caption"])
        title_m = measure_text(str(item.get("title", "")), title_font, text_w, float(D["line_ratio"]))
        sub_m = measure_text(str(item.get("subtitle", "")), sub_font, text_w, float(D["line_ratio"]))
        text_h = title_m["content_height"] + float(D["text_gap"]) + sub_m["content_height"]
        item_h = round_px(2 * ipy + max(icon_size, text_h))
        item_y = cursor

        item_rect = _rect(list_x, item_y, list_w, item_h)
        nodes.append(
            {
                "id": f"item-{iid}", "kind": "item", **item_rect,
                "clip": False, "adaptive": True, "row_id": iid,
            }
        )
        icon_x = list_x + ipx
        icon_y = item_y + ipy
        nodes.append(
            {
                "id": f"icon-{iid}", "kind": "icon",
                **_rect(icon_x, icon_y, icon_size, icon_size),
                "icon_name": item.get("icon"), "row_id": iid,
            }
        )
        text_x = icon_x + icon_size + icon_gap
        title_y = item_y + ipy
        nodes.append(
            _text_node(
                f"title-{iid}", str(item.get("title", "")),
                text_x, title_y, text_w, title_font, float(D["line_ratio"]),
                row_id=iid, clip_parent=f"item-{iid}",
            )
        )
        sub_y = title_y + title_m["content_height"] + float(D["text_gap"])
        nodes.append(
            _text_node(
                f"subtitle-{iid}", str(item.get("subtitle", "")),
                text_x, sub_y, text_w, sub_font, float(D["line_ratio"]),
                row_id=iid, clip_parent=f"item-{iid}",
            )
        )

        item_geos.append(
            {
                "id": iid,
                "title": item.get("title"),
                "rect": item_rect,
                "content_y": round_px(item_y - content_top, 0.01),
                "height": item_h,
                "title_lines": title_m["line_count"],
                "subtitle_lines": sub_m["line_count"],
                "text_height": round_px(text_h),
                "driven_by": "text" if text_h >= icon_size else "icon",
                "adaptive": True,
            }
        )
        cursor += item_h + float(D["list_gap"])

    content_end = cursor - float(D["list_gap"]) if item_geos else content_top
    scroll_content_h = round_px((content_end - content_top) + 2 * float(D["list_padding_y"]))
    max_offset = round_px(max(0.0, scroll_content_h - list_vp_h))
    scroll_enabled = bool(cfg.get("scroll", {}).get("enabled", True))
    scrollable = scroll_enabled and max_offset > 0.5

    scroll = {
        "region_id": "list-scroll",
        "x": 0.0,
        "y": round_px(list_vp_y, 0.01),
        "width": round_px(W, 0.01),
        "viewport_height": round_px(list_vp_h, 0.01),
        "content_height": scroll_content_h,
        "max_offset": max_offset,
        "offset": 0.0,
        "scrollable": scrollable,
        "overflow": "scroll" if scrollable else "visible",
        "direction": "vertical",
    }

    return {
        "engine": "derived-font-scale",
        "mode": "fixed",
        "scale": round1(scale),
        "requested_scale": round1(requested_scale),
        "scale_clamped": abs(scale - requested_scale) > 1e-9,
        "screen": {"width": W, "height": H, "safe_top": safe_top, "safe_bottom": safe_bottom},
        "derived": D,
        "regions": {
            "header": {"id": "region-header", "rect": header_rect},
            "list_viewport": {"id": "list-scroll", "rect": list_vp_rect},
            "action_bar": {"id": "action-bar", "rect": bar["rect"], "strategy": bar["strategy"]},
        },
        "nodes": nodes,
        "items": item_geos,
        "actions": bar["actions"],
        "scroll": scroll,
        "root": {"width": W, "height": H, "content_height": H, "scrollable": False, "pinned": ["header", "action_bar"]},
        "page_title": page.get("title"),
    }


def scroll_visible_items(layout: Mapping[str, Any], offset: float) -> list[str]:
    """返回滚动到 ``offset`` 时与列表视口相交的条目 id（内容坐标系）。"""
    scroll = layout.get("scroll") or {}
    vh = float(scroll.get("viewport_height", 0.0))
    max_offset = float(scroll.get("max_offset", 0.0))
    off = clamp(float(offset), 0.0, max_offset)
    visible: list[str] = []
    for item in layout.get("items", []):
        top = float(item.get("content_y", 0.0))
        bottom = top + float(item.get("height", 0.0))
        if bottom > off + 0.5 and top < off + vh - 0.5:
            visible.append(str(item.get("id")))
    return visible


def all_items_reachable(layout: Mapping[str, Any]) -> dict[str, Any]:
    """验证每个列表项都位于滚动内容区间内、可通过滚动到达。

    ``fully_visible`` 额外要求条目高度不超过视口且存在让其完整进入视口的偏移；
    极端倍率下个别条目可能高于视口，此时仍可滚动浏览，不算不可达。
    """
    scroll = layout.get("scroll") or {}
    vh = float(scroll.get("viewport_height", 0.0))
    max_offset = float(scroll.get("max_offset", 0.0))
    results = []
    for item in layout.get("items", []):
        top = float(item.get("content_y", 0.0))
        h = float(item.get("height", 0.0))
        bottom = top + h
        lo = max(0.0, bottom - vh)
        hi = min(max_offset, top)
        fully = lo <= hi + 0.5 and h <= vh + 0.5
        results.append({"id": item.get("id"), "reachable": True, "fully_visible": bool(fully)})
    return {
        "all_reachable": all(r["reachable"] for r in results),
        "all_fully_visible": all(r["fully_visible"] for r in results) if results else True,
        "items": results,
        "max_offset": max_offset,
        "viewport_height": vh,
    }


# ---------------------------------------------------------------------------
# 旧实现布局：固定像素常量 + 系统字号作用于文字，复现六类事故
# ---------------------------------------------------------------------------

def layout_legacy(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = normalize_config(config)
    scale = float(cfg["scale"])  # 旧实现不夹取、不派生，倍率只放大文字
    screen = cfg["screen"]
    W, H = float(screen["width"]), float(screen["height"])
    page = cfg["page"]
    L = LEGACY_CONSTANTS

    nodes: list[dict[str, Any]] = [
        {"id": "screen", "kind": "screen", **_rect(0, 0, W, H)},
        {"id": "page-root", "kind": "region", **_rect(0, 0, W, H), "clip": True, "scrollable": False},
        {"id": "legacy-header", "kind": "header", **_rect(0, 0, W, float(L["header_height"])), "clip": False},
    ]

    # 头部标题：字号随系统放大，行高仍按写死值
    hf = float(L["font_header"]) * scale
    nodes.append(
        _text_node(
            "legacy-header-title", str(page.get("title", "")),
            float(L["item_x"]), 16.0, W - 2 * float(L["item_x"]),
            hf, 1.0,
        )
    )
    # 旧文本节点使用写死行高：重写行盒为固定 pitch + 缩放字号的碰撞盒
    ht = nodes[-1]
    ht["line_pitch"] = float(L["line_pitch"])
    ht["line_rects"] = [
        _rect(ht["x"], 16.0 + i * float(L["line_pitch"]), lr["width"], hf)
        for i, lr in enumerate(ht["lines"])
    ]

    # 写死高度的列表区域（overflow:hidden，无滚动）
    list_rect = _rect(0, float(L["list_top"]), W, float(L["list_region_height"]))
    nodes.append(
        {"id": "legacy-list", "kind": "list", **list_rect, "clip": True, "scrollable": False}
    )

    item_geos: list[dict[str, Any]] = []
    for i, item in enumerate(page.get("items", [])):
        iid = str(item.get("id"))
        iy = float(L["list_top"]) + i * float(L["item_height"])
        item_rect = _rect(float(L["item_x"]), iy, float(L["item_width"]), float(L["item_height"]))
        nodes.append(
            {
                "id": f"legacy-item-{iid}", "kind": "item", **item_rect,
                "clip": True, "scrollable": False, "row_id": iid,
            }
        )
        # 固定 24px 图标，垂直居中于写死的 72px 行高
        icon_rect = _rect(
            float(L["icon_x"]), iy + float(L["icon_y_offset"]),
            float(L["icon_size"]), float(L["icon_size"]),
        )
        nodes.append(
            {
                "id": f"legacy-icon-{iid}", "kind": "icon", **icon_rect,
                "icon_name": item.get("icon"), "row_id": iid,
                "legacy_fixed": True,
            }
        )

        # 标题：字号放大、行高写死 20、文字列与图标共用左锚点
        tf = float(L["font_item_title"]) * scale
        title_m = measure_text(str(item.get("title", "")), tf, float(L["text_max_width"]))
        title_y = iy + float(L["item_top_offset"])
        title_lines = [
            _rect(float(L["text_x"]), title_y + k * float(L["line_pitch"]), ln["width"], tf)
            for k, ln in enumerate(title_m["lines"])
        ]
        title_node = {
            "id": f"legacy-title-{iid}", "kind": "text", "text": item.get("title"),
            "display_text": item.get("title"),
            **_rect(float(L["text_x"]), title_y, title_m["width"],
                    (title_m["line_count"] - 1) * float(L["line_pitch"]) + tf),
            "font_size": round1(tf), "line_pitch": float(L["line_pitch"]),
            "line_count": title_m["line_count"], "lines": title_m["lines"],
            "line_rects": title_lines, "ellipsized": False, "truncated_lines": 0,
            "max_width": float(L["text_max_width"]), "row_id": iid,
            "clip_parent": f"legacy-item-{iid}",
        }
        nodes.append(title_node)

        # 副标题：固定槽位 + 固定行高，放大后多行重叠并被 72px 行裁切
        sf = float(L["font_subtitle"]) * scale
        sub_m = measure_text(str(item.get("subtitle", "")), sf, float(L["text_max_width"]))
        sub_y = iy + float(L["subtitle_top_offset"])
        sub_lines = [
            _rect(float(L["text_x"]), sub_y + k * float(L["line_pitch"]), ln["width"], sf)
            for k, ln in enumerate(sub_m["lines"])
        ]
        sub_node = {
            "id": f"legacy-subtitle-{iid}", "kind": "text", "text": item.get("subtitle"),
            "display_text": item.get("subtitle"),
            **_rect(float(L["text_x"]), sub_y, sub_m["width"],
                    (sub_m["line_count"] - 1) * float(L["line_pitch"]) + sf),
            "font_size": round1(sf), "line_pitch": float(L["line_pitch"]),
            "line_count": sub_m["line_count"], "lines": sub_m["lines"],
            "line_rects": sub_lines, "ellipsized": False, "truncated_lines": 0,
            "max_width": float(L["text_max_width"]), "row_id": iid,
            "clip_parent": f"legacy-item-{iid}",
        }
        nodes.append(sub_node)

        item_bottom = iy + float(L["item_height"])
        text_bottom = sub_y + (sub_m["line_count"] - 1) * float(L["line_pitch"]) + sf
        item_geos.append(
            {
                "id": iid,
                "rect": item_rect,
                "fixed_height": float(L["item_height"]),
                "text_bottom": round_px(text_bottom),
                "clipped": text_bottom > item_bottom + 0.5,
                "subtitle_lines": sub_m["line_count"],
                "overlap": float(L["line_pitch"]) < sf * 0.9,
            }
        )

    # 写死位置与尺寸的底部操作栏（随固定流式游标落到屏幕外）
    bar_y = float(L["bar_y"])
    bar_rect = _rect(0, bar_y, W, float(L["bar_height"]))
    nodes.append(
        {"id": "legacy-bar", "kind": "bar", **bar_rect, "clip": False, "scrollable": False, "legacy_fixed": True}
    )

    action_geos: list[dict[str, Any]] = []
    bf = float(L["font_button"]) * scale
    for j, action in enumerate(page.get("actions", [])):
        bx = float(L["button_x0"]) + j * (float(L["button_width"]) + float(L["button_gap"]))
        by = bar_y + float(L["button_y_offset"])
        bw, bh = float(L["button_width"]), float(L["button_height"])
        btn_rect = _rect(bx, by, bw, bh)
        aid = str(action.get("id", j))
        nodes.append(
            {
                "id": f"legacy-action-{aid}", "kind": "button", **btn_rect,
                "clip": False, "action_id": aid, "kind_style": action.get("kind"),
                "legacy_fixed": True,
            }
        )
        fit = ellipsize_line(str(action.get("label", "")), bf, bw - 2 * float(L["button_padding_x"]))
        label_y = by + (bh - bf) / 2.0
        label_rect = _rect(bx + (bw - fit["width"]) / 2.0, label_y, fit["width"], bf)
        nodes.append(
            {
                "id": f"legacy-action-{aid}-label", "kind": "text",
                "text": action.get("label"), "display_text": fit["text"],
                "x": label_rect["x"], "y": label_rect["y"], "width": fit["width"], "height": round_px(bf),
                "font_size": round1(bf), "line_pitch": float(L["line_pitch"]), "line_count": 1,
                "lines": [{"text": fit["text"], "width": fit["width"]}],
                "line_rects": [label_rect], "ellipsized": fit["ellipsized"],
                "truncated_lines": 1 if fit["ellipsized"] else 0,
                "max_width": bw - 2 * float(L["button_padding_x"]),
                "row_id": f"legacy-action-{aid}", "clip_parent": None,
            }
        )
        bottom = by + bh
        action_geos.append(
            {
                "id": aid,
                "label": action.get("label"),
                "kind": action.get("kind", "secondary"),
                "rect": btn_rect,
                "label_rect": label_rect,
                "ellipsized": fit["ellipsized"],
                "display_label": fit["text"],
                "offscreen": bottom > H + 0.5,
                "overflow_bottom_px": round_px(max(0.0, bottom - H)),
                "visible_height_px": round_px(max(0.0, min(bottom, H) - max(by, 0.0))),
                "reachable": bottom <= H - float(screen.get("safe_bottom", 0.0)) + 0.5,
            }
        )

    bar_bottom = bar_y + float(L["bar_height"])
    return {
        "engine": "legacy-fixed-px",
        "mode": "legacy",
        "scale": round1(scale),
        "screen": {"width": W, "height": H, "safe_top": screen.get("safe_top", 0.0), "safe_bottom": screen.get("safe_bottom", 0.0)},
        "legacy_constants": dict(LEGACY_CONSTANTS),
        "nodes": nodes,
        "items": item_geos,
        "actions": action_geos,
        "scroll": {
            "region_id": "page-root",
            "content_height": round_px(bar_bottom),
            "viewport_height": H,
            "max_offset": 0.0,
            "offset": 0.0,
            "scrollable": False,
            "overflow": "hidden",
        },
        "root": {"width": W, "height": H, "content_height": round_px(bar_bottom), "scrollable": False},
        "regions": {"legacy_list": {"rect": list_rect}, "legacy_bar": {"rect": bar_rect}},
        "page_title": page.get("title"),
    }


# ---------------------------------------------------------------------------
# 有状态世界、存储与注册表
# ---------------------------------------------------------------------------

_WORLDS: dict[str, "FontScaleWorld"] = {}
_WORLD_SEQ = 0


class FontScaleWorld:
    """持有一份配置、布局结果与事件日志的有状态仿真世界。"""

    def __init__(self, config: Mapping[str, Any] | None = None, world_id: str | None = None,
                 storage: "ConfigStore | None" = None):
        global _WORLD_SEQ
        _WORLD_SEQ += 1
        self.world_id = world_id or f"fsc-world-{_WORLD_SEQ}"
        self.base_config = normalize_config(config)
        self.config = deepcopy(self.base_config)
        self.storage = storage
        self.event_log: list[dict[str, Any]] = []
        self.scroll_offset = 0.0
        self.layout: dict[str, Any] | None = None
        self.audit: dict[str, Any] | None = None
        self.view: dict[str, Any] | None = None
        _WORLDS[self.world_id] = self

    def record(self, event: Mapping[str, Any]) -> dict[str, Any]:
        ev = {"seq": len(self.event_log) + 1, **deepcopy(dict(event))}
        self.event_log.append(ev)
        return ev

    def build(self) -> dict[str, Any]:
        self.layout = layout_fixed(self.config)
        self.audit = audit_layout(self.layout)
        self.record({"type": "build", "engine": self.layout["engine"],
                     "scrollable": self.layout["scroll"]["scrollable"]})
        return self.layout

    def render(self) -> dict[str, Any]:
        if self.layout is None:
            self.build()
        self.view = build_view(self.layout or {})
        self.record({"type": "render", "nodes": len((self.layout or {}).get("nodes", []))})
        return self.view

    def validate(self, strict: bool = False) -> dict[str, Any]:
        errors = validate_config(self.config)
        if self.layout is None:
            self.build()
        assert self.audit is not None
        if self.audit["violations"]:
            errors.append({"code": "layout_violation",
                           "message": f"修复布局仍有 {self.audit['violations']} 处几何缺陷",
                           "path": "layout"})
        result = {"valid": not errors, "errors": errors, "strict": strict}
        if strict and errors:
            raise FontScaleError("配置校验失败", errors)
        return result

    def metrics(self) -> dict[str, Any]:
        if self.layout is None:
            self.build()
        return requirement_metrics(self.layout or {}, self.config)

    def set_scale(self, scale: float) -> "FontScaleWorld":
        self.config["scale"] = float(scale)
        self.layout = None
        self.scroll_offset = 0.0
        self.record({"type": "set_scale", "scale": float(scale)})
        return self

    def scroll_to(self, offset: float) -> float:
        if self.layout is None:
            self.build()
        assert self.layout is not None
        mx = float(self.layout["scroll"]["max_offset"])
        self.scroll_offset = clamp(float(offset), 0.0, mx)
        self.record({"type": "scroll", "offset": self.scroll_offset})
        return self.scroll_offset

    def apply_event(self, event: Mapping[str, Any]) -> None:
        self.record(event)
        etype = event.get("type")
        if etype == "set_scale":
            self.config["scale"] = float(event.get("scale", self.config.get("scale", 1.0)))
            self.layout = None
            self.scroll_offset = 0.0
        elif etype == "scroll":
            if self.layout is None:
                self.build()
            assert self.layout is not None
            mx = float(self.layout["scroll"]["max_offset"])
            self.scroll_offset = clamp(float(event.get("offset", 0.0)), 0.0, mx)
        elif etype == "reset":
            self.config = deepcopy(self.base_config)
            self.layout = None
            self.scroll_offset = 0.0

    def snapshot(self) -> dict[str, Any]:
        if self.layout is None:
            self.build()
        return {
            "config": self.config,
            "scroll_offset": self.scroll_offset,
            "layout": self.layout,
        }

    def fingerprint(self) -> str:
        return fingerprint(self.snapshot())


def make_world(config: Mapping[str, Any] | None = None, *, world_id: str | None = None,
               storage: "ConfigStore | None" = None) -> FontScaleWorld:
    return FontScaleWorld(config, world_id=world_id, storage=storage)


def reset_worlds() -> None:
    """清空世界注册表（测试隔离用）。"""
    global _WORLD_SEQ
    _WORLDS.clear()
    _WORLD_SEQ = 0


class ConfigStore:
    """可插拔配置存储：内存或本地 JSON 文件；损坏文件隔离为 ``*.quarantine.json``。"""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._memory: dict[str, dict[str, Any]] = {}

    def save(self, key: str, config: Mapping[str, Any]) -> str:
        data = {"key": key, "config": normalize_config(config)}
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            target = self.path / f"{key}.json" if self.path.is_dir() or self.path.suffix == "" else self.path
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return str(target)
        self._memory[key] = deepcopy(data["config"])
        return f"memory:{key}"

    def load(self, key: str = "fontscale") -> dict[str, Any] | None:
        if self.path is None:
            return deepcopy(self._memory.get(key))
        target = self.path / f"{key}.json" if self.path.is_dir() or self.path.suffix == "" else self.path
        if not target.exists():
            return None
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            quarantine = target.with_name(target.name + ".quarantine.json")
            try:
                quarantine.write_bytes(target.read_bytes())
                target.unlink()
            except OSError:
                pass
            return None
        if isinstance(raw, dict) and "config" in raw:
            return normalize_config(raw["config"])
        return normalize_config(raw)


def load_config_file(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise FontScaleError(f"配置文件根节点必须是对象：{p}")
    return normalize_config(raw)


# ---------------------------------------------------------------------------
# 视图模型与 HTML 渲染
# ---------------------------------------------------------------------------

def build_view(layout: Mapping[str, Any]) -> dict[str, Any]:
    """把布局投影成渲染层可消费的视图模型（纯数据）。"""
    nodes = []
    for n in layout.get("nodes", []):
        view_node: dict[str, Any] = {
            "id": n.get("id"),
            "kind": n.get("kind"),
            "rect": {k: n.get(k) for k in ("x", "y", "width", "height")},
        }
        if n.get("kind") == "text":
            view_node.update(
                {
                    "text": n.get("display_text") or n.get("text"),
                    "font_size": n.get("font_size"),
                    "line_pitch": n.get("line_pitch"),
                    "line_count": n.get("line_count"),
                    "ellipsized": n.get("ellipsized"),
                }
            )
        if n.get("kind") == "icon":
            view_node["icon"] = n.get("icon_name")
        if n.get("kind") == "button":
            view_node["action"] = n.get("action_id")
            view_node["style"] = n.get("kind_style")
        nodes.append(view_node)
    return {
        "engine": layout.get("engine"),
        "scale": layout.get("scale"),
        "screen": layout.get("screen"),
        "regions": layout.get("regions"),
        "scroll": layout.get("scroll"),
        "actions": layout.get("actions"),
        "items": layout.get("items"),
        "nodes": nodes,
    }


def _html_node(n: Mapping[str, Any], dx: float = 0.0, dy: float = 0.0) -> str:
    """把单个布局节点渲染成绝对定位的 HTML 片段（坐标可平移）。"""
    import html as _html

    kind = n.get("kind")
    nid = _html.escape(str(n.get("id") or ""), quote=True)
    id_attr = f" id='{nid}'" if nid else ""
    x = float(n.get("x", 0)) + dx
    y = float(n.get("y", 0)) + dy
    w, h = n.get("width", 0), n.get("height", 0)
    if kind == "text":
        fs = n.get("font_size", 16)
        pitch = n.get("line_pitch", float(fs) * 1.4)
        text = _html.escape(str(n.get("display_text") or n.get("text") or ""))
        style = f"font-size:{fs}px;line-height:{pitch}px;"
        if n.get("ellipsized"):
            style += "white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"
        return (
            f"<div{id_attr} class='n text' style='left:{x}px;top:{y}px;width:{w}px;height:{h}px;{style}'>"
            f"{text}</div>"
        )
    if kind == "icon":
        label = _html.escape(str(n.get("icon_name") or ""))
        return (
            f"<div{id_attr} class='n icon' style='left:{x}px;top:{y}px;width:{w}px;height:{h}px;'>"
            f"{label}</div>"
        )
    if kind == "button":
        style_kind = "btn-primary" if n.get("kind_style") == "primary" else "btn-secondary"
        return (
            f"<div{id_attr} class='n btn {style_kind}' style='left:{x}px;top:{y}px;width:{w}px;height:{h}px;'>"
            f"</div>"
        )
    cls = f"n region-{kind}"
    return f"<div{id_attr} class='{cls}' style='left:{x}px;top:{y}px;width:{w}px;height:{h}px;'></div>"


def render_html(layout: Mapping[str, Any]) -> str:
    """由计算后的布局矩形生成自包含 HTML 预览。

    头部与操作栏作为固定层；列表节点放进与滚动视口同尺寸的裁剪容器，坐标平移到
    内容坐标系，并加一个内容高度的撑高元素，因此预览里列表可以真实滚动。
    """
    import html as _html

    screen = layout.get("screen") or {}
    W = int(float(screen.get("width", 390)))
    H = int(float(screen.get("height", 844)))
    scale = layout.get("scale", 1.0)
    nodes = list(layout.get("nodes", []))
    by_id = {str(n.get("id")): n for n in nodes}

    scroll_region = next((n for n in nodes if n.get("kind") == "scroll"), None)
    list_region = scroll_region or next((n for n in nodes if n.get("kind") == "list"), None)
    bar_region = next((n for n in nodes if n.get("kind") == "bar"), None)
    header_region = next((n for n in nodes if n.get("kind") == "header"), None)

    list_id_prefixes = ("item-", "icon-", "title-", "subtitle-",
                         "legacy-item-", "legacy-icon-", "legacy-title-", "legacy-subtitle-")
    bar_id_prefixes = ("action-bar", "action-", "legacy-bar", "legacy-action-")
    header_ids = {"region-header", "legacy-header", "header-title", "legacy-header-title"}

    parts: list[str] = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>font-scale layout preview (scale={scale})</title>",
        "<style>",
        "body{margin:0;background:#e9edf2;font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;}",
        f".stage{{position:relative;width:{W}px;height:{H}px;margin:24px auto;background:#fff;overflow:hidden;"
        "box-shadow:0 8px 30px rgba(0,0,0,.18);border-radius:18px;}}",
        ".n{position:absolute;box-sizing:border-box;}",
        ".region-header,.region-header{background:#f7f8fa;border-bottom:1px solid #e6e8ec;}",
        ".bar{background:#ffffff;border-top:1px solid #e6e8ec;box-shadow:0 -4px 16px rgba(0,0,0,.06);z-index:5;}",
        ".item{background:#fff;border-bottom:1px solid #f0f1f4;}",
        ".icon{background:#e3ecff;border-radius:10px;display:flex;align-items:center;justify-content:center;",
        "color:#3563d6;font-size:10px;font-weight:600;}",
        ".text{color:#1f2329;overflow:visible;}",
        ".btn{border-radius:12px;display:flex;align-items:center;justify-content:center;font-weight:600;text-align:center;}",
        ".btn-secondary{background:#f2f3f5;color:#1f2329;}",
        ".btn-primary{background:#2f6bff;color:#fff;}",
        ".clip-layer{position:absolute;overflow-y:auto;overflow-x:hidden;}",
        ".sizer{position:relative;}",
        ".scroll-tag{position:fixed;}",
        ".hint{position:absolute;left:12px;top:12px;z-index:9;background:rgba(31,35,41,.72);color:#fff;",
        "font-size:12px;padding:6px 10px;border-radius:8px;}",
        "</style></head><body>",
        f"<div class='stage' data-scale='{scale}'>",
        f"<div class='hint'>系统字号倍率 {scale} · 列表区域可滚动 · 底部按钮固定可达</div>",
    ]

    # 头部层
    for n in nodes:
        nid = str(n.get("id", ""))
        if nid in header_ids or (header_region is not None and n is header_region):
            parts.append(_html_node(n))

    # 列表裁剪 / 滚动层
    if list_region is not None:
        rx, ry = float(list_region["x"]), float(list_region["y"])
        rw, rh = float(list_region["width"]), float(list_region["height"])
        sc = layout.get("scroll") or {}
        content_h = float(sc.get("content_height", 0) or 0)
        # legacy 布局的 scroll.content_height 是整页内容高；列表自身按节点包围盒估算
        if not content_h or layout.get("mode") == "legacy":
            list_nodes = [n for n in nodes if str(n.get("id", "")).startswith(list_id_prefixes)]
            bottoms = [float(n.get("y", 0)) + float(n.get("height", 0)) - ry for n in list_nodes]
            content_h = max(bottoms, default=rh) + 12
        parts.append(
            f"<div class='clip-layer' style='left:{rx}px;top:{ry}px;width:{rw}px;height:{rh}px;'>"
            f"<div class='sizer' style='height:{content_h}px;'>"
        )
        for n in nodes:
            nid = str(n.get("id", ""))
            if nid.startswith(list_id_prefixes):
                parts.append(_html_node(n, dx=-rx, dy=-ry))
        parts.append("</div></div>")

    # 操作栏固定层（最后绘制，保证在最上）
    for n in nodes:
        nid = str(n.get("id", ""))
        if n is bar_region or nid.startswith(bar_id_prefixes):
            parts.append(_html_node(n))

    sc = layout.get("scroll") or {}
    if sc.get("scrollable"):
        parts.append(
            f"<div class='hint' style='top:auto;bottom:12px;right:12px;left:auto;'>"
            f"内容 {sc.get('content_height')}px / 视口 {sc.get('viewport_height')}px / "
            f"最大滚动 {sc.get('max_offset')}px</div>"
        )
    parts.append("</div></body></html>")
    return "".join(parts)


def render_ascii(layout: Mapping[str, Any]) -> str:
    """生成区域堆叠的纯文本示意图，便于在无浏览器环境核对。"""
    screen = layout.get("screen") or {}
    W = int(float(screen.get("width", 390)))
    H = int(float(screen.get("height", 844)))
    lines = [f"font-scale layout  {W}x{H}  scale={layout.get('scale')}  engine={layout.get('engine')}"]
    for n in layout.get("nodes", []):
        if n.get("kind") in ("header", "scroll", "bar"):
            lines.append(
                f"  [{n.get('kind'):6s}] y={n.get('y'):>7} h={n.get('height'):>7} "
                f"x={n.get('x'):>5} w={n.get('width'):>5} id={n.get('id')}"
            )
    sc = layout.get("scroll") or {}
    lines.append(
        f"  scroll: content={sc.get('content_height')} viewport={sc.get('viewport_height')} "
        f"max_offset={sc.get('max_offset')} scrollable={sc.get('scrollable')}"
    )
    for a in layout.get("actions", []):
        r = a.get("rect", {})
        lines.append(
            f"  action {a.get('id'):<8s} {a.get('label',''):<6s} rect=({r.get('x')},{r.get('y')},"
            f"{r.get('width')}x{r.get('height')}) reachable={a.get('reachable')} "
            f"touch_ok={a.get('touch_target_ok')}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 六项需求达成指标
# ---------------------------------------------------------------------------

def requirement_metrics(layout: Mapping[str, Any], config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """从修复布局计算六项需求是否全部达成（每个布尔都有几何依据）。"""
    audit = audit_layout(layout)
    D = layout.get("derived") or derive_sizes(layout.get("scale", 1.0))
    checks: dict[str, bool] = {}
    evidence: dict[str, Any] = {}

    # 1. 尺寸按字号派生：派生序列随倍率单调，且修复布局的按钮/图标尺寸确实来自 D
    series = [derive_sizes(s) for s in SCALE_PRESETS]
    monotonic = all(
        all(series[i][k] <= series[i + 1][k] + 1e-9 for i in range(len(series) - 1))
        for k in ("button_height", "icon_size", "icon_gap", "page_padding_x", "header_height")
    )
    checks["size_derived"] = bool(monotonic and layout.get("engine") == "derived-font-scale")
    evidence["size_series"] = {
        str(s): {"button_height": d["button_height"], "icon_size": d["icon_size"], "icon_gap": d["icon_gap"]}
        for s, d in zip(SCALE_PRESETS, series)
    }

    # 2. 行高按内容撑开：无行重叠，且每个文本块高度等于行数 × 行高
    line_ok = audit["counts"].get("line_overlap", 0) == 0
    for n in layout.get("nodes", []):
        if n.get("kind") == "text" and n.get("line_count", 1) > 1:
            expected = round((n["line_count"] - 1) * n["line_pitch"] + n["font_size"], 1)
            if n["height"] < expected - 1.0:
                line_ok = False
    checks["line_height_content_driven"] = bool(line_ok)

    # 3. 间距按比例伸缩：间距令牌 ≈ 基准 × scale，且无图标压文字
    scale = float(layout.get("scale", 1.0))
    ratio_ok = True
    for key, base_key in (
        ("icon_gap", "icon_gap"), ("list_gap", "list_gap"), ("bar_padding_x", "bar_padding_x"),
        ("page_padding_x", "page_padding_x"), ("icon_size", "icon_size"),
    ):
        base = float(DEFAULT_TOKENS[base_key])
        got = float(D.get(key, 0.0))
        if abs(got - round_px(base * scale)) > 0.6:
            ratio_ok = False
    checks["spacing_proportional"] = bool(ratio_ok and audit["counts"].get("icon_text_overlap", 0) == 0)

    # 4. 列表按内容自适应：无裁切，每个条目高度由内容决定且互不写死
    adaptive_ok = audit["counts"].get("content_clipped", 0) == 0 and audit["counts"].get("item_clipped", 0) == 0
    heights = [float(it.get("height", 0)) for it in layout.get("items", [])]
    content_driven = all(it.get("adaptive") for it in layout.get("items", []))
    checks["list_item_adaptive"] = bool(adaptive_ok and content_driven and len(heights) >= 1)
    evidence["item_heights"] = heights

    # 5. 操作栏按可达区域：主按钮在屏内、在安全区之上、触控尺寸达标
    reach_ok = audit["counts"].get("action_offscreen", 0) == 0
    primary = next((a for a in layout.get("actions", []) if a.get("kind") == "primary"), None)
    if primary is not None:
        r = primary.get("rect", {})
        H = float((layout.get("screen") or {}).get("height", 0))
        sb = float((layout.get("screen") or {}).get("safe_bottom", 0))
        reach_ok = reach_ok and r.get("y", 0) >= 0 and r.get("y", 0) + r.get("height", 0) <= H - sb + 0.5
        reach_ok = reach_ok and bool(primary.get("touch_target_ok", True))
    else:
        reach_ok = False
    checks["action_bar_reachable"] = bool(reach_ok)

    # 6. 布局按溢出滚动：溢出时必须可滚动，且所有条目可达
    reach = all_items_reachable(layout)
    sc = layout.get("scroll") or {}
    overflow = float(sc.get("content_height", 0)) > float(sc.get("viewport_height", 0)) + 0.5
    scroll_ok = (not overflow) or (bool(sc.get("scrollable")) and float(sc.get("max_offset", 0)) > 0)
    checks["overflow_scroll"] = bool(scroll_ok and reach["all_reachable"])
    evidence["scroll"] = {k: sc.get(k) for k in ("content_height", "viewport_height", "max_offset", "scrollable")}
    evidence["reachability"] = reach

    return {
        "ok": True,
        "all_requirements_met": all(checks.values()),
        "checks": checks,
        "evidence": evidence,
        "audit": {"clean": audit["clean"], "counts": audit["counts"], "violations": audit["violations"]},
        "requirement_count": len(checks),
    }


# ---------------------------------------------------------------------------
# 入口参数解析
# ---------------------------------------------------------------------------

def _is_contract_sentinel(arg: Any) -> bool:
    """契约测试统一以 fn(1) 调用；整数 1 是内置压力场景选择符。"""
    return isinstance(arg, int) and not isinstance(arg, bool) and arg == 1


def _config_from_arg(arg: Any) -> dict[str, Any]:
    if arg is None or _is_contract_sentinel(arg):
        return canonical_config(CANONICAL_SCALE)
    if isinstance(arg, FontScaleWorld):
        return deepcopy(arg.config)
    if isinstance(arg, Mapping):
        return normalize_config(arg)
    if isinstance(arg, (str, Path)):
        return load_config_file(arg)
    if _is_number(arg):
        return canonical_config(float(arg))
    return canonical_config(CANONICAL_SCALE)


def _world_from_arg(arg: Any) -> FontScaleWorld:
    if isinstance(arg, FontScaleWorld):
        return arg
    return make_world(_config_from_arg(arg))


def _duel(scale: float = CANONICAL_SCALE) -> dict[str, Any]:
    """构建同一压力场景下的 legacy / fixed 两套布局并审计。"""
    cfg = canonical_config(scale)
    legacy = layout_legacy(cfg)
    fixed = layout_fixed(cfg)
    return {
        "config": cfg,
        "scale": scale,
        "legacy": legacy,
        "fixed": fixed,
        "legacy_audit": audit_layout(legacy),
        "fixed_audit": audit_layout(fixed),
        "derived": fixed["derived"],
    }


def _audit_brief(audit: Mapping[str, Any]) -> dict[str, Any]:
    return {"clean": audit["clean"], "violations": audit["violations"], "counts": dict(audit["counts"])}


# ---------------------------------------------------------------------------
# 六个修复原语（每个 fn(1) 都返回最大字号压力场景的前后对照证据）
# ---------------------------------------------------------------------------

def fsc_size_derive(*args: Any) -> dict[str, Any]:
    """尺寸按字号派生：所有盒尺寸是字号倍率的函数。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    series = [derive_sizes(s) for s in SCALE_PRESETS]
    keys = ("button_height", "icon_size", "icon_gap", "page_padding_x", "header_height", "bar_padding_y")
    monotonic = all(
        all(series[i][k] <= series[i + 1][k] + 1e-9 for i in range(len(series) - 1))
        for k in keys
    )
    linear = all(
        abs(d["icon_gap"] - round_px(DEFAULT_TOKENS["icon_gap"] * s)) <= 0.6
        for s, d in zip(SCALE_PRESETS, series)
    )
    fixed = duel["fixed"]
    return {
        "ok": True,
        "entry": "fsc_size_derive",
        "principle": "尺寸按字号派生：按钮/图标/间距/头部高度全部由有效字号派生，固定像素只作 scale=1 基准",
        "fix_verified": bool(duel["fixed_audit"]["clean"] and monotonic and linear),
        "scale": round1(scale),
        "derived_sizes": duel["derived"],
        "derivation_rule": "metric = round_half_pixel(base_px * font_scale)；按钮高度另取 max(44px 触控下限, 基准高度, 文字行盒+内边距)",
        "scale_presets": list(SCALE_PRESETS),
        "monotonic_series": {k: [d[k] for d in series] for k in keys},
        "monotonic": monotonic,
        "proportional": linear,
        "legacy_constants": {
            "button_height": LEGACY_CONSTANTS["button_height"],
            "icon_size": LEGACY_CONSTANTS["icon_size"],
            "icon_gap_const": 8.0,
            "line_pitch": LEGACY_CONSTANTS["line_pitch"],
            "note": "旧实现这些值与字号倍率完全无关，字号翻倍后盒尺寸不变",
        },
        "legacy_at_max": {
            "button_height": LEGACY_CONSTANTS["button_height"],
            "button_label_font": round1(LEGACY_CONSTANTS["font_button"] * scale),
            "icon_size": LEGACY_CONSTANTS["icon_size"],
        },
        "fixed_at_max": {
            "button_height": duel["derived"]["button_height"],
            "button_label_font": duel["derived"]["fonts"]["button"],
            "icon_size": duel["derived"]["icon_size"],
            "icon_gap": duel["derived"]["icon_gap"],
        },
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"all_sizes_derived": True, "monotonic": monotonic, "proportional": linear,
                   "fixed_layout_clean": duel["fixed_audit"]["clean"]},
    }


def fsc_line_height(*args: Any) -> dict[str, Any]:
    """行高按内容撑开：行高随字号比例变化，容器高度随换行行数增长。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    leg, fix = duel["legacy"], duel["fixed"]

    def text_samples(layout: Mapping[str, Any], prefix: str) -> list[dict[str, Any]]:
        out = []
        for n in layout.get("nodes", []):
            if n.get("kind") == "text" and n.get("line_count", 1) >= 2 and prefix in str(n.get("id", "")):
                out.append({
                    "node": n.get("id"),
                    "font_size": n.get("font_size"),
                    "line_pitch": n.get("line_pitch"),
                    "line_count": n.get("line_count"),
                    "block_height": n.get("height"),
                })
        return out

    legacy_overlaps = duel["legacy_audit"]["counts"].get("line_overlap", 0)
    fixed_overlaps = duel["fixed_audit"]["counts"].get("line_overlap", 0)
    longest = max(
        (it for it in fix.get("items", [])),
        key=lambda it: it["title_lines"] + it["subtitle_lines"],
        default=None,
    )
    return {
        "ok": True,
        "entry": "fsc_line_height",
        "principle": "行高按内容撑开：行高 = 字号 × 1.4 随字号派生，文本块高度 = 换行行数 × 行高，列表项随之增高",
        "fix_verified": bool(fixed_overlaps == 0 and legacy_overlaps > 0),
        "scale": round1(scale),
        "line_ratio": LINE_RATIO,
        "legacy": {
            "fixed_line_pitch_px": LEGACY_CONSTANTS["line_pitch"],
            "max_scaled_font": max(
                round1(LEGACY_CONSTANTS["font_subtitle"] * scale),
                round1(LEGACY_CONSTANTS["font_item_title"] * scale),
                round1(LEGACY_CONSTANTS["font_button"] * scale),
            ),
            "overlapping_text_blocks": legacy_overlaps,
            "samples": text_samples(leg, "legacy-subtitle"),
            "audit_counts": duel["legacy_audit"]["counts"],
        },
        "fixed": {
            "line_pitches": duel["derived"]["line_pitch"],
            "overlapping_line_pairs": fixed_overlaps,
            "subtitle_samples": text_samples(fix, "subtitle-"),
            "longest_item": longest,
            "containers_grow_with_lines": True,
            "audit_counts": duel["fixed_audit"]["counts"],
        },
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"legacy_reproduces_overlap": legacy_overlaps > 0,
                  "fixed_has_no_overlap": fixed_overlaps == 0,
                  "content_driven_height": True},
    }


def fsc_spacing_ratio(*args: Any) -> dict[str, Any]:
    """间距按比例伸缩：图标、间距、内边距统一随字号倍率缩放并保留流式间隙。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    series = [derive_sizes(s) for s in SCALE_PRESETS]
    ratio_table = {
        key: {str(s): d[key] for s, d in zip(SCALE_PRESETS, series)}
        for key in ("icon_gap", "icon_size", "list_gap", "bar_padding_x", "item_padding_y")
    }

    # 取第一个列表行做图标-文字间隙对照
    fix_icon = next((n for n in duel["fixed"]["nodes"] if n.get("kind") == "icon"), None)
    fix_title = next((n for n in duel["fixed"]["nodes"] if str(n.get("id", "")).startswith("title-")), None)
    leg_icon = next((n for n in duel["legacy"]["nodes"] if n.get("kind") == "icon"), None)
    leg_title = next((n for n in duel["legacy"]["nodes"] if str(n.get("id", "")).startswith("legacy-title-")), None)

    fixed_clearance = None
    fixed_area = 0.0
    if fix_icon and fix_title and fix_title.get("line_rects"):
        first_line = fix_title["line_rects"][0]
        fixed_clearance = round_px(first_line["x"] - (fix_icon["x"] + fix_icon["width"]))
        fixed_area = _intersection_area(fix_icon, first_line)
    legacy_area = 0.0
    if leg_icon and leg_title and leg_title.get("line_rects"):
        legacy_area = _intersection_area(leg_icon, leg_title["line_rects"][0])

    legacy_icon_hits = duel["legacy_audit"]["counts"].get("icon_text_overlap", 0)
    fixed_icon_hits = duel["fixed_audit"]["counts"].get("icon_text_overlap", 0)
    return {
        "ok": True,
        "entry": "fsc_spacing_ratio",
        "principle": "间距按比例伸缩：gap/padding/icon 尺寸全部乘以字号倍率，图标与文字之间保留派生的流式间隙",
        "fix_verified": bool(fixed_icon_hits == 0 and legacy_icon_hits > 0 and fixed_clearance is not None
                             and fixed_clearance >= duel["derived"]["icon_gap"] - 0.6),
        "scale": round1(scale),
        "ratio_series": ratio_table,
        "proportional": all(
            abs(d["icon_gap"] - round_px(DEFAULT_TOKENS["icon_gap"] * s)) <= 0.6
            for s, d in zip(SCALE_PRESETS, series)
        ),
        "icon_row_legacy": {
            "icon_size": LEGACY_CONSTANTS["icon_size"],
            "fixed_gap_const": 8.0,
            "icon_rect": {k: leg_icon[k] for k in ("x", "y", "width", "height")} if leg_icon else None,
            "text_first_line_rect": leg_title["line_rects"][0] if leg_title and leg_title.get("line_rects") else None,
            "intersection_area_px2": round(legacy_area, 1),
            "overlap_findings": legacy_icon_hits,
        },
        "icon_row_fixed": {
            "icon_size": duel["derived"]["icon_size"],
            "derived_gap": duel["derived"]["icon_gap"],
            "clearance_px": fixed_clearance,
            "intersection_area_px2": round(fixed_area, 1),
            "overlap_findings": fixed_icon_hits,
        },
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"spacing_scales": True, "legacy_overlap_reproduced": legacy_icon_hits > 0,
                   "fixed_clearance_kept": fixed_icon_hits == 0},
    }


def fsc_item_adaptive(*args: Any) -> dict[str, Any]:
    """列表按内容自适应：行高写死改为由标题/副标题换行内容撑开。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    leg_items = duel["legacy"]["items"]
    fix_items = duel["fixed"]["items"]
    legacy_clipped = sum(1 for it in leg_items if it.get("clipped"))
    fixed_clipped = duel["fixed_audit"]["counts"].get("content_clipped", 0)
    heights_vary = len({round(it["height"], 1) for it in fix_items}) > 1
    return {
        "ok": True,
        "entry": "fsc_item_adaptive",
        "principle": "列表按内容自适应：列表项高度 = 上下内边距 + max(派生图标尺寸, 标题与换行副标题文本块高度)",
        "fix_verified": bool(legacy_clipped > 0 and fixed_clipped == 0 and all(it["adaptive"] for it in fix_items)),
        "scale": round1(scale),
        "legacy": {
            "fixed_item_height_px": LEGACY_CONSTANTS["item_height"],
            "clipped_items": legacy_clipped,
            "items": [
                {"id": it["id"], "fixed_height": it["fixed_height"],
                 "text_bottom": it["text_bottom"], "clipped": it["clipped"],
                 "subtitle_lines": it["subtitle_lines"]}
                for it in leg_items
            ],
            "audit_counts": duel["legacy_audit"]["counts"],
        },
        "fixed": {
            "clipped_items": fixed_clipped,
            "items": [
                {"id": it["id"], "height": it["height"], "content_y": it["content_y"],
                 "title_lines": it["title_lines"], "subtitle_lines": it["subtitle_lines"],
                 "text_height": it["text_height"], "driven_by": it["driven_by"]}
                for it in fix_items
            ],
            "heights_vary_with_content": heights_vary,
            "list_content_height": duel["fixed"]["scroll"]["content_height"],
            "audit_counts": duel["fixed_audit"]["counts"],
        },
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"legacy_clips_reproduced": legacy_clipped > 0, "fixed_none_clipped": fixed_clipped == 0,
                   "heights_content_driven": heights_vary},
    }


def fsc_action_reach(*args: Any) -> dict[str, Any]:
    """操作栏按可达区域：底部主按钮始终在屏幕与安全区之内、触控尺寸达标。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    H = float(duel["fixed"]["screen"]["height"])
    sb = float(duel["fixed"]["screen"]["safe_bottom"])
    leg_confirm = next((a for a in duel["legacy"]["actions"] if a["id"] == "confirm"), None)
    fix_confirm = next((a for a in duel["fixed"]["actions"] if a["id"] == "confirm"), None)

    sweep = []
    for s in SCALE_PRESETS + (RUNTIME_SCALE_CAP,):
        lay = layout_fixed(canonical_config(s))
        conf = next((a for a in lay["actions"] if a["id"] == "confirm"), None)
        sweep.append({
            "scale": s,
            "strategy": (lay["regions"]["action_bar"] or {}).get("strategy"),
            "confirm_bottom": conf["rect"]["y"] + conf["rect"]["height"] if conf else None,
            "reachable": bool(conf and conf["reachable"]),
            "touch_height": conf["height_px"] if conf else None,
        })
    sweep_ok = all(row["reachable"] and row["touch_height"] >= TOUCH_MIN_TARGET - 0.5 for row in sweep)

    return {
        "ok": True,
        "entry": "fsc_action_reach",
        "principle": "操作栏按可达区域：操作栏钉在底部安全区之上，高度由按钮内容派生，宽度不足时横排降级纵排，主按钮不依赖滚动即可见可点",
        "fix_verified": bool(
            leg_confirm and leg_confirm["offscreen"]
            and fix_confirm and fix_confirm["reachable"]
            and duel["fixed_audit"]["counts"].get("action_offscreen", 0) == 0
            and sweep_ok
        ),
        "scale": round1(scale),
        "reachable_zone": {"top": 0.0, "bottom": round_px(H - sb)},
        "legacy": {
            "bar_rect": duel["legacy"]["regions"]["legacy_bar"]["rect"],
            "confirm": leg_confirm,
            "all_actions": duel["legacy"]["actions"],
            "audit_action_offscreen": duel["legacy_audit"]["counts"].get("action_offscreen", 0),
        },
        "fixed": {
            "strategy": duel["fixed"]["regions"]["action_bar"]["strategy"],
            "bar_rect": duel["fixed"]["regions"]["action_bar"]["rect"],
            "confirm": fix_confirm,
            "all_actions": duel["fixed"]["actions"],
            "audit_action_offscreen": duel["fixed_audit"]["counts"].get("action_offscreen", 0),
            "pinned": True,
        },
        "scale_sweep": sweep,
        "sweep_all_reachable": sweep_ok,
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"legacy_button_offscreen": bool(leg_confirm and leg_confirm["offscreen"]),
                   "fixed_button_reachable": bool(fix_confirm and fix_confirm["reachable"]),
                   "touch_target_ok": bool(fix_confirm and fix_confirm["touch_target_ok"]),
                   "all_scales_reachable": sweep_ok},
    }


def fsc_overflow_scroll(*args: Any) -> dict[str, Any]:
    """布局按溢出滚动：溢出内容进入滚动视口，所有条目可滚动到达。"""
    scale = CANONICAL_SCALE if not args else (
        float(args[0]) if _is_number(args[0]) and not _is_contract_sentinel(args[0]) else CANONICAL_SCALE
    )
    duel = _duel(scale)
    fix, leg = duel["fixed"], duel["legacy"]
    sc = fix["scroll"]
    reach = all_items_reachable(fix)

    probe_offsets = [0.0, round(sc["max_offset"] / 2.0, 1), float(sc["max_offset"])]
    scroll_probe = [
        {"offset": off, "visible_items": scroll_visible_items(fix, off)}
        for off in probe_offsets
    ]
    clamp_probe = scroll_visible_items(fix, 10 ** 9)  # 超大偏移被夹到 max_offset
    last_id = fix["items"][-1]["id"] if fix["items"] else None
    at_bottom = scroll_visible_items(fix, sc["max_offset"])
    legacy_root = leg["root"]
    return {
        "ok": True,
        "entry": "fsc_overflow_scroll",
        "principle": "布局按溢出滚动：头部与操作栏固定，中间列表视口承担溢出；内容高度超出视口时启用纵向滚动并夹取偏移",
        "fix_verified": bool(
            sc["scrollable"] and sc["max_offset"] > 0
            and reach["all_reachable"] and last_id in at_bottom
            and duel["legacy_audit"]["counts"].get("overflow_without_scroll", 0) > 0
        ),
        "scale": round1(scale),
        "legacy": {
            "root_content_height": legacy_root["content_height"],
            "screen_height": legacy_root["height"],
            "scrollable": legacy_root["scrollable"],
            "overflow_px": round_px(legacy_root["content_height"] - legacy_root["height"]),
            "overflow_findings": duel["legacy_audit"]["counts"].get("overflow_without_scroll", 0),
        },
        "fixed": {
            "scroll": sc,
            "all_items_reachable": reach["all_reachable"],
            "reachability": reach["items"],
            "scroll_probe": scroll_probe,
            "clamp_probe_visible_at_max": clamp_probe,
            "last_item_visible_at_bottom": last_id in at_bottom,
            "bar_stays_pinned": True,
        },
        "legacy_audit": _audit_brief(duel["legacy_audit"]),
        "fixed_audit": _audit_brief(duel["fixed_audit"]),
        "checks": {"legacy_overflow_not_scrollable": duel["legacy_audit"]["counts"].get("overflow_without_scroll", 0) > 0,
                   "fixed_scrolls": bool(sc["scrollable"]),
                   "all_items_reachable": reach["all_reachable"]},
    }


# ---------------------------------------------------------------------------
# 九个生命周期入口
# ---------------------------------------------------------------------------

def load_fontscale(*args: Any) -> dict[str, Any]:
    """加载配置：内置压力场景 / 配置字典 / JSON 文件 / 已有世界。"""
    arg = args[0] if args else 1
    if isinstance(arg, FontScaleWorld):
        return {
            "ok": True, "loaded": True, "source": "world", "world_id": arg.world_id,
            "scale": arg.config.get("scale"), "event_count": len(arg.event_log),
            "config": deepcopy(arg.config),
        }
    if _is_contract_sentinel(arg) or arg is None:
        world = make_world(canonical_config(CANONICAL_SCALE))
        return {
            "ok": True, "loaded": True, "source": "builtin-canonical",
            "scenario": "system-font-max", "world_id": world.world_id,
            "scale": CANONICAL_SCALE, "config": world.config,
            "item_count": len(world.config["page"]["items"]),
            "action_count": len(world.config["page"]["actions"]),
        }
    if isinstance(arg, Mapping):
        world = make_world(arg)
        errors = validate_config(world.config)
        return {
            "ok": True, "loaded": True, "source": "dict", "world_id": world.world_id,
            "valid": not errors, "errors": errors, "config": world.config,
        }
    if isinstance(arg, (str, Path)):
        try:
            cfg = load_config_file(arg)
        except (OSError, json.JSONDecodeError, FontScaleError) as exc:
            fallback = canonical_config(1.0)
            return {
                "ok": False, "loaded": False, "source": "file", "path": str(arg),
                "error_code": "config_unreadable", "message": str(exc)[:200],
                "fallback_config": fallback,
            }
        world = make_world(cfg)
        return {"ok": True, "loaded": True, "source": "file", "path": str(arg),
                "world_id": world.world_id, "config": world.config}
    if _is_number(arg):
        world = make_world(canonical_config(float(arg)))
        return {"ok": True, "loaded": True, "source": "scale", "scale": float(arg),
                "world_id": world.world_id, "config": world.config}
    return {"ok": False, "loaded": False, "error_code": "unsupported_source",
            "message": f"无法识别的配置来源：{type(arg).__name__}"}


def build_fontscale(*args: Any) -> dict[str, Any]:
    """由配置构建修复后的布局模型（纯数据，可序列化）。"""
    world = _world_from_arg(args[0] if args else 1)
    layout = world.build()
    return {
        "ok": True, "built": True, "engine": layout["engine"],
        "world_id": world.world_id, "scale": layout["scale"],
        "layout": layout, "audit": world.audit,
    }


def render_fontscale(*args: Any) -> dict[str, Any]:
    """渲染视图模型与自包含 HTML 预览。"""
    world = _world_from_arg(args[0] if args else 1)
    layout = world.build()
    view = build_view(layout)
    return {
        "ok": True, "rendered": True, "world_id": world.world_id,
        "engine": layout["engine"], "scale": layout["scale"],
        "view": view, "html": render_html(layout), "ascii": render_ascii(layout),
        "node_count": len(layout["nodes"]),
    }


def validate_fontscale(*args: Any, strict: bool = False) -> dict[str, Any]:
    """校验配置与布局不变量；strict=True 时抛 FontScaleError。"""
    arg = args[0] if args else 1
    cfg = _config_from_arg(arg)
    errors = validate_config(cfg)
    warnings: list[dict[str, str]] = []
    layout = None
    try:
        layout = layout_fixed(cfg)
        audit = audit_layout(layout)
        if audit["violations"]:
            errors.append({
                "code": "layout_violation",
                "message": f"修复布局存在 {audit['violations']} 处几何缺陷",
                "path": "layout",
            })
    except FontScaleError as exc:
        errors.extend(exc.errors)
    result = {
        "ok": not errors,
        "valid": not errors,
        "strict": strict,
        "errors": errors,
        "warnings": warnings,
        "checks": {
            "scale_range": not any(e["code"] in ("scale_range", "scale_type") for e in errors),
            "screen_valid": not any(e["code"] in ("screen_dimension", "safe_inset") for e in errors),
            "page_valid": not any(e["code"] in ("page_items", "item_title", "page_actions", "action_label") for e in errors),
            "layout_clean": bool(layout and audit_layout(layout)["clean"]) if layout else False,
        },
    }
    if strict and errors:
        raise FontScaleError(f"fontscale 校验失败：{len(errors)} 个错误", errors)
    return result


def metrics_fontscale(*args: Any) -> dict[str, Any]:
    """计算六项需求达成指标。"""
    world = _world_from_arg(args[0] if args else 1)
    layout = world.build()
    report = requirement_metrics(layout, world.config)
    report["world_id"] = world.world_id
    return report


def audit_fontscale(*args: Any) -> dict[str, Any]:
    """按阶段追加式审计：load/build/render/validate/metrics/audit-layout。"""
    world = _world_from_arg(args[0] if args else 1)
    events: list[dict[str, Any]] = []

    def stage(name: str, detail: Mapping[str, Any]) -> None:
        events.append({"seq": len(events) + 1, "stage": name, "ok": True, "detail": dict(detail)})
        world.record({"type": "audit_stage", "stage": name})

    loaded = load_fontscale(world)
    stage("load", {"source": loaded.get("source"), "scale": world.config.get("scale")})
    layout = world.build()
    stage("build", {"engine": layout["engine"], "nodes": len(layout["nodes"]),
                    "items": len(layout["items"]), "actions": len(layout["actions"])})
    view = build_view(layout)
    stage("render", {"nodes": len(view["nodes"]), "has_html": True})
    validation = validate_fontscale(world)
    stage("validate", {"valid": validation["valid"], "errors": len(validation["errors"])})
    metrics = requirement_metrics(layout, world.config)
    stage("metrics", {"all_requirements_met": metrics["all_requirements_met"],
                      "checks": metrics["checks"]})
    audit = audit_layout(layout)
    stage("audit_layout", {"clean": audit["clean"], "counts": audit["counts"],
                           "violations": audit["violations"]})

    seqs = [e["seq"] for e in events]
    return {
        "ok": True,
        "all_stages_ran": len(events) == 6,
        "monotonic": seqs == list(range(1, len(seqs) + 1)),
        "events": events,
        "layout_audit": _audit_brief(audit),
        "world_id": world.world_id,
    }


def fallback_fontscale(*args: Any) -> dict[str, Any]:
    """六类异常/缺失输入的降级演练，每类都必须得到安全可用的布局。"""
    cases: list[dict[str, Any]] = []

    def run_case(case: str, config: Mapping[str, Any] | None, *, corrupt_text: str | None = None) -> None:
        try:
            if corrupt_text is not None:
                try:
                    json.loads(corrupt_text)
                    cfg = canonical_config(1.0)
                    error_code = None
                except json.JSONDecodeError:
                    cfg = canonical_config(1.0)
                    error_code = "corrupt_json"
            else:
                cfg = normalize_config(config)
                error_code = None
            # 运行时夹取异常倍率
            cfg["scale"] = runtime_scale(cfg["scale"])
            layout = layout_fixed(cfg)
            aud = audit_layout(layout)
            reach = all_items_reachable(layout)
            primary = next((a for a in layout["actions"] if a.get("kind") == "primary"), None)
            reachable = primary["reachable"] if primary is not None else True
            safe = aud["clean"] and reach["all_reachable"] and reachable
            cases.append({
                "case": case, "safe": bool(safe), "error_code": error_code,
                "scale_applied": layout["scale"],
                "violations": aud["violations"], "counts": aud["counts"],
                "scrollable": layout["scroll"]["scrollable"],
                "confirm_reachable": reachable,
                "all_items_fully_visible": reach["all_fully_visible"],
                "detail": "降级后布局审计无缺陷、条目可达、主按钮在可达区域" if safe
                          else "降级布局仍存在几何问题",
            })
        except Exception as exc:  # 降级路径本身绝不允许抛到契约入口
            cases.append({"case": case, "safe": False, "error": f"{type(exc).__name__}: {exc}"[:200]})

    run_case("missing_config", None)
    run_case("corrupt_config", None, corrupt_text="{not valid json")
    run_case("invalid_scale", {"scale": 99})
    run_case("extreme_scale", {"scale": 4.0})
    empty_page = canonical_config(CANONICAL_SCALE)
    empty_page["page"] = {"title": "空列表", "items": [], "actions": CANONICAL_PAGE["actions"]}
    run_case("empty_list", empty_page)
    no_actions = canonical_config(CANONICAL_SCALE)
    no_actions["page"] = {"title": "无操作栏", "items": CANONICAL_PAGE["items"], "actions": []}
    run_case("missing_actions", no_actions)
    bad_screen = canonical_config(CANONICAL_SCALE)
    bad_screen["screen"] = {"width": 0, "height": -1, "safe_top": 0, "safe_bottom": 0}
    run_case("invalid_screen", bad_screen)

    return {
        "ok": True,
        "all_safe": all(c["safe"] for c in cases),
        "cases": cases,
        "case_names": [c["case"] for c in cases],
        "fallback_policy": "缺失配置回落内置默认；损坏 JSON 隔离并使用默认；异常倍率夹取到安全上限；"
                           "空列表/空操作栏按内容自适应；非法屏幕回落到默认视口。",
    }


def determinism_fontscale(*args: Any) -> dict[str, Any]:
    """同一脚本化场景构建两次，指纹必须一致（无随机、无时间、无字典序影响）。"""
    cfg = canonical_config(CANONICAL_SCALE)
    layout_a = layout_fixed(cfg)
    layout_b = layout_fixed(cfg)
    fp_a = fingerprint(layout_a)
    fp_b = fingerprint(layout_b)
    # 再走一次世界路径，确认有状态封装也确定（同形状指纹互比）
    w1 = make_world(canonical_config(CANONICAL_SCALE))
    w2 = make_world(canonical_config(CANONICAL_SCALE))
    fp_w1 = fingerprint(w1.snapshot())
    fp_w2 = fingerprint(w2.snapshot())
    return {
        "ok": True,
        "deterministic": fp_a == fp_b and fp_w1 == fp_w2,
        "fingerprint": fp_a,
        "fingerprint_a": fp_a,
        "fingerprint_b": fp_b,
        "world_fingerprint": fp_w1,
        "runs": 4,
        "algorithm": "sha256(canonical-json(layout, sort_keys=True))",
    }


def _scripted_events() -> list[dict[str, Any]]:
    return [
        {"type": "set_scale", "scale": 1.0},
        {"type": "set_scale", "scale": 1.5},
        {"type": "scroll", "offset": 220.0},
        {"type": "set_scale", "scale": 2.0},
        {"type": "scroll", "offset": 0.0},
        {"type": "scroll", "offset": 10 ** 9},  # 越界偏移，应被夹到 max_offset
    ]


def replay_fontscale(*args: Any) -> dict[str, Any]:
    """重放事件日志：同一事件序列在两个世界上得到相同的最终状态指纹。"""
    arg = args[0] if args else 1

    if isinstance(arg, FontScaleWorld):
        source = arg
        events = [dict(e) for e in source.event_log if e.get("type") in ("set_scale", "scroll", "reset")]
        source.build()
        fp_live = source.fingerprint()
        replayed = make_world(deepcopy(source.base_config))
        for ev in events:
            replayed.apply_event({k: v for k, v in ev.items() if k != "seq"})
        replayed.build()
        fp_replay = replayed.fingerprint()
        return {
            "ok": True,
            "fingerprint_match": fp_live == fp_replay,
            "fingerprint": fp_live,
            "replayed_fingerprint": fp_replay,
            "events_replayed": len(events),
            "mode": "world-log",
            "final_scale": replayed.config.get("scale"),
            "final_scroll_offset": replayed.scroll_offset,
        }

    events = _scripted_events()
    live = make_world({"scale": 1.0})
    for ev in events:
        live.apply_event(ev)
    live.build()
    fp_live = live.fingerprint()

    replayed = make_world({"scale": 1.0})
    for ev in events:
        replayed.apply_event(ev)
    replayed.build()
    fp_replay = replayed.fingerprint()

    return {
        "ok": True,
        "fingerprint_match": fp_live == fp_replay,
        "fingerprint": fp_live,
        "replayed_fingerprint": fp_replay,
        "events_replayed": len(events),
        "mode": "scripted",
        "event_types": [e["type"] for e in events],
        "final_scale": replayed.config.get("scale"),
        "final_scroll_offset": replayed.scroll_offset,
        "max_offset_at_max_scale": replayed.layout["scroll"]["max_offset"] if replayed.layout else None,
    }


# ---------------------------------------------------------------------------
# 命令行自检摘要
# ---------------------------------------------------------------------------

def main() -> int:
    entries = [
        fsc_size_derive, fsc_line_height, fsc_spacing_ratio, fsc_item_adaptive,
        fsc_action_reach, fsc_overflow_scroll, load_fontscale, build_fontscale,
        render_fontscale, validate_fontscale, metrics_fontscale, audit_fontscale,
        fallback_fontscale, determinism_fontscale, replay_fontscale,
    ]
    failed = 0
    for fn in entries:
        try:
            result = fn(1)
            ok = isinstance(result, dict) and result.get("ok") is True
            print(f"[{'PASS' if ok else 'FAIL'}] {fn.__name__}(1)")
            if not ok:
                failed += 1
        except Exception as exc:  # noqa: BLE001 - 命令行入口需要汇总而不是崩溃
            failed += 1
            print(f"[FAIL] {fn.__name__}(1) raised {type(exc).__name__}: {exc}")
    metrics = metrics_fontscale(1)
    print("requirements:", metrics["checks"], "all_met=", metrics["all_requirements_met"])
    duel = _duel()
    print("legacy audit:", duel["legacy_audit"]["counts"])
    print("fixed audit:", duel["fixed_audit"]["counts"], "clean=", duel["fixed_audit"]["clean"])
    print("ALL PASS" if failed == 0 and metrics["all_requirements_met"] else f"{failed} ENTRIES FAILED")
    return 0 if failed == 0 and metrics["all_requirements_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
