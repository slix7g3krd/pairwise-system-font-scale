import pytest
import mobile.fontscale as mod

CASES = [
    ("fsc_size_derive", (1,)),
    ("fsc_line_height", (1,)),
    ("fsc_spacing_ratio", (1,)),
    ("fsc_item_adaptive", (1,)),
    ("fsc_action_reach", (1,)),
    ("fsc_overflow_scroll", (1,)),
    ("load_fontscale", (1,)),
    ("build_fontscale", (1,)),
    ("render_fontscale", (1,)),
    ("validate_fontscale", (1,)),
    ("metrics_fontscale", (1,)),
    ("audit_fontscale", (1,)),
    ("fallback_fontscale", (1,)),
    ("determinism_fontscale", (1,)),
    ("replay_fontscale", (1,)),
]

@pytest.mark.parametrize("fn_name,args", CASES)
def test_contract(fn_name, args):
    fn = getattr(mod, fn_name)
    assert fn(*args) is not None
