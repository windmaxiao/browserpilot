"""
BrowserTool 单元测试（V0.2）

覆盖 click() 的 page_changed 判定增强（Issue 10）：
- URL 不变、标题不变但 DOM 变化 → page_changed=True（SPA 场景）
- URL/标题/DOM 均不变 → page_changed=False
- URL 变化仍能正确识别

使用 AsyncMock Page 对象，不启动真实浏览器。
"""

import sys
sys.path.insert(0, ".")

from unittest.mock import AsyncMock, MagicMock

import pytest
from agent.browser.playwright import BrowserTool


def make_page_mock():
    """构造带 locator / url / title / evaluate 的 Page Mock"""
    page = AsyncMock()
    locator = AsyncMock()
    locator.wait_for = AsyncMock()
    locator.click = AsyncMock()
    page.locator = MagicMock(return_value=locator)
    page.title = AsyncMock(return_value="页面标题")
    page.wait_for_load_state = AsyncMock()
    page.url = "https://example.com"
    # BrowserTool 构造时 page.on("dialog", ...)（待解决问题 #50）。
    # 真实 Playwright 的 on 是同步注册；用同步 MagicMock 避免 AsyncMock 产生
    # "coroutine was never awaited" 警告。
    page.on = MagicMock()
    page.remove_listener = MagicMock()
    # _page_fingerprint 跨 frame 遍历（#5），Mock 仅主页面一个 frame
    page.frames = [page]
    return page, locator


def make_new_tab_page_mock():
    """构造点击后出现新标签页的 Page Mock（模拟 target=_blank 链接）"""
    page, locator = make_page_mock()
    new_page = AsyncMock()
    new_page.url = "https://baike.baidu.com/item/北京时间"
    new_page.title = AsyncMock(return_value="北京时间 - 百度百科")
    new_page.wait_for_load_state = AsyncMock()
    new_page.is_closed = MagicMock(return_value=False)
    context = MagicMock(pages=[page])
    page.context = context
    # 点击后新标签页出现
    locator.click = AsyncMock(
        side_effect=lambda **kw: setattr(context, "pages", [page, new_page])
    )
    return page, new_page, locator


class TestClickPageChanged:

    @pytest.mark.asyncio
    async def test_click_detects_dom_change(self):
        """URL/标题不变但 DOM 变化 → page_changed=True（SPA 场景）"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},   # 点击前
            {"elements": 15, "text_len": 200},   # 点击后（结果渲染）
        ])
        tool = BrowserTool(page)
        obs = await tool.click("#btn")
        assert obs.success is True
        assert obs.page_changed is True

    @pytest.mark.asyncio
    async def test_click_no_change_returns_false(self):
        """URL/标题/DOM 均不变 → page_changed=False"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},
            {"elements": 10, "text_len": 100},
        ])
        tool = BrowserTool(page)
        obs = await tool.click("#btn")
        assert obs.success is True
        assert obs.page_changed is False

    @pytest.mark.asyncio
    async def test_click_url_change_still_detected(self):
        """URL 变化时 page_changed=True（即使 DOM 指纹相同）"""
        page, locator = make_page_mock()
        locator.click = AsyncMock(
            side_effect=lambda **kw: setattr(page, "url", "https://example.com/page2")
        )
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},
            {"elements": 10, "text_len": 100},
        ])
        tool = BrowserTool(page)
        obs = await tool.click("#btn")
        assert obs.success is True
        assert obs.page_changed is True
        assert obs.url == "https://example.com/page2"

    @pytest.mark.asyncio
    async def test_fingerprint_failure_does_not_crash(self):
        """evaluate 失败时该帧指纹为 0，不影响 click 结果（#5 单帧失败不中断）"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock(side_effect=Exception("page closed"))
        tool = BrowserTool(page)
        fp = await tool._page_fingerprint()
        assert fp == {"elements": 0, "text_len": 0}, fp


class TestClickFollowNewTab:
    """点击 target=_blank 链接后自动跟随新标签页（新能力）"""

    @pytest.mark.asyncio
    async def test_click_follows_new_tab_and_notifies(self):
        """打开新标签页 → 自动切换 page、通知订阅者、page_changed=True"""
        page, new_page, _ = make_new_tab_page_mock()
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},
            {"elements": 10, "text_len": 100},
        ])
        switched = []
        tool = BrowserTool(page, on_page_changed=lambda p: switched.append(p))
        obs = await tool.click("#baike-link")
        assert obs.success is True
        assert obs.page_changed is True
        assert obs.url == new_page.url
        assert tool.page is new_page
        assert switched == [new_page]

    @pytest.mark.asyncio
    async def test_click_without_new_tab_keeps_page(self):
        """未打开新标签页 → 页面不切换，走原有 page_changed 判定"""
        page, locator = make_page_mock()
        page.context = MagicMock(pages=[page])  # 只有当前页
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},
            {"elements": 10, "text_len": 100},
        ])
        switched = []
        tool = BrowserTool(page, on_page_changed=lambda p: switched.append(p))
        obs = await tool.click("#btn")
        assert obs.success is True
        assert obs.page_changed is False
        assert tool.page is page
        assert switched == []

    @pytest.mark.asyncio
    async def test_click_when_context_unavailable_still_works(self):
        """context 不可访问（如 Mock 未配置）时不影响原有逻辑"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock(side_effect=[
            {"elements": 10, "text_len": 100},
            {"elements": 15, "text_len": 200},
        ])
        tool = BrowserTool(page)
        obs = await tool.click("#btn")
        assert obs.success is True
        assert obs.page_changed is True


class TestPageFingerprint:

    @pytest.mark.asyncio
    async def test_fingerprint_returns_dict(self):
        page = AsyncMock()
        page.frames = [page]
        page.on = MagicMock()  # BrowserTool 构造注册 dialog 回调，同步 on 避免未 await 警告
        page.evaluate = AsyncMock(
            return_value={"elements": 5, "text_len": 10}
        )
        tool = BrowserTool(page)
        fp = await tool._page_fingerprint()
        assert fp == {"elements": 5, "text_len": 10}


@pytest.mark.asyncio
async def test_fingerprint_accumulates_across_frames():
    """跨 frame 累加指纹（#5）：iframe 内容变化也应计入 elements/text_len"""
    main = AsyncMock()
    sub = AsyncMock()
    main.frames = [main, sub]
    main.on = MagicMock()  # BrowserTool 构造注册 dialog 回调，同步 on 避免未 await 警告
    main.evaluate = AsyncMock(
        return_value={"elements": 5, "text_len": 10}
    )
    sub.evaluate = AsyncMock(
        return_value={"elements": 3, "text_len": 40}
    )
    tool = BrowserTool(main)
    fp = await tool._page_fingerprint()
    assert fp == {"elements": 8, "text_len": 50}


class TestWaitAndScrollDefensive:
    """V0.2 A2: 非法参数转换为 Observation.fail，杜绝 JS 注入"""

    @pytest.mark.asyncio
    async def test_wait_valid_ms(self):
        page, _ = make_page_mock()
        tool = BrowserTool(page)
        obs = await tool.wait(0)
        assert obs.success is True

    @pytest.mark.asyncio
    async def test_wait_negative_ms_returns_fail(self):
        page, _ = make_page_mock()
        tool = BrowserTool(page)
        obs = await tool.wait(-100)
        assert obs.is_error is True
        assert "ms" in obs.error

    @pytest.mark.asyncio
    async def test_wait_string_ms_returns_fail(self):
        page, _ = make_page_mock()
        tool = BrowserTool(page)
        obs = await tool.wait("fast")
        assert obs.is_error is True

    @pytest.mark.asyncio
    async def test_wait_page_exception_returns_fail(self):
        """page 异常（如 title 失败）不向上泄漏"""
        page, _ = make_page_mock()
        page.title = AsyncMock(side_effect=Exception("page closed"))
        tool = BrowserTool(page)
        obs = await tool.wait(10)
        assert obs.is_error is True
        assert "等待失败" in obs.error

    @pytest.mark.asyncio
    async def test_scroll_valid_amount_parameterized(self):
        """amount 通过 evaluate 参数传递，而非字符串拼接（防 JS 注入）"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.scroll("down", 300)
        assert obs.success is True
        page.evaluate.assert_awaited_once()
        args, _ = page.evaluate.call_args
        assert isinstance(args[0], str)
        assert args[1] == 300

    @pytest.mark.asyncio
    async def test_scroll_up_uses_negative_amount(self):
        page, _ = make_page_mock()
        page.evaluate = AsyncMock()
        tool = BrowserTool(page)
        await tool.scroll("up", 100)
        args, _ = page.evaluate.call_args
        assert args[1] == -100

    @pytest.mark.asyncio
    async def test_scroll_invalid_amount_returns_fail(self):
        """'300px' 等非法 amount 返回失败，且不执行 evaluate"""
        page, _ = make_page_mock()
        page.evaluate = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.scroll("down", "300px")
        assert obs.is_error is True
        page.evaluate.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_scroll_invalid_direction_returns_fail(self):
        page, _ = make_page_mock()
        page.evaluate = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.scroll("left", 300)
        assert obs.is_error is True
        assert "direction" in obs.error or "方向" in obs.error

    @pytest.mark.asyncio
    async def test_select_calls_smart_wait(self):
        """select() 后调用 _smart_wait，保持与 click() 一致（Issue 19）"""
        page, locator = make_page_mock()
        locator.select_option = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.select("#city", "北京")
        assert obs.success is True
        page.wait_for_load_state.assert_awaited()


class TestBrowserManagerLaunch:
    """BrowserManager.start() 的 launch 参数透传（待解决问题 #4）"""

    @pytest.mark.asyncio
    async def test_unknown_launch_kwargs_passthrough(self, monkeypatch):
        """未接管的自定义 launch 参数应原样透传，不再静默丢弃"""
        from agent.browser import playwright as pw_mod
        from agent.browser.playwright import BrowserManager

        captured = {}
        fake_browser = MagicMock()
        fake_context = MagicMock()
        fake_context.new_page = AsyncMock(return_value=MagicMock())
        fake_browser.new_context = AsyncMock(return_value=fake_context)

        async def fake_launch(**kw):
            captured.update(kw)
            return fake_browser

        fake_pw = MagicMock()
        fake_pw.chromium.launch = fake_launch

        self._patch_async_playwright(monkeypatch, pw_mod, fake_pw)

        mgr = BrowserManager(
            headless=True,
            user_data_dir="C:/tmp/profile",
            devtools=True,
            download_behaviour={"behavior": "allow"},
        )
        await mgr.start()

        assert captured["headless"] is True
        assert captured["user_data_dir"] == "C:/tmp/profile"
        assert captured["devtools"] is True
        assert captured["download_behaviour"] == {"behavior": "allow"}
        # 框架管理的键不接受用户参数覆盖
        assert "args" in captured

    @staticmethod
    def _patch_async_playwright(monkeypatch, mod, fake_pw):
        async def _start():
            return fake_pw

        fake_launcher = MagicMock()
        fake_launcher.start = _start
        monkeypatch.setattr(mod, "async_playwright", lambda: fake_launcher)


# ── C4: 补 6 个未测试方法（goto/download/upload/back/refresh/screenshot）──────

def make_download_page_mock():
    """构造带 expect_download 的 Page Mock（模拟下载）"""
    page, locator = make_page_mock()
    download = MagicMock()
    download.suggested_filename = "report.csv"
    download.save_as = AsyncMock()

    class _FakeDownloadContext:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        @property
        def value(self):
            # 与 Playwright API 对齐：download_info.value 是 coroutine 属性
            async def _resolve():
                return download

            return _resolve()

    page.expect_download = MagicMock(return_value=_FakeDownloadContext())
    return page, locator, download


class TestGoto:
    """goto() 导航"""

    @pytest.mark.asyncio
    async def test_goto_success(self):
        page, _ = make_page_mock()
        page.goto = AsyncMock()
        page.title = AsyncMock(return_value="示例页")
        tool = BrowserTool(page)
        obs = await tool.goto("https://example.com")
        assert obs.success is True
        assert obs.page_changed is True
        assert obs.url == "https://example.com"
        page.goto.assert_awaited_once_with(
            "https://example.com", timeout=30000, wait_until="load"
        )

    @pytest.mark.asyncio
    async def test_goto_failure_returns_fail(self):
        page, _ = make_page_mock()
        page.goto = AsyncMock(side_effect=Exception("net::ERR_NAME_NOT_RESOLVED"))
        tool = BrowserTool(page)
        obs = await tool.goto("https://bad.example")
        assert obs.is_error is True
        assert "导航失败" in obs.error


class TestDownload:
    """download() 下载文件"""

    @pytest.mark.asyncio
    async def test_download_success_with_save_path(self):
        page, locator, download = make_download_page_mock()
        tool = BrowserTool(page)
        obs = await tool.download("#dl-btn", save_path="out/report.csv")
        assert obs.success is True
        assert obs.data["download_path"] == "out/report.csv"
        download.save_as.assert_awaited_once_with("out/report.csv")
        locator.click.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_download_default_save_path(self):
        """未指定 save_path → 保存到当前目录 + suggested_filename"""
        page, _, download = make_download_page_mock()
        download.suggested_filename = "auto.csv"
        tool = BrowserTool(page)
        obs = await tool.download("#dl-btn")
        assert obs.success is True
        assert obs.data["download_path"].endswith("auto.csv")

    @pytest.mark.asyncio
    async def test_download_with_download_dir_appends_suggested_filename(self):
        """#3：download_dir 为目录语义，保存路径 = 目录 / suggested_filename（不丢失文件名）"""
        page, _, download = make_download_page_mock()
        download.suggested_filename = "report.csv"
        tool = BrowserTool(page)
        obs = await tool.download("#dl-btn", download_dir="C:/downloads")
        assert obs.success is True
        # 归一化反斜杠后在跨平台断言拼接结果
        called = str(download.save_as.await_args.args[0]).replace("\\", "/")
        assert called == "C:/downloads/report.csv"

    @pytest.mark.asyncio
    async def test_download_failure_returns_fail(self):
        page, _, _ = make_download_page_mock()
        page.expect_download = MagicMock(side_effect=Exception("download timed out"))
        tool = BrowserTool(page)
        obs = await tool.download("#dl-btn")
        assert obs.is_error is True
        assert "下载失败" in obs.error


class TestUpload:
    """upload() 上传文件"""

    @pytest.mark.asyncio
    async def test_upload_success(self):
        page, locator = make_page_mock()
        locator.set_input_files = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.upload("#file", "C:/tmp/a.txt")
        assert obs.success is True
        locator.wait_for.assert_awaited()
        locator.set_input_files.assert_awaited_once_with("C:/tmp/a.txt")

    @pytest.mark.asyncio
    async def test_upload_failure_returns_fail(self):
        page, locator = make_page_mock()
        locator.set_input_files = AsyncMock(side_effect=Exception("no such file"))
        tool = BrowserTool(page)
        obs = await tool.upload("#file", "C:/tmp/none.txt")
        assert obs.is_error is True
        assert "上传失败" in obs.error


class TestBackAndRefresh:
    """back() 后退 / refresh() 刷新"""

    @pytest.mark.asyncio
    async def test_back_success(self):
        page, _ = make_page_mock()
        page.go_back = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.back()
        assert obs.success is True
        assert obs.page_changed is True
        page.go_back.assert_awaited_once_with(wait_until="load")

    @pytest.mark.asyncio
    async def test_back_failure_returns_fail(self):
        page, _ = make_page_mock()
        page.go_back = AsyncMock(side_effect=Exception("no history"))
        tool = BrowserTool(page)
        obs = await tool.back()
        assert obs.is_error is True
        assert "后退失败" in obs.error

    @pytest.mark.asyncio
    async def test_refresh_success(self):
        page, _ = make_page_mock()
        page.reload = AsyncMock()
        tool = BrowserTool(page)
        obs = await tool.refresh()
        assert obs.success is True
        assert obs.page_changed is True
        page.reload.assert_awaited_once_with(wait_until="load")

    @pytest.mark.asyncio
    async def test_refresh_failure_returns_fail(self):
        page, _ = make_page_mock()
        page.reload = AsyncMock(side_effect=Exception("reload failed"))
        tool = BrowserTool(page)
        obs = await tool.refresh()
        assert obs.is_error is True
        assert "刷新失败" in obs.error


class TestScreenshot:
    """screenshot() 截图"""

    @pytest.mark.asyncio
    async def test_screenshot_success(self):
        import base64

        page, _ = make_page_mock()
        page.screenshot = AsyncMock(return_value=b"\x89PNG-fake-bytes")
        tool = BrowserTool(page)
        obs = await tool.screenshot(full_page=False)
        assert obs.success is True
        page.screenshot.assert_awaited_once_with(full_page=False)
        assert base64.b64decode(obs.data["screenshot_base64"]) == b"\x89PNG-fake-bytes"

    @pytest.mark.asyncio
    async def test_screenshot_failure_returns_fail(self):
        page, _ = make_page_mock()
        page.screenshot = AsyncMock(side_effect=Exception("screenshot failed"))
        tool = BrowserTool(page)
        obs = await tool.screenshot()
        assert obs.is_error is True
        assert "截图失败" in obs.error


# ═══════════════════════════════════════════════════════════════
# 待解决问题 #50：JS 弹窗监听与策略
# ═══════════════════════════════════════════════════════════════

class _FakeDialog:
    """最小 dialog 桩：记录 accept/dismiss 调用。"""

    def __init__(self, type="alert", message="确认?"):
        self.type = type
        self.message = message
        self.accepted = False
        self.dismissed = False

    async def accept(self):
        self.accepted = True

    async def dismiss(self):
        self.dismissed = True


class TestDialog:
    """JS 弹窗处理策略（#50）"""

    @pytest.mark.asyncio
    async def test_auto_accept_policy_accepts_dialog(self):
        """默认 auto_accept：dialog 被 accept 且记录到 dialogs()"""
        page, _ = make_page_mock()
        tool = BrowserTool(page)
        # 取回构造时注册的回调
        handler = page.on.call_args[0][1]
        dialog = _FakeDialog(type="confirm", message="确定删除?")
        await handler(dialog)
        assert dialog.accepted is True
        assert dialog.dismissed is False
        recs = tool.dialogs()
        assert len(recs) == 1
        assert recs[0]["type"] == "confirm"
        assert recs[0]["handled"] is True
        assert recs[0]["policy"] == "auto_accept"

    @pytest.mark.asyncio
    async def test_auto_dismiss_policy_dismisses_dialog(self):
        """auto_dismiss：dialog 被 dismiss"""
        page, _ = make_page_mock()
        tool = BrowserTool(page, dialog_policy="auto_dismiss")
        handler = page.on.call_args[0][1]
        dialog = _FakeDialog(type="beforeunload", message="离开?")
        await handler(dialog)
        assert dialog.dismissed is True
        assert dialog.accepted is False

    @pytest.mark.asyncio
    async def test_dialog_hook_receives_dialog(self):
        """dialog_hook 人工接管：回调被调用并决定处理方式（#50 扩展点）"""
        page, _ = make_page_mock()
        seen = {}

        async def hook(dialog, info):
            seen["type"] = dialog.type
            await dialog.dismiss()  # 人工决定拒绝

        tool = BrowserTool(page, dialog_policy="manual", dialog_hook=hook)
        handler = page.on.call_args[0][1]
        dialog = _FakeDialog(type="confirm", message="验证码?")
        await handler(dialog)
        assert seen.get("type") == "confirm"
        assert dialog.dismissed is True
        recs = tool.dialogs()
        assert recs[0]["policy"] == "manual"


# ═══════════════════════════════════════════════════════════════
# 待解决问题 #7：页面订阅可注销
# ═══════════════════════════════════════════════════════════════

class TestSubscribeUnsubscribe:
    """subscribe_page / unsubscribe_page（#7）"""

    def test_unsubscribe_stops_callback(self):
        from agent.browser.playwright import BrowserManager

        mgr = BrowserManager()
        calls = []
        cb = lambda p: calls.append(p)
        mgr.subscribe_page(cb)
        p1 = MagicMock()
        p2 = MagicMock()
        mgr.switch_page(p1)
        assert len(calls) == 1
        mgr.unsubscribe_page(cb)
        mgr.switch_page(p2)
        assert len(calls) == 1  # 注销后不再回调

    def test_unsubscribe_removes_single_callback(self):
        from agent.browser.playwright import BrowserManager

        mgr = BrowserManager()
        calls_a, calls_b = [], []
        cb_a = lambda p: calls_a.append(p)
        cb_b = lambda p: calls_b.append(p)
        mgr.subscribe_page(cb_a)
        mgr.subscribe_page(cb_b)
        mgr.unsubscribe_page(cb_a)
        mgr.switch_page(MagicMock())
        assert len(calls_a) == 0
        assert len(calls_b) == 1  # 只移除指定的那个


# ═══════════════════════════════════════════════════════════════
# 待解决问题 #63：BrowserTool dialog 监听注销与幂等去重
# ═══════════════════════════════════════════════════════════════

class TestDialogLifecycle:
    """BrowserTool.close()/dispose() 注销监听及多实例幂等（#63）"""

    @pytest.mark.asyncio
    async def test_close_removes_dialog_listener_and_stops_handling(self):
        page, _ = make_page_mock()
        tool = BrowserTool(page)
        handler = page.on.call_args[0][1]

        tool.close()
        page.remove_listener.assert_called_once_with("dialog", handler)

        # 关闭后即使回调仍被触发也应静默忽略
        dialog = _FakeDialog(type="alert", message="已关闭")
        await handler(dialog)
        assert dialog.accepted is False
        assert tool.dialogs() == []

    @pytest.mark.asyncio
    async def test_multiple_tools_on_same_page_handle_dialog_once(self):
        page, _ = make_page_mock()
        t1 = BrowserTool(page)
        t2 = BrowserTool(page)
        h1 = page.on.call_args_list[0][0][1]
        h2 = page.on.call_args_list[1][0][1]

        dialog = _FakeDialog(type="confirm", message="确认?")
        await h1(dialog)
        await h2(dialog)

        assert dialog.accepted is True
        assert len(t1.dialogs()) == 1
        assert len(t2.dialogs()) == 0  # 第二个 handler 幂等短路

    def test_browser_manager_create_tool_closes_previous_tool(self):
        from agent.browser.playwright import BrowserManager

        mgr = BrowserManager()
        page, _ = make_page_mock()
        mgr._page = page

        t1 = mgr.create_tool()
        t2 = mgr.create_tool()

        page.remove_listener.assert_called_once_with("dialog", t1._handle_dialog)
        assert t1._closed is True
        assert t2._closed is False
