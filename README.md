# AI 사용량 위젯

Claude, ChatGPT, Antigravity의 사용량 한도를 윈도우 트레이에서 한눈에 보여 준다.
맥 메뉴바 표시(Phase 3)는 아직 없다.

## 준비

- Python 3.11 이상
- 아래 공식 CLI 설치와 로그인

| 서비스 | CLI | 로그인 |
|---|---|---|
| Claude | Claude Code (`claude`) | Claude 구독 계정 |
| ChatGPT | Codex CLI (`codex`) | ChatGPT 계정 |
| Antigravity | Antigravity CLI (`agy`) 1.5.22 이상 | Google 계정 |

## 윈도우 설치

프로젝트 폴더에서 실행한다. 관리자 권한은 필요 없다.

```
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

- 전용 가상환경을 `%LOCALAPPDATA%\ai-usage-widget\venv`에 만든다.
- 작업 스케줄러에 10분 주기 수집(`AI Usage Widget - Collect`)을 등록한다.
- 시작프로그램에 트레이 앱을 등록하고 바로 실행한다.

프로젝트 폴더를 옮기거나 코드를 고쳤으면 다시 실행한다. 제거하려면 끝에 `-Uninstall`을 붙인다.

## 트레이 사용법

- 아이콘의 막대는 위에서부터 Claude 5시간 한도, ChatGPT 주간 한도, Antigravity의 Gemini 한도다. Gemini는 5시간과 주간 중 더 많이 쓴 쪽을 보여 준다.
- 막대 색은 Claude 주황, ChatGPT 흰색, Antigravity 파랑이고, 90% 이상이면 빨강으로 바뀐다. 테두리만 있는 막대는 값을 모른다는 뜻이다.
- 막대가 회색이고 주황 점이 있으면 15분 넘게 갱신되지 않은 것이다.
- 마우스를 올리면 세 한도의 숫자가 나온다.
- 왼쪽 클릭하면 전체 한도와 리셋까지 남은 시간을 보여 주는 패널이 열린다. 바깥을 누르거나 Esc를 누르면 닫힌다.
- 패널의 막대는 사용률 70% 미만이면 초록, 70% 이상이면 노랑, 90% 이상이면 빨강이다.
- 패널 오른쪽 위 버튼을 누르면 바로 다시 수집한다.
- 오른쪽 클릭하면 "지금 새로고침"과 "종료" 메뉴가 나온다.
- 모델별 추가 한도(예: Claude의 Fable)는 사용률이 0%이면 숨긴다.
- 아이콘이 `^` 안에 숨겨져 있으면 설정 > 개인 설정 > 작업 표시줄 > 기타 시스템 트레이 아이콘에서 켠다(이름이 Python으로 보일 수 있다). 끌어서 옮길 때는 앱 아이콘 쪽이 아니라 시계 옆 `^` 근처에 놓는다.

오류는 `%LOCALAPPDATA%\ai-usage-widget\tray.log`에 남는다.

### 요금제 이름

ChatGPT 요금제는 자동으로 표시된다. Claude와 Antigravity는 CLI가 정확한 요금제를 알려 주지 않으므로 `%LOCALAPPDATA%\ai-usage-widget\settings.json`에 직접 적는다. 요금제를 바꾸면 이 파일도 고친다.

```json
{"plans": {"claude": "Max 5x", "antigravity": "Google AI Pro"}}
```

## 수집기만 실행

```
python -m pip install -r requirements.txt
```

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
- Claude의 `/usage`가 모델 호출로 처리되면 한도를 계속 쓰지 않도록 수집을 멈춘다. CLI를 점검한 뒤 저장 폴더의 `claude-blocked` 파일을 지우면 재개한다.
- `display/assets`의 Claude와 ChatGPT 로고는 설치된 앱에서 가져온 각 회사의 상표다. 저장소를 공개하려면 먼저 사용 조건을 확인한다. Antigravity 로고는 비슷하게 직접 그린 것이다.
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
