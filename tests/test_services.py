"""CLI 설치·로그인 순서 테스트. 실제 설치나 로그인은 하지 않는다."""

import subprocess
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("윈도우 전용", allow_module_level=True)

from collector import cli
from collector.providers import all_providers
from display.windows import services


class Calls(list):
    pass


@pytest.fixture
def commands(tmp_path, monkeypatch):
    """실행한 명령을 모으고, 설치 명령이 지나가면 CLI가 생긴 것으로 흉내 낸다."""
    monkeypatch.setenv("AI_USAGE_WIDGET_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(services.time, "sleep", lambda seconds: None)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    calls = Calls()
    calls.installed, calls.works, calls.login_code = False, True, 0

    def find(name):
        if not calls.installed:
            raise cli.CliNotFound("없음")
        return f"C:/bin/{name}.exe"

    def run(command, **options):
        calls.append(command)
        is_install = command[0] == "powershell.exe"
        calls.installed = calls.installed or (is_install and calls.works)
        return subprocess.CompletedProcess(command, 0 if is_install else calls.login_code)

    monkeypatch.setattr(cli, "find", find)
    monkeypatch.setattr(services.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("service_id", services.SERVICES)
def test_installs_then_logs_in(commands, service_id):
    service = services.SERVICES[service_id]
    assert services.main([service_id]) == 0
    assert service.installer in commands[0][-1]
    assert commands[1] == [f"C:/bin/{service.command}.exe", *service.login]


def test_only_logs_in_when_already_installed(commands):
    commands.installed = True
    assert services.main(["chatgpt"]) == 0
    assert commands == [["C:/bin/codex.exe", "login"]]


def test_stops_when_install_fails(commands, capsys):
    commands.works = False
    assert services.main(["claude"]) == 1
    assert len(commands) == 1 and services.SERVICES["claude"].guide in capsys.readouterr().out


def test_reports_failed_login(commands, capsys):
    commands.installed, commands.login_code = True, 1
    assert services.main(["claude"]) == 1
    assert "로그인을 마치지 못했습니다" in capsys.readouterr().out


def test_every_provider_has_service_info():
    assert {p.id: p.name for p in all_providers()} == {
        service_id: service.name for service_id, service in services.SERVICES.items()
    }
