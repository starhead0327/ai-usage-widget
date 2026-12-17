"""경로와 주기 설정. OS별 차이는 이 파일에만 둔다."""

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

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
        return [roaming / "npm", local / "agy" / "bin", home / ".local" / "bin"]
    # 맥 경로는 Phase 3에서 실제 기기로 검증한다.
    return [
        home / ".local" / "bin",
        home / ".npm-global" / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]
