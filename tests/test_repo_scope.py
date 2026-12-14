"""仓库范围守卫：本仓库只保留通用问答逻辑，不携带业务示例与样例知识库。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_legacy_referral_and_sample_kb_are_absent():
    assert not (ROOT / "referral").exists()
    assert not (ROOT / "data" / "kb_source").exists()
