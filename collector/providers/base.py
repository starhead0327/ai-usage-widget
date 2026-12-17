"""Provider 인터페이스와 결과 형식."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from ..cli import CliError, CliNotFound


class ProviderError(Exception):
    """화면과 usage.json에 그대로 보여도 안전한 메시지만 담는다."""


@dataclass
class Metric:
    label: str
    used_pct: float | None
    resets_at: str | None = None
    group: str | None = None  # 한 서비스 안에서 한도가 나뉘는 모델군


@dataclass
class ProviderResult:
    id: str
    name: str
    status: str  # ok | stale | error | unsupported
    source: str
    metrics: list[Metric] = field(default_factory=list)
    error: str | None = None
    fetched_at: str | None = None  # 마지막으로 성공한 시각
    plan: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class Provider:
    id: str
    name: str
    source: str
    plan: str | None = None  # 요금제를 알 수 있으면 collect에서 채운다

    def collect(self) -> list[Metric]:
        """서비스별 수집. 실패하면 예외를 던진다."""
        raise NotImplementedError

    def fetch(self) -> ProviderResult:
        """예외를 밖으로 내보내지 않아 다른 서비스에 영향을 주지 않는다."""
        try:
            metrics = self.collect()
            if not metrics:
                raise ProviderError("응답에 사용량 한도가 없음")
        except CliNotFound as exc:
            return self._failed("unsupported", str(exc))
        except (ProviderError, CliError) as exc:
            return self._failed("error", str(exc))
        except Exception as exc:
            # 원문에 계정 정보가 섞일 수 있어 예외 종류만 남긴다.
            return self._failed("error", f"응답 처리 실패({type(exc).__name__})")
        return ProviderResult(
            self.id, self.name, "ok", self.source, metrics, fetched_at=now_iso(), plan=self.plan
        )

    def _failed(self, status: str, message: str) -> ProviderResult:
        return ProviderResult(self.id, self.name, status, self.source, error=message)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def local_iso(value: datetime) -> str:
    return value.astimezone().isoformat(timespec="seconds")


def epoch_to_iso(seconds: int | float | None) -> str | None:
    if not seconds:
        return None
    return local_iso(datetime.fromtimestamp(seconds, timezone.utc))
