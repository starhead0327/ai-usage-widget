# AI 사용량 통합 위젯 — 설계 스펙 (Claude Code 작업 지시서)

이 문서를 프로젝트 폴더 루트에 두고 Claude Code에게 "이 스펙대로 Phase 0부터 진행해줘"라고 지시한다.

---

## 0. 목표

Claude, ChatGPT, Gemini 구독 사용량과 Antigravity 사용량 한도를 **한눈에** 보여주는 도구.

- 윈도우 노트북 (먼저 구축): 작업 표시줄 트레이 아이콘 (pystray)
- 맥 (나중에 추가): 메뉴바 (SwiftBar)
- 작업 중에도 항상 보여야 하므로 바탕화면 위젯이 아니라 **메뉴바·트레이**로 만든다.

---

## 1. 작업 규칙 (반드시 지킬 것)

1. **Phase 0(조사)이 끝나기 전에는 코드를 작성하지 않는다.** 조사 결과를 보고하고 내 승인을 받은 뒤 진행한다.
2. 서비스별 데이터 수집 방식은 **내가 선택한다.** 선택지를 장단점과 함께 제시할 것.
3. 토큰, 쿠키, 세션 값은 **절대 코드·로그·JSON·git에 남기지 않는다.** 저장은 `keyring`(맥 키체인 / 윈도우 자격 증명 관리자)만 사용한다.
4. 서비스 약관에 걸릴 수 있는 방식(웹 스크래핑, 비공개 API 호출)은 그렇다고 명시하고 내 확인을 받는다.
5. 한 서비스가 실패해도 나머지는 정상적으로 표시되어야 한다. 실패하면 해당 항목만 `error` 상태로 표시한다.
6. 맥 전용 코드와 윈도우 전용 코드는 `display/` 아래에만 둔다. 수집기는 OS 공통이다.

---

## 2. 아키텍처

```
[수집기 (Python, OS 공통)]  →  usage.json  →  [표시 계층 (OS별)]
   providers/ 4개                               macOS: SwiftBar 플러그인
   주기 실행 (5~10분)                            Windows: pystray 트레이 앱
```

- **수집기**는 각 서비스의 사용량을 모아 `usage.json` 하나로 저장한다.
- **표시 계층**은 그 JSON을 읽기만 한다. 서비스 API를 직접 부르지 않는다.
- **주기 실행**: 맥은 launchd(또는 SwiftBar의 새로고침 주기), 윈도우는 작업 스케줄러.

### 폴더 구조

```
ai-usage-widget/
├── SPEC.md                  # 이 문서
├── README.md                # 설치·실행 방법 (맥/윈도우)
├── collector/
│   ├── main.py              # 모든 provider 실행 → usage.json 저장
│   ├── config.py            # 경로·주기·임계값, OS별 경로 분기
│   ├── secrets.py           # keyring 래퍼
│   └── providers/
│       ├── base.py          # Provider 인터페이스
│       ├── claude.py
│       ├── chatgpt.py
│       ├── gemini.py
│       └── antigravity.py
├── display/
│   ├── macos/swiftbar_plugin.py
│   └── windows/tray_app.py
├── scripts/
│   ├── install_macos.sh     # launchd·SwiftBar 등록
│   └── install_windows.ps1  # 작업 스케줄러·시작프로그램 등록
└── tests/                   # provider별 파싱 테스트 (응답 샘플은 가짜 값으로)
```

---

## 3. 데이터 형식 (`usage.json`)

```json
{
  "updated_at": "2026-12-17T11:10:00+09:00",
  "host": "macbook",
  "providers": [
    {
      "id": "claude",
      "name": "Claude",
      "status": "ok",
      "metrics": [
        {
          "label": "5시간 한도",
          "used_pct": 42.0,
          "resets_at": "2026-12-17T14:00:00+09:00"
        },
        {
          "label": "주간 한도",
          "used_pct": 18.0,
          "resets_at": "2026-12-21T09:00:00+09:00"
        }
      ],
      "source": "어떤 방식으로 가져왔는지 한 줄",
      "error": null
    }
  ]
}
```

- `status`: `ok` | `stale`(마지막 성공값 재사용) | `error` | `unsupported`
- `used_pct`를 못 구하면 `used` / `limit` 같은 원시값을 넣고 `used_pct`는 null로 둔다.
- 서비스마다 한도 종류(5시간, 주간, 일일, 모델별)가 다르므로 `metrics`는 배열로 둔다.

### Provider 인터페이스

```python
class Provider:
    id: str
    name: str
    def fetch(self) -> ProviderResult: ...  # 예외는 내부에서 잡고 status="error"로 반환
```

---

## 4. 표시 방식

공통 규칙:
- **아이콘/제목**: 모든 서비스 중 `used_pct`가 가장 높은 값 하나만 표시 (예: `AI 78%`)
- **색 단계**: 70% 미만 보통 / 70~90% 경고 / 90% 이상 위험
- **펼쳤을 때**: 서비스별 한 줄씩, `이름 · 한도명 · % · 리셋까지 남은 시간`
- 마지막 갱신 시각과 "지금 새로고침" 메뉴
- `usage.json`이 15분 넘게 갱신되지 않으면 아이콘에 표시

맥 (SwiftBar): 플러그인 출력 형식 사용, 새로고침 주기는 파일명으로 설정 (`usage.5m.py`).
윈도우 (pystray): 아이콘 이미지에 % 숫자를 그려 넣고(Pillow), 클릭하면 메뉴로 전체 표시.

---

## 5. 단계별 진행 (Phase)

### Phase 0 — 데이터 수집 방식 조사 (코드 작성 금지)
서비스마다 아래 표를 채워서 보고한다.

| 항목 | 내용 |
|---|---|
| 가져올 수 있는 한도 | (예: 5시간 / 주간 / 모델별) |
| 방법 후보 | 공식 API / 로컬 앱 데이터 / CLI 명령 / 웹 세션 / 직접 카운트 |
| 필요한 인증 | |
| 안정성 | 공식 지원인지, 바뀔 위험이 큰지 |
| 약관 위험 | |
| 맥·윈도우 차이 | 파일 경로, 프로세스 이름 등 |
| 추천안 | |

조사 힌트 (확인 필요, 추측으로 단정하지 말 것):
- **Claude**: Claude Code의 사용량 표시 기능(`/usage` 등)이 어떤 인증과 엔드포인트로 데이터를 가져오는지 확인
- **Antigravity**: 앱이 할당량을 보여주므로 로컬 프로세스, 로컬 서버, 설정·캐시 파일에서 읽을 수 있는지 확인
- **ChatGPT / Gemini**: 공식 경로가 없으면 대안(웹 세션, 수동 입력, 사용 횟수 직접 세기)을 비교

**완료 기준**: 4개 서비스의 표 + 각 추천안 → 내가 방식 선택

### Phase 1 — 수집기 (윈도우에서)
- 내가 고른 방식대로 provider 구현, `usage.json` 생성
- OS 의존 부분(경로·프로세스)은 처음부터 `config.py`에서 윈도우/맥 분기로 작성 (맥 쪽은 나중에 검증)
- `python -m collector.main --once`로 1회 실행, `--dry-run`으로 인증 없이 가짜 데이터 출력
- **완료 기준**: 실제 계정으로 4개(또는 지원 가능한 것) 모두 값이 나오고, 하나를 일부러 실패시켜도 나머지는 정상

### Phase 2 — 윈도우 표시 (트레이)
- pystray 트레이 앱, `install_windows.ps1`(작업 스케줄러 + 로그인 시 자동 실행)
- **완료 기준**: 트레이에 최고 %가 보이고, 클릭하면 전체 목록과 리셋 시간이 보이며, 재부팅 후에도 자동으로 뜸

### Phase 3 — 맥 (맥에서 별도 세션으로 진행)
- 수집기의 맥 경로·프로세스 분기 검증
- SwiftBar 플러그인 작성, `install_macos.sh`로 등록까지 자동화
- **완료 기준**: 메뉴바에 최고 %가 보이고, 펼치면 전체 목록과 리셋 시간이 보임

### Phase 4 — 다듬기 (선택)
- 임계값을 넘으면 알림 (맥 알림센터 / 윈도우 토스트)
- 사용량 기록을 남겨 일·주 단위 추이 보기
- 두 기기의 사용량은 같은 계정이므로 기기별로 따로 수집해도 같은 값이 나오는지 확인

---

## 6. 기술 스택

- Python 3.11+, `requests`/`httpx`, `keyring`, `pystray`, `Pillow`
- 맥: SwiftBar, launchd
- 윈도우: 작업 스케줄러, PowerShell
- 외부 패키지는 최소화하고 `requirements.txt`에 버전 고정

---

## 7. 보고 방식

각 Phase가 끝나면 다음 세 가지만 짧게 보고한다.
1. 완료한 것
2. 막힌 것 / 내가 결정해야 할 것
3. 다음 Phase에서 할 일
