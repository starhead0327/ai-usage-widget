"""서비스별 요금제와 공식 CLI 정보, 그리고 CLI를 설치하고 로그인하는 콘솔 창.

python -m display.windows.services claude   설정 창의 버튼이 새 콘솔 창에서 실행한다
"""

import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from collector import cli, config

ROOT = Path(__file__).resolve().parents[2]
AUTO = ""  # 요금제를 CLI가 알려 주는 값 그대로 쓴다


@dataclass(frozen=True)
class Service:
    name: str
    plans: tuple[str, ...]
    command: str
    login: tuple[str, ...]
    installer: str  # 서비스 회사가 배포하는 PowerShell 설치 스크립트
    guide: str
    note: str = ""


# 요금제, 설치 주소, 로그인 명령은 2026-12-17에 공식 안내와 CLI 도움말에서 확인했다.
SERVICES = {
    "claude": Service(
        "Claude",
        ("Pro", "Max 5x", "Ultra", "Team", "Enterprise"),
        "claude",
        ("auth", "login", "--claudeai"),
        "https://claude.ai/install.ps1",
        "https://code.claude.com/docs/en/setup",
        "유료 요금제에서만 쓸 수 있습니다. ",
    ),
    "chatgpt": Service(
        "ChatGPT",
        (AUTO, "Free", "Go", "Plus", "Pro 100", "Pro 200", "Pro 500", "Business", "Enterprise"),
        "codex",
        ("login",),
        "https://chatgpt.com/codex/install.ps1",
        "https://learn.chatgpt.com/docs/codex/cli",
    ),
    "antigravity": Service(
        "Antigravity",
        ("Free", "Google AI Plus", "Google AI Pro", "Google AI Ultra"),
        "agy",
        ("login",),
        "https://antigravity.google/cli/install.ps1",
        "https://antigravity.google/docs/getting-started?tab=cli",
    ),
}


def connect_in_console(service_id: str) -> None:
    """새 콘솔 창에서 설치와 로그인을 진행하고, 그 창이 닫힐 때까지 기다린다."""
    python = Path(sys.executable).with_name("python.exe")  # pythonw는 콘솔에 쓰지 못한다
    subprocess.run(
        [str(python), "-m", "display.windows.services", service_id],
        cwd=ROOT,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        check=False,
    )


def installed(service: Service) -> bool:
    try:
        cli.find(service.command)
    except cli.CliNotFound:
        return False
    return True


def install(service: Service) -> None:
    # 설치 스크립트가 exit로 끝나도 로그인까지 이어지도록 별도 프로세스에서 실행한다.
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f"irm {service.installer} | iex",
        ],
        env={**cli.child_env(), "CODEX_NON_INTERACTIVE": "1"},  # 설치 중의 선택 질문을 건너뛴다
        cwd=config.data_dir(),  # 설치 중에 위젯을 제거해도 app 폴더가 잠기지 않게
        check=False,
    )


def connect(service: Service) -> bool:
    print(f"=== {service.name} 연결 ===\n")
    config.data_dir().mkdir(parents=True, exist_ok=True)
    if not installed(service):
        print("[1/2] 공식 설치 프로그램을 내려받아 설치합니다. 몇 분 걸릴 수 있습니다.")
        print(f"      {service.installer}\n", flush=True)
        install(service)
        if not installed(service):
            print("\n설치하지 못했습니다. 인터넷 연결을 확인하고 다시 시도하세요.")
            print(f"직접 설치하는 방법: {service.guide}")
            return False
    print("\n[2/2] 브라우저가 열리면 로그인하세요.")
    print("      로그인이 끝날 때까지 이 창을 닫지 마세요.")
    print("      브라우저를 닫아 버렸다면 이 창을 닫고 설정 창의 버튼을 다시 누르세요.\n", flush=True)
    result = subprocess.run(
        [cli.find(service.command), *service.login],
        env=cli.child_env(),
        cwd=config.data_dir(),
        check=False,
    )
    if result.returncode != 0:
        print("\n로그인을 마치지 못했습니다. 설정 창에서 다시 시도하세요.")
    return result.returncode == 0


def main(argv: list[str]) -> int:
    try:
        if connect(SERVICES[argv[0]]):
            print("\n끝났습니다. 이 창은 곧 닫힙니다.", flush=True)
            time.sleep(3)
            return 0
    except (cli.CliError, OSError) as exc:
        print(f"\n실행하지 못했습니다: {exc}")
    except KeyboardInterrupt:
        return 1
    try:
        input("\nEnter를 누르면 창이 닫힙니다.")
    except (EOFError, KeyboardInterrupt):
        pass
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
