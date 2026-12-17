"""경로와 주기 설정. OS별 차이는 이 파일에만 둔다."""

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

if IS_WINDOWS:
    import winreg

SERVICE_IDS = ("claude", "chatgpt", "antigravity")

# 30-60초 간격 조회가 차단된 사례가 있어 넉넉하게 잡는다.
COLLECT_INTERVAL_MIN = 10
# CLI 한 번의 최대 대기 시간(초)
CLI_TIMEOUT_SEC = 60
# 수집에 실패했을 때 마지막 성공값을 stale로 보여 줄 최대 시간(분)
STALE_MAX_AGE_MIN = 60


def data_dir() -> Path:
    """usage.json을 두는 폴더. 기기마다 따로 쓰도록 동기화되지 않는 위치를 쓴다."""
    override = os.environ.get("AI_USAGE_WIDGET_DATA_DIR")
    if override:
        return Path(override)
    home = Path.home()
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif IS_MACOS:
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "ai-usage-widget"


def usage_path() -> Path:
    return data_dir() / "usage.json"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def extra_bin_dirs() -> list[Path]:
    """스케줄러로 실행하면 PATH가 짧을 수 있어 CLI가 흔히 설치되는 폴더를 덧붙인다."""
    home = Path.home()
    if IS_WINDOWS:
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return [
            roaming / "npm",
            local / "agy" / "bin",
            local / "Programs" / "OpenAI" / "Codex" / "bin",
            local / "Microsoft" / "WinGet" / "Links",
            home / ".local" / "bin",
        ]
    # 맥 경로는 Phase 3에서 실제 기기로 검증한다.
    return [
        home / ".local" / "bin",
        home / ".npm-global" / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]


def current_path() -> str:
    """윈도우에 지금 등록된 PATH. 위젯이 켜진 뒤 설치한 CLI는 물려받은 PATH에 없다."""
    if not IS_WINDOWS:
        return ""
    machine = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
    values = []
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE, machine), (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(hive, key) as opened:
                values.append(os.path.expandvars(str(winreg.QueryValueEx(opened, "Path")[0])))
        except OSError:
            pass  # 사용자 PATH는 없을 수도 있다
    return os.pathsep.join(values)


def search_path() -> str:
    """CLI를 찾고 실행할 때 쓰는 PATH. 겹치는 폴더는 한 번만 넣는다."""
    known = os.pathsep.join([os.environ.get("PATH", ""), current_path()]).split(os.pathsep)
    extra = [str(path) for path in extra_bin_dirs() if path.is_dir()]
    return os.pathsep.join(dict.fromkeys(path for path in [*known, *extra] if path))
