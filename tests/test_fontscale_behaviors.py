"""系统字号放大布局修复的行为回归测试。

在 ``tests/test_fontscale.py`` 的 15 个契约用例之外，逐条核对题目给出的六个
修复原则与九个生命周期入口。所有断言都基于模块真实计算出的几何数据，不使用
硬编码的“描述性”结论。
"""

from __future__ import annotations

import json

import pytest

import mobile.fontscale as fs


@pytest.fixture(autouse=True)
def _isolate_worlds():
    fs.reset_worlds()
    yield
    fs.reset_worlds()


ENTRIES = [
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
]


# --- 0. 契约：fn(1) 一律返回 JSON 友好的 ok 字典 -----------------------------


@pytest.mark.parametrize("name", ENTRIES)
def test_entries_return_json_friendly_ok_dict(name):
    result = getattr(fs, name)(1)
    assert isinstance(result, dict)
    assert result.get("ok") is True
    json.dumps(result, ensure_ascii=False)  # 报告中不含不可序列化对象


# --- 1. 尺寸按字号派生 -------------------------------------------------------


def test_size_derive_series_monotonic_and_proportional():
    report = fs.fsc_size_derive(1)
    assert report["fix_verified"] is True
    assert report["scale"] == 2.0
    assert report["monotonic"] is True
    assert report["proportional"] is True
    d1 = fs.derive_sizes(1.0)
    d2 = fs.derive_sizes(2.0)
    assert d1["icon_size"] == 24.0
    assert d2["icon_size"] == 48.0          # 图标尺寸随字号翻倍
    assert d2["icon_gap"] == 16.0           # 间距按比例伸缩
    assert d2["button_height"] == 96.0      # 按钮高度由字号/内容派生
    assert d2["button_height"] >= fs.TOUCH_MIN_TARGET
    # 旧实现的盒尺寸与倍率无关
    assert report["legacy_at_max"]["button_height"] == 48.0
    assert report["legacy_at_max"]["icon_size"] == 24.0
    assert report["fixed_audit"]["clean"] is True


def test_derive_respects_touch_floor_at_small_scale():
    d = fs.derive_sizes(0.8)
    assert d["button_height"] >= fs.TOUCH_MIN_TARGET


# --- 2. 行高按内容撑开 -------------------------------------------------------


def test_line_height_fixed_has_no_overlap_legacy_reproduces():
    report = fs.fsc_line_height(1)
    assert report["fix_verified"] is True
    assert report["legacy"]["overlapping_text_blocks"] > 0
    assert report["fixed"]["overlapping_line_pairs"] == 0
    assert report["fixed"]["line_pitches"]["caption"] == 36.4
    # 真实换行度量：窄列 + 大字号下长副标题必须换成多行
    m = fs.measure_text("浙江省杭州市西湖区文三路100号3幢502室", 26.0, 183.0)
    assert m["line_count"] >= 3
    assert m["content_height"] == pytest.approx(m["line_count"] * 36.4, abs=0.2)


# --- 3. 间距按比例伸缩，图标不压文字 -----------------------------------------


def test_spacing_ratio_keeps_icon_text_clearance():
    report = fs.fsc_spacing_ratio(1)
    assert report["fix_verified"] is True
    fixed_row = report["icon_row_fixed"]
    assert fixed_row["overlap_findings"] == 0
    assert fixed_row["intersection_area_px2"] == 0.0
    assert fixed_row["clearance_px"] == fixed_row["derived_gap"] == 16.0
    legacy_row = report["icon_row_legacy"]
    assert legacy_row["overlap_findings"] > 0
    assert legacy_row["intersection_area_px2"] > 64.0


# --- 4. 列表按内容自适应 -----------------------------------------------------


def test_item_adaptive_heights_grow_with_content():
    report = fs.fsc_item_adaptive(1)
    assert report["fix_verified"] is True
    assert report["legacy"]["fixed_item_height_px"] == 72.0
    assert report["legacy"]["clipped_items"] == 4
    assert report["fixed"]["clipped_items"] == 0
    fixed_items = report["fixed"]["items"]
    assert len(fixed_items) == 4
    assert all(it["height"] > 72.0 for it in fixed_items)  # 最大字号下每项都高于写死的 72
    assert report["fixed"]["heights_vary_with_content"] is True
    # 直接核对布局节点：每个条目高度等于内容推导值
    layout = fs.build_fontscale(1)["layout"]
    for item in layout["items"]:
        assert item["adaptive"] is True
        assert item["height"] >= item["text_height"] + 2 * layout["derived"]["item_padding_y"] - 1.0


# --- 5. 操作栏按可达区域 -----------------------------------------------------


def test_action_reach_confirm_button_visible_and_touchable():
    report = fs.fsc_action_reach(1)
    assert report["fix_verified"] is True
    leg = report["legacy"]["confirm"]
    assert leg["offscreen"] is True
    assert leg["overflow_bottom_px"] > 0
    assert leg["visible_height_px"] <= 4.0     # 确认按钮几乎完全在屏幕外
    fix = report["fixed"]["confirm"]
    assert fix["reachable"] is True
    assert fix["fully_visible"] is True
    assert fix["touch_target_ok"] is True
    rect = fix["rect"]
    H = report["reachable_zone"]["bottom"] + 34.0
    assert rect["y"] >= 0 and rect["y"] + rect["height"] <= H + 0.5
    assert rect["height"] >= fs.TOUCH_MIN_TARGET - 0.5
    assert report["sweep_all_reachable"] is True
    assert {row["strategy"] for row in report["scale_sweep"]} <= {"row", "column"}


def test_bar_degrades_row_to_column_at_max_scale():
    layout = fs.build_fontscale(1)["layout"]
    assert layout["regions"]["action_bar"]["strategy"] == "column"
    # 默认倍率下横排放得下
    default_layout = fs.layout_fixed(fs.canonical_config(1.0))
    assert default_layout["regions"]["action_bar"]["strategy"] == "row"


# --- 6. 布局按溢出滚动 -------------------------------------------------------


def test_overflow_scroll_reaches_every_item():
    report = fs.fsc_overflow_scroll(1)
    assert report["fix_verified"] is True
    sc = report["fixed"]["scroll"]
    assert sc["scrollable"] is True
    assert sc["max_offset"] > 0
    assert report["fixed"]["all_items_reachable"] is True
    assert report["fixed"]["last_item_visible_at_bottom"] is True
    assert report["legacy"]["overflow_findings"] > 0
    assert report["legacy"]["scrollable"] is False

    layout = fs.build_fontscale(1)["layout"]
    reach = fs.all_items_reachable(layout)
    assert reach["all_reachable"] is True
    assert reach["all_fully_visible"] is True
    # 超大偏移被夹取到 max_offset，滚到底时最后一个条目可见
    visible = fs.scroll_visible_items(layout, 10 ** 9)
    assert "remark" in visible
    assert fs.scroll_visible_items(layout, 0)[0] == "addr"


def test_scale_sweep_always_clean_and_reachable():
    for scale in (0.8, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0, 2.25):
        layout = fs.layout_fixed({"scale": scale})
        audit = fs.audit_layout(layout)
        assert audit["clean"], (scale, audit["findings"][:3])
        confirm = next(a for a in layout["actions"] if a["id"] == "confirm")
        assert confirm["reachable"] is True, scale
        assert confirm["height_px"] >= fs.TOUCH_MIN_TARGET - 0.5


def test_legacy_layout_reproduces_all_six_defect_codes():
    legacy = fs.layout_legacy(fs.canonical_config(2.0))
    audit = fs.audit_layout(legacy)
    for code in fs.FINDING_CODES:
        assert audit["counts"].get(code, 0) > 0, (code, audit["counts"])


# --- 7. 生命周期入口 ---------------------------------------------------------


def test_build_render_view_and_html():
    built = fs.build_fontscale(1)
    assert built["ok"] is True
    assert built["layout"]["engine"] == "derived-font-scale"
    assert built["audit"]["clean"] is True

    rendered = fs.render_fontscale(1)
    assert rendered["ok"] is True
    html = rendered["html"]
    assert "<!doctype html>" in html
    assert "确认提交" in html and "确认订单" in html
    assert "clip-layer" in html          # 列表裁剪/滚动层
    assert "action-bar" in html
    view = rendered["view"]
    assert len(view["nodes"]) > 10


def test_validate_accepts_canonical_and_rejects_bad_config():
    ok = fs.validate_fontscale(1)
    assert ok["valid"] is True and ok["errors"] == []
    bad_scale = fs.validate_fontscale({"scale": 99})
    assert bad_scale["valid"] is False
    assert any(e["code"] == "scale_range" for e in bad_scale["errors"])
    bad_screen = fs.validate_fontscale({"screen": {"width": 0, "height": 0}})
    assert bad_screen["valid"] is False
    assert any(e["code"] == "screen_dimension" for e in bad_screen["errors"])
    with pytest.raises(fs.FontScaleError):
        fs.validate_fontscale({"scale": -1}, strict=True)


def test_metrics_all_six_requirements_met():
    report = fs.metrics_fontscale(1)
    assert report["all_requirements_met"] is True
    assert set(report["checks"]) == {
        "size_derived",
        "line_height_content_driven",
        "spacing_proportional",
        "list_item_adaptive",
        "action_bar_reachable",
        "overflow_scroll",
    }
    assert all(report["checks"].values())


def test_audit_stages_monotonic():
    report = fs.audit_fontscale(1)
    assert report["all_stages_ran"] is True
    assert report["monotonic"] is True
    seqs = [e["seq"] for e in report["events"]]
    assert seqs == list(range(1, len(seqs) + 1))
    assert [e["stage"] for e in report["events"]] == [
        "load", "build", "render", "validate", "metrics", "audit_layout",
    ]


def test_fallback_battery_all_safe():
    report = fs.fallback_fontscale(1)
    assert report["all_safe"] is True
    names = set(report["case_names"])
    assert {
        "missing_config", "corrupt_config", "invalid_scale", "extreme_scale",
        "empty_list", "missing_actions", "invalid_screen",
    } <= names
    for case in report["cases"]:
        assert case["safe"] is True, case


def test_determinism_across_calls():
    a = fs.determinism_fontscale(1)
    b = fs.determinism_fontscale(1)
    assert a["deterministic"] is True
    assert a["fingerprint"] == b["fingerprint"]
    assert a["fingerprint_a"] == a["fingerprint_b"]


def test_replay_scripted_and_world_log():
    report = fs.replay_fontscale(1)
    assert report["fingerprint_match"] is True
    assert report["events_replayed"] == 6
    assert report["final_scale"] == 2.0
    assert report["final_scroll_offset"] == report["max_offset_at_max_scale"]  # 越界偏移被夹取

    world = fs.make_world()
    world.set_scale(2.0)
    world.scroll_to(300)
    replay = fs.replay_fontscale(world)
    assert replay["fingerprint_match"] is True
    assert replay["events_replayed"] >= 2


# --- 8. 配置加载与存储 -------------------------------------------------------


def test_load_dict_and_file_roundtrip(tmp_path):
    loaded = fs.load_fontscale({"scale": 1.3})
    assert loaded["loaded"] is True
    assert loaded["config"]["scale"] == 1.3

    cfg_path = tmp_path / "fontscale.json"
    cfg_path.write_text(json.dumps(fs.canonical_config(1.75), ensure_ascii=False), encoding="utf-8")
    from_file = fs.load_fontscale(str(cfg_path))
    assert from_file["loaded"] is True
    assert from_file["config"]["scale"] == 1.75

    corrupt = tmp_path / "bad.json"
    corrupt.write_text("{not json", encoding="utf-8")
    bad = fs.load_fontscale(str(corrupt))
    assert bad["loaded"] is False
    assert bad["error_code"] == "config_unreadable"


def test_config_store_roundtrip_and_quarantine(tmp_path):
    store = fs.ConfigStore(tmp_path)
    store.save("cfg", {"scale": 1.3})
    assert store.load("cfg")["scale"] == 1.3

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("@@broken@@", encoding="utf-8")
    store2 = fs.ConfigStore(corrupt)  # 直接指向文件
    assert store2.load() is None
    assert list(tmp_path.glob("corrupt.json.quarantine*.json"))


def test_original_contract_file_unchanged_shape():
    """原始契约文件仍声明 15 个参数化用例（本套件不修改它）。"""
    from pathlib import Path

    original = Path(__file__).with_name("test_fontscale.py").read_text(encoding="utf-8")
    assert original.count("(1,)),") == 15
    assert "def test_contract" in original
    assert "mobile.fontscale" in original
