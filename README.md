# pairwise-system-font-scale

## 领域

应用开发

## 主题

系统字号放大后的布局

## 说明

尺寸按字号派生、行高按内容撑开、布局按溢出滚动。

## 目录

- `mobile/__init__.py`
- `mobile/fontscale.py`：15 个待实现函数，当前全部抛出 `NotImplementedError`
- `tests/test_fontscale.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

初始状态：15 个用例全部失败。
