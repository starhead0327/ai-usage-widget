# AI 사용량 위젯

Claude, ChatGPT, Antigravity의 사용량 한도를 모아 `usage.json` 하나로 저장한다.
현재 수집기(Phase 1)까지 구현했다. 윈도우 트레이와 맥 메뉴바 표시는 아직 없다.

## 준비

- Python 3.11 이상
- 아래 공식 CLI 설치와 로그인

| 서비스 | CLI | 로그인 |
|---|---|---|
| Claude | Claude Code (`claude`) | Claude 구독 계정 |
| ChatGPT | Codex CLI (`codex`) | ChatGPT 계정 |
| Antigravity | Antigravity CLI (`agy`) 1.5.22 이상 | Google 계정 |

```
python -m pip install -r requirements.txt
```

## 실행

프로젝트 폴더에서 실행한다.

```
python -m collector.main --once      # 실제 계정으로 한 번 수집해 저장
python -m collector.main --dry-run   # 인증 없이 가짜 데이터를 화면에만 출력
```

저장 위치:

- 윈도우: `%LOCALAPPDATA%\ai-usage-widget\usage.json`
- 맥: `~/Library/Application Support/ai-usage-widget/usage.json` (실제 기기 검증 전)

하나라도 새 값을 가져오면 종료 코드 0, 모두 실패하면 1이다.

## 상태

| 상태 | 뜻 |
|---|---|
| `ok` | 방금 가져온 값 |
| `stale` | 이번에는 실패해 60분 이내의 마지막 성공값을 표시. 이미 리셋된 한도는 제외 |
| `error` | 실패했고 다시 쓸 값도 없음 |
| `unsupported` | CLI를 찾을 수 없음 |

`error`에는 실패 이유가, `fetched_at`에는 마지막으로 성공한 시각이 들어간다.
`used_pct`가 `null`이면 사용률을 알 수 없다는 뜻이고, `resets_at`이 `null`이면 리셋 시각이 없거나 알 수 없다는 뜻이다.

## 스펙과 달라진 점 (Phase 0 결정)

- **Gemini 앱 제외:** 사용량을 읽는 공식 경로를 찾지 못했다. Antigravity 안의 Gemini 모델 한도는 별개라서 표시한다.
- **`secrets.py`와 `keyring` 제외:** 로그인은 각 CLI가 관리하고, 수집기는 토큰을 읽거나 저장하지 않는다.

## 알아둘 점

- Claude는 사람이 읽는 문장을 파싱하므로 CLI 문구가 바뀌면 `error`가 될 수 있다.
- ChatGPT 값은 유료 플랜의 공유 사용량이다. Instant 텍스트 답변은 포함되지 않는다.
- 수집 주기는 10분을 권장한다. 너무 자주 조회하면 차단될 수 있다.

## 환경 변수 (선택)

| 이름 | 용도 |
|---|---|
| `AI_USAGE_WIDGET_DATA_DIR` | `usage.json` 저장 폴더 변경 |
| `AI_USAGE_WIDGET_CLAUDE_BIN`, `_CODEX_BIN`, `_AGY_BIN` | CLI 실행 파일 경로 직접 지정 |

## 테스트

실제 계정을 쓰지 않는다.

```
python -m pip install -r requirements-dev.txt
python -m pytest
```
