# pairwise-system-font-scale

## 领域

应用开发

## 主题

系统字号放大后的布局

## 说明

尺寸按字号派生、行高按内容撑开、间距按比例伸缩、列表按内容自适应、
操作栏按可达区域、布局按溢出滚动。

## 目录

- `mobile/__init__.py`
- `mobile/fontscale.py`：纯标准库的确定性字号缩放布局仿真内核，15 个入口全部实现
- `tests/test_fontscale.py`：15 个参数化契约用例（原始文件，未改动）
- `tests/test_fontscale_behaviors.py`：35 个行为回归用例，逐条核对六项修复
- `verify_behaviors.py`：不依赖 pytest 的自检脚本（`python3 -I verify_behaviors.py`）
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q          # 50 passed（15 契约 + 35 行为）
python3 -I verify_behaviors.py
python -m mobile.fontscale   # 打印 15 个入口与六项需求的自检摘要
```

初始状态：15 个用例全部失败（函数全部抛出 `NotImplementedError`）。
实现后：`python -m pytest -q` 为 50 passed，`verify_behaviors.py` 输出 ALL PASS。

## 契约约定

契约测试统一以 `fn(1)` 调用每个入口。这里的 `1` 是“内置最大字号压力场景”
（系统字号倍率 2.0，390×844 视口、4 条多行列表项、取消/确认两个按钮）的
选择符，不是字号倍率。需要指定倍率时可传 0.5–3.0 的数字、配置字典、JSON 文件
路径或 `FontScaleWorld` 有状态对象。所有入口返回 JSON 友好的字典，
`ok` 表示入口是否成功执行，`valid` / `fix_verified` 表示业务判定。

## 六个修复原语与对应机制

模块同时维护两套布局：`layout_legacy` 复现题目描述的固定像素失败环境，
`layout_fixed` 是修复后的派生布局；`audit_layout` 对任意布局做六类几何审计
（`text_truncated` / `line_overlap` / `icon_text_overlap` /
`content_clipped` / `action_offscreen` / `overflow_without_scroll`）。
最大字号场景下旧布局审计出全部六类缺陷，修复布局审计零缺陷，且 0.8–2.25
倍率扫描全部干净、主按钮始终可达。

| 入口 | 修复原则 | 真实计算 |
| --- | --- | --- |
| `fsc_size_derive` | 尺寸按字号派生 | `derive_sizes(scale)` 让字号、按钮/图标/间距/头部高度全部等于设计基准 × 倍率；按钮高度另取 44px 触控下限与文字行盒内容高度；输出 6 档倍率的单调序列 |
| `fsc_line_height` | 行高按内容撑开 | 行高 = 字号 × 1.4 随倍率派生；`measure_text` 按字宽模型（CJK 1.0em、拉丁 0.56em）贪心换行，文本块高度 = 行数 × 行高；旧实现固定 20px 行高在 32–40px 字号下产生 11 处行重叠 |
| `fsc_spacing_ratio` | 间距按比例伸缩 | gap/padding/图标尺寸统一乘倍率；图标与文字是流式槽位（文字 x = 图标右缘 + 派生间隙），最大档间隙 16px、相交面积 0；旧实现图标与文字共用固定左锚点，相交面积约 432px²/行 |
| `fsc_item_adaptive` | 列表按内容自适应 | 列表项高度 = 2×内边距 + max(派生图标尺寸, 标题与换行副标题文本块)；最大档 4 个条目高度均超过写死的 72px 且零裁切；旧实现 4 项全部被 72px 行高裁切 |
| `fsc_action_reach` | 操作栏按可达区域 | 操作栏钉在底部安全区之上，高度由按钮内容派生；宽度不足时横排自动降级纵排（最大档为纵排，默认档为横排）；主按钮底边 = 屏幕高 − 安全区 − 内边距，触控高度 ≥ 44px；旧布局确认按钮矩形 y=840..888，超出 844 屏高 44px，可见高度仅 4px |
| `fsc_overflow_scroll` | 布局按溢出滚动 | 头部与操作栏固定，中间列表视口承担溢出；`scroll` 给出内容高/视口高/最大偏移并夹取滚动偏移；`scroll_visible_items` 与 `all_items_reachable` 验证滚到底可见末项；旧根容器内容高 912 > 844 且不可滚动 |

## 九个生命周期入口

- `load_fontscale`：加载内置压力场景 / 配置字典 / JSON 文件 / 已有世界；
  损坏文件返回 `config_unreadable` 并附回落配置。
- `build_fontscale`：构建修复布局模型（含全部节点矩形、文字度量、审计结果）。
- `render_fontscale`：输出视图模型、自包含 HTML 预览（列表为真实可滚动裁剪层，
  产物示例见 `artifacts/fontscale-preview-max.html` 与
  `artifacts/fontscale-legacy-baseline.html`）和 ASCII 区域图。
- `validate_fontscale`：校验倍率区间、屏幕/安全区、令牌、列表项与按钮；
  `strict=True` 抛 `FontScaleError`（携带结构化错误）。
- `metrics_fontscale`：输出六项需求达成布尔检查与几何证据。
- `audit_fontscale`：load/build/render/validate/metrics/audit-layout 六阶段
  追加式事件，序号连续单调。
- `fallback_fontscale`：missing_config、corrupt_config、invalid_scale、
  extreme_scale、empty_list、missing_actions、invalid_screen 七类降级全部安全。
- `determinism_fontscale`：同一场景多次构建的 SHA-256 指纹一致。
- `replay_fontscale`：重放脚本事件或 `FontScaleWorld.event_log`，
  两个世界最终状态指纹匹配；越界滚动偏移被夹取。

另有 `FontScaleWorld` 有状态世界、`ConfigStore`（内存/JSON 文件，损坏文件
隔离为 `*.quarantine.json`）、`make_world` / `reset_worlds` 等辅助 API。
整个模块只使用 Python 标准库，无外部依赖。
