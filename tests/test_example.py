"""示例测试 —— 不依赖真机,用于验证整条闭环(demo_smoke 任务指向这里)。

真实的 app 用例请在本目录新增 test_*.py,用 Appium 驱动设备。
沉淀后到 tasks/examples.py 登记成 TaskSpec,即可走"现成脚本"快路径。
"""


def test_demo_smoke_pass():
    """一个必然通过的示例,代表"现成脚本"成功跑通。"""
    assert 1 + 1 == 2


def test_demo_smoke_basic_string():
    assert "kiro".upper() == "KIRO"
