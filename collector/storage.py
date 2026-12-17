"""JSON 파일 저장과 사용자 설정(settings.json)."""

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config


@dataclass
class Settings:
    services: list[str] | None = None  # 사용할 서비스 id. 아직 고르지 않았으면 None
    plans: dict[str, str] = field(default_factory=dict)  # 서비스 id별 요금제 이름

    def uses(self, service_id: str) -> bool:
        return self.services is None or service_id in self.services


def load_settings(path: Path) -> Settings:
    """파일이 없거나 일부가 깨졌으면 그 부분만 기본값을 쓴다."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # 메모장은 BOM을 붙일 수 있다
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    services, plans = data.get("services"), data.get("plans")
    known = [s for s in config.SERVICE_IDS if isinstance(services, list) and s in services]
    return Settings(
        services=known or None,
        plans={str(k): str(v) for k, v in plans.items() if v} if isinstance(plans, dict) else {},
    )


def save_settings(settings: Settings, path: Path) -> None:
    write_json({"services": settings.services, "plans": settings.plans}, path)


def write_json(data: dict, path: Path) -> None:
    """다른 프로그램이 쓰다 만 파일을 읽지 않도록 임시 파일에 쓴 뒤 교체한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # 윈도우에서는 다른 프로그램이 파일을 읽는 순간 교체가 막힐 수 있다.
                if attempt == 4:
                    raise
                time.sleep(0.2)
    finally:
        Path(tmp).unlink(missing_ok=True)
