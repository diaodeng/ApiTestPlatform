"""Jenkins 构建参数选项解析（表单 HTML 兜底）单元测试。

覆盖场景：
- 新版 Jenkins（实测 2.555.2）表单结构：参数名在隐藏 input 中，选项服务端渲染进 select；
- 老版 Jenkins 表单结构：select 直接带 name="value.{参数名}" 后缀；
- 同页多参数共享 name="value" 时不得误吞其他参数的选项；
- 结构异常（select 无收口标记）时的窗口截断降级；
- request_text 对表单页 405 响应体的放行逻辑。
"""
from unittest.mock import patch

import pytest

from modules.jenkins.service.jenkins_client_service import JenkinsClientError
from modules.jenkins.service.jenkins_job_service import JenkinsJobService

# 新版表单片段（按 dev 实例 2.555.2 真实结构缩样）：BRANCH 动态参数 + BUILD_TARGET 静态参数
NEW_FORM_HTML = (
    '<div class="jenkins-form-item">'
    '<input name="name" type="hidden" value="BRANCH">'
    '<select name="value" class="jenkins-select__input">'
    '<option value="dev">dev</option><option value="master">master</option>'
    '</select>'
    '</div>'
    '<div class="jenkins-form-item">'
    '<input name="name" type="hidden" value="BUILD_TARGET">'
    '<select name="value" class="jenkins-select__input">'
    '<option value="all">all</option><option value="frontend">frontend</option>'
    '</select>'
    '</div>'
)

# 老版表单片段：select 的 name 带参数名后缀
OLD_FORM_HTML = (
    '<select name="value.BRANCH">'
    '<option>release/1.0</option><option>master</option>'
    '</select>'
)


def _extract_options(html: str, param_name: str) -> list[str]:
    """走真实解析路径：先定位窗口再抓 option（与 _fetch_choices_from_form 后半段一致）。"""
    window = JenkinsJobService._extract_select_window_by_hidden_input(html, param_name)
    if window is None:
        idx = html.find(f'name="value.{param_name}"')
        if idx < 0:
            return []
        window = html[idx:]
    import re

    return [m.group(1).strip() for m in re.finditer(r"<option[^>]*>([^<]*)</option>", window)]


class TestNewFormStructure:
    """新版表单结构（隐藏 input 定位 + </select> 收口）。"""

    def test_branch_options_extracted(self):
        assert _extract_options(NEW_FORM_HTML, "BRANCH") == ["dev", "master"]

    def test_no_cross_param_pollution(self):
        """BRANCH 与 BUILD_TARGET 共用 name="value"，各自窗口不得吞到对方选项。"""
        assert "all" not in _extract_options(NEW_FORM_HTML, "BRANCH")
        assert "dev" not in _extract_options(NEW_FORM_HTML, "BUILD_TARGET")

    def test_missing_param_returns_none(self):
        assert JenkinsJobService._extract_select_window_by_hidden_input(NEW_FORM_HTML, "NOPE") is None

    def test_select_without_close_degrades_to_window(self):
        """select 缺 </select> 收口（结构异常）：退化为固定窗口截断，仍能取到选项。"""
        broken = (
            '<input name="name" type="hidden" value="BRANCH">'
            '<select name="value"><option>a</option>'
            '<p>后续无收口标记的内容'
        )
        assert _extract_options(broken, "BRANCH") == ["a"]


class TestOldFormStructure:
    """老版表单结构回退（name="value.{参数名}" 直达定位）。"""

    def test_old_marker_still_supported(self):
        assert _extract_options(OLD_FORM_HTML, "BRANCH") == ["release/1.0", "master"]


class TestFormFetchWith405:
    """request_text 放行 405 后，_fetch_choices_from_form 能从 405 响应体解析选项。"""

    @pytest.mark.asyncio
    async def test_405_body_still_parsed(self):
        async def fake_request_text(db, base_url, binding_id, path, params=None, allow_status=None):
            # 校验调用方确实传了 405 放行
            assert allow_status is not None and 405 in allow_status
            return NEW_FORM_HTML, {}

        with patch(
            "modules.jenkins.service.jenkins_job_service.JenkinsClientService.request_text",
            side_effect=fake_request_text,
        ):
            choices = await JenkinsJobService._fetch_choices_from_form(
                None, "http://fake", 3, "QTR", "BRANCH"
            )
        assert choices == ["dev", "master"]

    @pytest.mark.asyncio
    async def test_client_error_returns_empty(self):
        async def fake_request_text(db, base_url, binding_id, path, params=None, allow_status=None):
            raise JenkinsClientError("连接失败")

        with patch(
            "modules.jenkins.service.jenkins_job_service.JenkinsClientService.request_text",
            side_effect=fake_request_text,
        ):
            choices = await JenkinsJobService._fetch_choices_from_form(
                None, "http://fake", 3, "QTR", "BRANCH"
            )
        assert choices == []
