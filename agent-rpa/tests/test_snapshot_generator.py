"""
SnapshotGenerator 单元测试（V0.2 阶段 A3）

覆盖：
- element_id 生命周期：每次 generate() 重置（Issue 17）
- selector 优先级与 CSS 转义（Issue 16 / V0.2 计划 2.3）

使用 Mock Page，不启动真实浏览器。
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from agent.browser.snapshot import SnapshotGenerator


def make_el(tag="button", text="", attributes=None):
    """构造带指定属性的 Mock 元素"""
    el = AsyncMock()
    el.evaluate = AsyncMock(return_value=tag)
    el.is_visible = AsyncMock(return_value=True)
    el.inner_text = AsyncMock(return_value=text)
    attrs = attributes or {}
    el.get_attribute = AsyncMock(side_effect=lambda attr: attrs.get(attr, ""))
    el.bounding_box = AsyncMock(return_value=None)
    return el


def make_page(*element_groups):
    """构造 query_selector_all 按序返回各分组元素的 Page Mock。

    逐元素路径调用顺序：buttons → clickables → inputs → links → texts → selects。
    clickables 查询（#16 新增）在单元测试中恒返回空（真实行为由
    test_snapshot_frame.py 覆盖），调用方沿用旧语义按 5 类分组即可。
    """
    groups = list(element_groups)
    index = 0

    async def _qsa(selector):
        nonlocal index
        if selector == SnapshotGenerator.SELECTOR_CLICKABLE_ALONE:
            return []
        if index < len(groups):
            result = groups[index]
            index += 1
            return result
        return []

    page = AsyncMock()
    page.title = AsyncMock(return_value="测试页")
    page.url = "https://example.com"
    page.query_selector_all = _qsa
    return page


# ═══════════════════════════════════════════════════════════════
# element_id 生命周期（Issue 17）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_element_id_resets_between_generations():
    """连续两次 generate() 的 element_id 都从 e1 重新开始，不再持续累加"""
    empty = [], [], [], []
    page = make_page(
        [make_el(tag="button", text="登录")], *empty,
        [make_el(tag="button", text="登录")], *empty,
    )
    sg = SnapshotGenerator(page)
    snap1 = await sg.generate()
    snap2 = await sg.generate()

    assert snap1.buttons[0].element_id == "e1"
    assert snap2.buttons[0].element_id == "e1"


# ═══════════════════════════════════════════════════════════════
# selector 优先级（V0.2 计划 2.3）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_selector_priority_testid_over_id():
    """data-testid 优先级最高"""
    el = make_el(tag="button", text="登录", attributes={
        "id": "btn-id",
        "data-testid": "login-btn",
        "role": "button",
        "aria-label": "登录按钮",
    })
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == '[data-testid="login-btn"]'


@pytest.mark.asyncio
async def test_selector_priority_id_over_aria():
    """id 优先级高于 aria-label"""
    el = make_el(tag="button", text="登录", attributes={
        "id": "btn-id",
        "aria-label": "登录按钮",
    })
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == "#btn-id"


@pytest.mark.asyncio
async def test_selector_priority_aria_over_text():
    """aria-label 优先级高于 has-text"""
    el = make_el(tag="button", text="登录", attributes={"aria-label": "登录按钮"})
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == '[aria-label="登录按钮"]'


@pytest.mark.asyncio
async def test_selector_has_text_fallback():
    """无属性时回退到 tag:has-text()"""
    el = make_el(tag="button", text="登录")
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == 'button:has-text("登录")'


@pytest.mark.asyncio
async def test_selector_tag_fallback():
    """无属性无文本时回退到标签名"""
    el = make_el(tag="input", text="")
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "input", "")
    assert selector == "input"


# ═══════════════════════════════════════════════════════════════
# selector CSS 转义（Issue 16）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_id_with_special_chars_escaped():
    """id 含 . : 等特殊字符时正确转义，原始字符不直接出现"""
    el = make_el(tag="div", text="内容", attributes={"id": "a.b:c"})
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "div", "内容")
    assert "a.b:c" not in selector
    assert selector == "#a\\2e b\\3a c"


@pytest.mark.asyncio
async def test_id_starting_with_digit_escaped():
    """首字符为数字的 id 必须转义，否则是非法 CSS 标识符"""
    el = make_el(tag="div", text="内容", attributes={"id": "123"})
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "div", "内容")
    assert selector == "#\\31 23"


@pytest.mark.asyncio
async def test_testid_with_quote_and_backslash_escaped():
    """data-testid 含引号与反斜杠时正确转义"""
    el = make_el(tag="button", text="登录", attributes={"data-testid": 'a"b\\c'})
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == '[data-testid="a\\"b\\\\c"]'


@pytest.mark.asyncio
async def test_aria_with_quote_escaped():
    """aria-label 含引号时正确转义"""
    el = make_el(tag="button", text="登录", attributes={"aria-label": '点"击"'})
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", "登录")
    assert selector == '[aria-label="点\\"击\\""]'


@pytest.mark.asyncio
async def test_text_selector_quote_escaped():
    """has-text 文本含引号时正确转义"""
    el = make_el(tag="button", text='点击"确定"')
    sg = SnapshotGenerator(AsyncMock())
    selector = await sg._build_selector(el, "button", '点击"确定"')
    assert selector == 'button:has-text("点击\\"确定\\"")'


# ═══════════════════════════════════════════════════════════════
# 页面关闭防御（Terminal#146-766）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_generate_returns_empty_snapshot_when_page_closed():
    """页面被关闭（TargetClosedError）时 generate() 不崩溃，返回空 Snapshot"""
    page = make_page()
    page.title = AsyncMock(side_effect=Exception("Target page, context or browser has been closed"))
    sg = SnapshotGenerator(page)

    snap = await sg.generate()

    assert snap.title == ""
    assert snap.url == ""
    assert snap.loading is True
    assert snap.is_empty()


# ═══════════════════════════════════════════════════════════════
# 纯图标按钮保留（待解决问题 #24）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_icon_button_kept_with_placeholder():
    """无文本/aria-label 的纯图标按钮以「图标按钮#序号」占位保留（#24）"""
    btn = make_el(tag="button", text="")
    page = make_page(
        [btn],  # buttons
        [], [], [], [],  # clickables / inputs / links / texts / selects
    )
    sg = SnapshotGenerator(page)

    snapshot = await sg.generate()

    assert len(snapshot.buttons) == 1
    assert snapshot.buttons[0].text == "图标按钮#1"


# ═══════════════════════════════════════════════════════════════
# JS 弹窗记录填充 Snapshot.dialogs（待解决问题 #50）
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_generate_fills_dialogs_from_provider():
    """配置 dialog_provider 后，Snapshot.dialogs 透传弹窗记录（#50）"""
    btn = make_el(tag="button", text="删除")
    page = make_page(
        [btn],  # buttons
        [], [], [], [],
    )
    sg = SnapshotGenerator(
        page,
        dialog_provider=lambda: [
            {"type": "confirm", "message": "确定删除?", "handled": True},
        ],
    )

    snapshot = await sg.generate()

    assert len(snapshot.dialogs) == 1
    assert snapshot.dialogs[0]["type"] == "confirm"
    assert snapshot.dialogs[0]["message"] == "确定删除?"


@pytest.mark.asyncio
async def test_generate_dialogs_empty_without_provider():
    """未配置 dialog_provider 时 Snapshot.dialogs 保持空（#50 默认行为）"""
    btn = make_el(tag="button", text="删除")
    page = make_page(
        [btn],  # buttons
        [], [], [], [],
    )
    sg = SnapshotGenerator(page)

    snapshot = await sg.generate()

    assert snapshot.dialogs == []


@pytest.mark.asyncio
async def test_generate_dialogs_ignores_provider_errors():
    """dialog_provider 抛异常时保持空列表，不阻断 generate（#50）"""
    btn = make_el(tag="button", text="删除")
    page = make_page(
        [btn],  # buttons
        [], [], [], [],
    )
    sg = SnapshotGenerator(page, dialog_provider=_raising_dialog_provider)

    snapshot = await sg.generate()

    assert snapshot.dialogs == []
    assert len(snapshot.buttons) == 1  # 主流程不受影响


def _raising_dialog_provider():
    raise RuntimeError("provider down")


# ═══════════════════════════════════════════════════════════════
# 待解决问题 #62：extract_timeout 与 frame_load_timeout 解耦 + incomplete 标记
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_extract_timeout_decoupled_from_frame_load_timeout():
    """#62：frame_load_timeout 很小（10ms）时，批量 JS 提取仍按 extract_timeout 完整返回。"""
    import asyncio
    from playwright.async_api import Frame, Page

    page = MagicMock(spec=Page)
    page.title = AsyncMock(return_value="慢提取页")
    page.url = "https://example.com"
    page.main_frame = MagicMock(spec=Frame)
    page.main_frame.query_selector_all = AsyncMock(return_value=[])

    async def slow_eval(script):
        await asyncio.sleep(0.05)  # 50ms > frame_load_timeout(10ms)，但 < extract_timeout(1000ms)
        return {
            "buttons": [{"tag": "button", "text": "提交", "visible": True, "attrs": {}}],
            "clickables": [], "inputs": [], "links": [], "texts": [], "selects": [],
        }

    page.main_frame.evaluate = slow_eval
    page.evaluate = AsyncMock(return_value=False)

    sg = SnapshotGenerator(page, frame_load_timeout=10, extract_timeout=1000)
    snap = await sg.generate()
    assert snap.incomplete is False
    assert len(snap.buttons) == 1
    assert snap.buttons[0].text == "提交"


@pytest.mark.asyncio
async def test_extract_timeout_marks_snapshot_incomplete():
    """#62：批量 JS 提取超过 extract_timeout 时，Snapshot.incomplete 标记为 True。"""
    import asyncio
    from playwright.async_api import Frame, Page

    page = MagicMock(spec=Page)
    page.title = AsyncMock(return_value="超时页")
    page.url = "https://example.com"
    page.main_frame = MagicMock(spec=Frame)
    page.main_frame.query_selector_all = AsyncMock(return_value=[])

    async def hung_eval(script):
        await asyncio.sleep(0.2)
        return {}

    page.main_frame.evaluate = hung_eval
    page.evaluate = AsyncMock(return_value=False)

    sg = SnapshotGenerator(page, extract_timeout=10)
    snap = await sg.generate()
    assert snap.incomplete is True
    assert snap.buttons == []
