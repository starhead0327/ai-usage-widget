# AI 사용량 위젯

Claude, ChatGPT(Codex), Antigravity의 사용량 한도를 윈도우 작업 표시줄에서 한눈에 보여 준다.

- 아이콘의 막대로 서비스별 사용률을 바로 확인한다.
- 클릭하면 전체 한도와 리셋까지 남은 시간이 나온다.
- 쓰는 서비스만 골라서 표시한다.

개인이 만든 비공식 도구이며 Anthropic, OpenAI, Google과 관련이 없다.

## 준비

윈도우 11에서 만들고 시험했다. 맥은 아직 지원하지 않는다.

1. [Python](https://www.python.org/downloads/) 3.11 이상을 설치한다. 설치 화면에서 "Add python.exe to PATH"를 켠다. Microsoft Store판은 쓸 수 없다.
2. 쓰는 서비스의 공식 CLI를 설치하고 로그인한다. 쓰지 않는 서비스는 건너뛴다.

| 서비스 | 설치 안내 | 로그인 명령 |
|---|---|---|
| Claude (유료 요금제) | [Claude Code](https://code.claude.com/docs/en/setup) | `claude` |
| ChatGPT | [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) | `codex login` |
| Antigravity | [Antigravity CLI](https://antigravity.google/docs/getting-started?tab=cli) 1.5.22 이상 | `agy login` |

웹이나 앱에서만 쓰더라도 사용량을 읽으려면 CLI가 필요하다.

## 설치

1. 이 저장소를 내려받아 계속 둘 폴더에 압축을 푼다. 나중에 폴더를 옮기면 다시 설치해야 한다.
2. 그 폴더에서 PowerShell을 열고 실행한다. 관리자 권한은 필요 없다.

```
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

3. 설정 창이 열리면 쓰는 서비스와 요금제를 체크하고 저장한다.

아이콘이 안 보이면 작업 표시줄의 `^` 안에 있다. 항상 보이게 하려면 설정 > 개인 설정 > 작업 표시줄 > 기타 시스템 트레이 아이콘에서 켠다(이름이 Python으로 보일 수 있다).

## 사용법

아이콘의 막대는 위에서부터 다음 한도를 나타낸다. 선택하지 않은 서비스는 빠진다.

| 막대 | 한도 |
|---|---|
| 주황 | Claude 5시간 한도 |
| 흰색 | ChatGPT 주간 한도 |
| 파랑 | Antigravity의 Gemini 한도(5시간과 주간 중 더 많이 쓴 쪽) |

- 요금제에 해당 한도가 없으면 가장 많이 쓴 다른 한도를 보여 준다.
- 90% 이상이면 막대가 빨강으로 바뀐다. 테두리만 있으면 값을 모른다는 뜻이다.
- 막대가 회색이고 주황 점이 있으면 15분 넘게 갱신되지 않은 것이다.
- 마우스를 올리면 숫자가 나온다.
- **왼쪽 클릭:** 전체 한도 패널. 오른쪽 위 버튼을 누르면 바로 다시 수집한다.
- **오른쪽 클릭:** 지금 새로고침, 서비스·요금제 설정, 종료.

10분마다 자동으로 수집하고, 로그인하면 자동으로 실행된다.

## 문제 해결

| 증상 | 해결 |
|---|---|
| "CLI 설치 필요" | 설치 안내를 따라 CLI를 설치한 뒤 "다시 확인"을 누른다. |
| "확인 필요"나 로그인 오류 | 위 표의 로그인 명령을 터미널에서 실행한다. |
| Claude가 "수집 중단"으로 나옴 | CLI를 업데이트한 뒤 `%LOCALAPPDATA%\ai-usage-widget\claude-blocked` 파일을 지운다. |
| 아이콘이 사라짐 | 설치 명령을 다시 실행한다. 오류는 `%LOCALAPPDATA%\ai-usage-widget\tray.log`에 남는다. |

## 제거

```
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1 -Uninstall
```

남은 설정과 데이터는 `%LOCALAPPDATA%\ai-usage-widget` 폴더를 지우면 없어진다.

## 개인정보

- 위젯은 로그인 정보나 토큰을 읽거나 저장하지 않는다. 각 서비스의 공식 CLI를 실행해 결과만 읽는다.
- 사용률과 설정은 내 PC의 `%LOCALAPPDATA%\ai-usage-widget`에만 저장하고 어디에도 보내지 않는다.

## 알아둘 점

- ChatGPT 값은 유료 플랜에서 ChatGPT와 Codex가 함께 쓰는 사용량이다. Instant 텍스트 답변은 포함되지 않는다.
- Gemini 앱의 사용량은 읽을 공식 방법을 찾지 못해 지원하지 않는다. Antigravity 안의 Gemini 한도와는 별개다.
- Claude는 CLI가 출력하는 문장을 읽으므로, CLI 문구가 바뀌면 위젯을 고칠 때까지 오류가 날 수 있다.
- Claude와 Antigravity의 요금제 이름은 자동으로 알 수 없어 직접 고른 값을 보여 준다. 요금제를 바꾸면 설정에서도 바꾼다.
- 모델별 추가 한도(예: Claude의 Fable)는 사용률이 0%이면 숨긴다.

## 개발

```
python -m pip install -r requirements-dev.txt
python -m pytest                     # 실제 계정을 쓰지 않는다
python -m collector.main --once      # 한 번 수집해 저장
python -m collector.main --dry-run   # 가짜 데이터를 화면에만 출력
```

- `collector/`는 CLI를 실행해 `usage.json`을 만들고, `display/`는 그 파일을 읽어 보여 준다.
- `usage.json`의 `status`는 `ok`, `stale`(60분 이내의 마지막 성공값), `error`, `unsupported`(CLI 없음) 중 하나다.
- `AI_USAGE_WIDGET_DATA_DIR`로 저장 폴더를, `AI_USAGE_WIDGET_CLAUDE_BIN`, `_CODEX_BIN`, `_AGY_BIN`으로 CLI 경로를 바꿀 수 있다.

[SPEC.md](SPEC.md)는 처음 작성한 설계 문서이고 다음은 그 뒤에 바뀌었다.

- Gemini 앱은 제외했다.
- 토큰을 다루지 않으므로 `secrets.py`와 `keyring`은 쓰지 않는다.
- 아이콘은 가장 높은 사용률 숫자 대신 서비스별 막대를 보여 준다.
- 맥(Phase 3)은 아직 만들지 않았다. 수집기의 맥 경로도 검증하지 않았다.
