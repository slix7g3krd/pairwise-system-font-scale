"""系统字号放大布局修复的行为自检（不依赖 pytest，纯标准库）。

运行：python3 -I verify_behaviors.py
脚本自行把仓库根目录加入 sys.path，因此可以用 -I 隔离模式直接运行。
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

import mobile.fontscale as fs  # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    status = "PASS" if cond else "FAIL"
    if not cond:
        ok = False
    print(f"[{status}] {name} {detail}")


ENTRIES = [
    "fsc_size_derive", "fsc_line_height", "fsc_spacing_ratio",
    "fsc_item_adaptive", "fsc_action_reach", "fsc_overflow_scroll",
    "load_fontscale", "build_fontscale", "render_fontscale",
    "validate_fontscale", "metrics_fontscale", "audit_fontscale",
    "fallback_fontscale", "determinism_fontscale", "replay_fontscale",
]

# 0. 契约入口 fn(1) 均为 ok 字典且可 JSON 序列化
import json  # noqa: E402

for name in ENTRIES:
    result = getattr(fs, name)(1)
    check(
        f"{name}(1) 返回 ok 字典",
        isinstance(result, dict) and result.get("ok") is True,
        str(result.get("error", ""))[:120],
    )
    try:
        json.dumps(result, ensure_ascii=False)
        serializable = True
    except (TypeError, ValueError):
        serializable = False
    check(f"{name}(1) 可 JSON 序列化", serializable)

# 1. 尺寸按字号派生
size = fs.fsc_size_derive(1)
d1, d2 = fs.derive_sizes(1.0), fs.derive_sizes(2.0)
check("尺寸随字号单调派生", size["fix_verified"] and size["monotonic"] and size["proportional"])
check("图标/间距/按钮高度按倍率派生",
      d1["icon_size"] == 24.0 and d2["icon_size"] == 48.0
      and d2["icon_gap"] == 16.0 and d2["button_height"] == 96.0)
check("修复布局审计零缺陷", size["fixed_audit"]["clean"] is True)
check("旧布局保留固定常量证据", size["legacy_at_max"]["button_height"] == 48.0)

# 2. 行高按内容撑开
lh = fs.fsc_line_height(1)
check("旧实现行重叠复现", lh["legacy"]["overlapping_text_blocks"] > 0)
check("修复后无行重叠", lh["fixed"]["overlapping_line_pairs"] == 0)
m = fs.measure_text("浙江省杭州市西湖区文三路100号3幢502室", 26.0, 183.0)
check("大字号长文本确实换行多行", m["line_count"] >= 3, f"lines={m['line_count']}")

# 3. 间距按比例伸缩
sp = fs.fsc_spacing_ratio(1)
check("图标文字间隙保留且无相交",
      sp["fix_verified"] and sp["icon_row_fixed"]["overlap_findings"] == 0
      and sp["icon_row_fixed"]["clearance_px"] == 16.0)
check("旧实现图标压文字复现", sp["icon_row_legacy"]["overlap_findings"] > 0
      and sp["icon_row_legacy"]["intersection_area_px2"] > 64)

# 4. 列表按内容自适应
item = fs.fsc_item_adaptive(1)
check("旧列表 4 项被裁切", item["legacy"]["clipped_items"] == 4)
check("修复列表零裁切且高度随内容",
      item["fixed"]["clipped_items"] == 0 and item["fix_verified"]
      and all(it["height"] > 72 for it in item["fixed"]["items"]))

# 5. 操作栏按可达区域
reach = fs.fsc_action_reach(1)
leg_confirm = reach["legacy"]["confirm"]
fix_confirm = reach["fixed"]["confirm"]
check("旧确认按钮超出屏幕", leg_confirm["offscreen"] and leg_confirm["overflow_bottom_px"] > 0,
      f"bottom={leg_confirm['rect']['y'] + leg_confirm['rect']['height']}")
check("新确认按钮在可达区域且触控达标",
      fix_confirm["reachable"] and fix_confirm["fully_visible"]
      and fix_confirm["touch_target_ok"] and reach["sweep_all_reachable"])
check("最大档位按钮由横排降级纵排",
      reach["fixed"]["strategy"] == "column"
      and fs.layout_fixed(fs.canonical_config(1.0))["regions"]["action_bar"]["strategy"] == "row")

# 6. 溢出滚动
ov = fs.fsc_overflow_scroll(1)
sc = ov["fixed"]["scroll"]
check("最大字号下列表可滚动且偏移为正",
      ov["fix_verified"] and sc["scrollable"] and sc["max_offset"] > 0,
      f"max_offset={sc['max_offset']}")
layout = fs.build_fontscale(1)["layout"]
check("所有条目可滚动到达、滚到底可见末项",
      fs.all_items_reachable(layout)["all_reachable"]
      and "remark" in fs.scroll_visible_items(layout, 10 ** 9))
check("旧布局溢出无滚动复现", ov["legacy"]["overflow_findings"] > 0)

# 7. 全倍率扫描：修复布局始终干净且主按钮可达
sweep_ok = True
for s in (0.8, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0, 2.25):
    lay = fs.layout_fixed({"scale": s})
    aud = fs.audit_layout(lay)
    confirm = next(a for a in lay["actions"] if a["id"] == "confirm")
    if not aud["clean"] or not confirm["reachable"]:
        sweep_ok = False
        print("  sweep failure at", s, aud["counts"], confirm["rect"])
check("0.8–2.25 倍率扫描全部干净可达", sweep_ok)

# 8. 旧布局在最大档位复现全部六类缺陷
legacy_audit = fs.audit_layout(fs.layout_legacy(fs.canonical_config(2.0)))
check("旧布局六类缺陷齐全", all(legacy_audit["counts"].get(code, 0) > 0 for code in fs.FINDING_CODES),
      str(legacy_audit["counts"]))

# 9. 管线入口
check("validate 接受 canonical", fs.validate_fontscale(1)["valid"] is True)
bad = fs.validate_fontscale({"scale": 99})
check("validate 拒绝非法倍率", bad["valid"] is False
      and any(e["code"] == "scale_range" for e in bad["errors"]))
try:
    fs.validate_fontscale({"scale": -1}, strict=True)
    check("strict 模式抛 FontScaleError", False)
except fs.FontScaleError:
    check("strict 模式抛 FontScaleError", True)

metrics = fs.metrics_fontscale(1)
check("六项需求全部达成", metrics["all_requirements_met"]
      and all(metrics["checks"].values()), str(metrics["checks"]))

audit = fs.audit_fontscale(1)
seqs = [e["seq"] for e in audit["events"]]
check("审计阶段单调完整", audit["all_stages_ran"] and seqs == list(range(1, len(seqs) + 1)))

fb = fs.fallback_fontscale(1)
check("七类降级全部安全", fb["all_safe"],
      str([(c["case"], c["safe"]) for c in fb["cases"]]))

det_a = fs.determinism_fontscale(1)
det_b = fs.determinism_fontscale(1)
check("确定性指纹一致", det_a["deterministic"] and det_a["fingerprint"] == det_b["fingerprint"])

rp = fs.replay_fontscale(1)
check("脚本事件重放指纹匹配", rp["fingerprint_match"] and rp["events_replayed"] == 6)
world = fs.make_world()
world.set_scale(2.0)
world.scroll_to(300)
rp_w = fs.replay_fontscale(world)
check("世界事件日志重放指纹匹配", rp_w["fingerprint_match"], str(rp_w))

rendered = fs.render_fontscale(1)
check("HTML 渲染包含关键结构",
      "<!doctype html>" in rendered["html"] and "确认提交" in rendered["html"]
      and "clip-layer" in rendered["html"] and "id='action-bar'" in rendered["html"])

print()
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
