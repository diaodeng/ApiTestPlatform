"""mitmproxy 证书补充测试：certifi 追加幂等、由进程可执行文件推导候选路径。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.mitmproxy_cert import (
    _certifi_candidates_for_executable,
    append_mitmproxy_cert_to_certifi,
    is_mitmproxy_cert_trusted_for_local_machine,
)

CERT_BODY = "-----BEGIN CERTIFICATE-----\nABC\n-----END CERTIFICATE-----"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_append_cert_to_certifi_is_idempotent(tmp_path):
    """首次追加写入，第二次点击应识别为已存在且不重复写入。"""
    cert = tmp_path / "mitmproxy-ca-cert.pem"
    _write(cert, CERT_BODY)
    target = tmp_path / "cacert.pem"
    _write(target, "# original bundle\n-----BEGIN CERTIFICATE-----\nZZZ\n-----END CERTIFICATE-----\n")

    appended, already, failed = append_mitmproxy_cert_to_certifi(cert, [target])
    assert appended == [str(target)]
    assert already == []
    assert failed == []

    content = target.read_text(encoding="utf-8")
    assert "# original bundle" in content  # 原公网 CA 保留
    assert "ABC" in content

    appended2, already2, failed2 = append_mitmproxy_cert_to_certifi(cert, [target])
    assert appended2 == []
    assert already2 == [str(target)]
    assert failed2 == []
    assert target.read_text(encoding="utf-8").count("ABC") == 1


def test_certifi_candidates_cover_standard_install(tmp_path):
    """标准安装 <prefix>/python.exe：应推导出 <prefix>/Lib/site-packages/certifi/cacert.pem。"""
    prefix = tmp_path / "Python36-32"
    exe = prefix / "python.exe"
    exe.parent.mkdir(parents=True)

    candidates = [str(p) for p in _certifi_candidates_for_executable(exe)]
    assert str(prefix / "Lib" / "site-packages" / "certifi" / "cacert.pem") in candidates


def test_certifi_candidates_cover_venv_and_base_home(tmp_path):
    """venv 的 Scripts/python.exe：应覆盖 <venv>/Lib/...，并读取 pyvenv.cfg 的 home。"""
    venv = tmp_path / "venv"
    exe = venv / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    base = tmp_path / "Python36-32"
    _write(venv / "pyvenv.cfg", f"home = {base}\n")

    candidates = [str(p) for p in _certifi_candidates_for_executable(exe)]
    assert str(venv / "Lib" / "site-packages" / "certifi" / "cacert.pem") in candidates
    assert str(base / "Lib" / "site-packages" / "certifi" / "cacert.pem") in candidates


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="仅 Windows 有机器级证书库")
def test_local_machine_trust_detection(monkeypatch):
    """机器级证书库读取结果按输出中是否含 mitmproxy 判定。"""

    class _Result:
        def __init__(self, returncode, stdout):
            self.returncode = returncode
            self.stdout = stdout

    monkeypatch.setattr(
        "utils.mitmproxy_cert._run_certutil",
        lambda args: _Result(0, "O=mitmproxy, CN=mitmproxy"),
    )
    assert is_mitmproxy_cert_trusted_for_local_machine() is True

    monkeypatch.setattr(
        "utils.mitmproxy_cert._run_certutil",
        lambda args: _Result(0, "O=Other CA, CN=Other"),
    )
    assert is_mitmproxy_cert_trusted_for_local_machine() is False

    monkeypatch.setattr(
        "utils.mitmproxy_cert._run_certutil",
        lambda args: _Result(1, ""),
    )
    assert is_mitmproxy_cert_trusted_for_local_machine() is False