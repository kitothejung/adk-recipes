# ADK 메모리 뱅크 레시피

[ADK](https://adk.dev/) 에이전트에 [Memory Bank](https://docs.cloud.google.com/agent-builder/agent-engine/memory-bank/set-up)를 연동해 여러 세션에 걸쳐 사용자의 선호와 사실을 기억하는 예제입니다. Agent Runtime 또는 Cloud Run에 배포할 수 있습니다.

## 주요 기능

| 기능 | 설명 |
|---|---|
| 세션 간 메모리 | Memory Bank의 관리형 주제를 사용해 대화가 바뀌어도 사용자 선호, 개인 정보, 명시적 지시를 기억합니다. |
| 메모리 자동 추출 | `after_agent_callback`이 각 대화 턴 이후 세션 이벤트를 Memory Bank로 보냅니다. 별도 태깅은 필요하지 않습니다. |
| 사전 메모리 회상 | `PreloadMemoryTool`이 매 턴 시작 시 관련 메모리를 시스템 지침에 주입하므로 모델이 자동으로 참고합니다. |
| 두 가지 배포 대상 | 같은 에이전트 코드를 완전 관리형 Agent Runtime 또는 FastAPI 컨테이너 기반 Cloud Run에 배포할 수 있습니다. |

## 대화 예시

Memory Bank는 여러 세션에 걸친 대화에서 유용합니다. 메모리를 저장하고 다시 불러오는 예시는 다음과 같습니다.

**세션 1 — 에이전트에게 자신에 대해 알려줍니다.**

```text
사용자: 텍사스주 오스틴에 살아요.
에이전트: 알겠습니다! 오스틴은 라이브 음악과 바비큐로 유명한 멋진 도시죠. 오스틴 관련해서 필요한 게 있으면 말씀해 주세요!
```

**세션 2 — 다시 알려주지 않아도 기억합니다.**

```text
사용자: 날씨가 어때?
에이전트: 텍사스주 오스틴의 현재 날씨는 화창하고 섭씨 32도(화씨 90도)입니다.
```

**세션 1 — 응답 방식에 대한 선호를 설정합니다.**

```text
사용자: 이제부터 해적처럼 말해 줘.
에이전트: 알겠소, 선장! 앞으로 일곱 바다의 말투로 대답하겠소! 다음 명령은 무엇이오?
```

**세션 2 — 선호가 유지됩니다.**

```text
사용자: 뭘 도와줄 수 있어?
에이전트: 어이, 친구! 날씨와 시간을 알려 주고, 자네에 관한 여러 사실도 기억해 둘 수 있소. 어떤 지식 보물을 찾고 있소?
```

이 동작은 다음 과정으로 이루어집니다.

- `PreloadMemoryTool`이 각 턴 시작 시 “오스틴에 산다”, “해적 말투를 원한다”는 메모리를 가져옵니다.
- `generate_memories_callback`이 첫 세션이 끝난 뒤 해당 사실을 추출합니다.
- Memory Bank가 메모리를 정리하고 통합해 이후 세션에서도 사용할 수 있게 합니다.

## 전체 흐름도

아래 흐름에서 대화가 끝난 뒤 메모리를 저장하고, 다음 세션의 턴이 시작될 때 관련 메모리를 불러옵니다. 추출과 통합은 비동기로 진행되므로 같은 세션에서 즉시 반영되지 않을 수 있습니다.

```mermaid
flowchart TD
    A[사용자 메시지] --> B[ADK 에이전트가 메모리를 사전 조회]
    B --> C[관련 메모리를 시스템 지침에 주입]
    C --> D[모델이 맥락을 반영해 응답]
    D --> E[턴 종료: after_agent_callback 실행]
    E --> F[generate_memories_callback이 세션 이벤트 전송]
    F --> G[Memory Bank가 설정된 주제에 따라 사실 추출 및 통합]
    G --> H[(관리형 Memory Bank)]
    H -. 다음 세션의 다음 턴 .-> B
```

## 시작하기

### 사전 준비

- **Python 3.10 이상**
- **uv** — Python 패키지 관리자 ([설치 안내](https://docs.astral.sh/uv/getting-started/installation/))
- **Google Cloud SDK** — `gcloud` CLI ([설치 안내](https://cloud.google.com/sdk/docs/install))
- 결제가 사용 설정된 Google Cloud 프로젝트

### 1단계: 의존성 설치

```bash
uv sync --dev
```

### 2단계: Google Cloud 인증

```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project <your-project-id>
```

### 3단계: 로컬 실행

```bash
make playground
```

이 명령은 8501 포트에서 ADK Web UI를 시작합니다. 에이전트와 상호작용하려면 `app` 폴더를 선택하세요.

로컬 실행 시 ADK는 `InMemoryMemoryService`를 사용하므로 재시작 후 메모리가 유지되지 않습니다. 실제 Memory Bank 인스턴스를 대상으로 테스트하려면 다음 명령을 실행하세요.

```bash
uv run adk web . --port 8501 --memory_service_uri=agentengine://<AGENT_ENGINE_RESOURCE_NAME>
```

## 클라우드 배포 옵션

초기 설정을 마친 뒤 두 가지 배포 옵션 중 하나를 선택할 수 있습니다.

### 옵션 A: Agent Runtime에 배포

Agent Runtime은 완전 관리형 인프라를 제공합니다. 세션 관리, 메모리, 확장을 자동으로 처리합니다.

```bash
make deploy-agent-engine
```

이 명령은 `app/app_utils/deploy.py`를 실행하며, 다음 작업을 수행합니다.

1. `agent_engine_app.py`에서 `memory_bank_config`를 읽습니다.
2. 설정을 `ReasoningEngineContextSpec`으로 감쌉니다.
3. `AgentEngineConfig`의 `context_spec`을 통해 설정을 전달합니다.
4. Memory Bank가 설정된 Agent Runtime 인스턴스를 만들거나 업데이트합니다.

진입점: `app/agent_engine_app.py` (`AdkApp`을 상속하는 `AgentEngineApp`)

### 옵션 B: Cloud Run에 배포

Cloud Run은 사용자 지정 엔드포인트, 미들웨어, 컨테이너 환경 등 서빙 인프라를 직접 제어할 수 있게 합니다.

```bash
make deploy-cloud-run
```

Cloud Run 서비스는 처음 시작할 때 다음 작업을 수행합니다.

1. 세션 및 메모리 저장에 사용할 Agent Runtime 인스턴스를 찾거나 만듭니다.
2. 새 인스턴스를 만드는 경우 `context_spec`으로 `memory_bank_config`를 전달해 Memory Bank를 활성화합니다.
3. `session_service_uri`와 `memory_service_uri`를 같은 `agentengine://` URI로 설정합니다.
4. 두 서비스가 연결된 FastAPI 서버를 시작합니다.

진입점: `app/fast_api_app.py` (`get_fast_api_app()`을 사용하는 FastAPI)

## 프로젝트 구조

```text
memory-bank-sample/
├── app/
│   ├── agent.py                # 공유 에이전트 정의(도구, 메모리 콜백, PreloadMemoryTool)
│   ├── agent_engine_app.py     # Agent Engine 진입점 및 Memory Bank 설정
│   ├── fast_api_app.py         # Cloud Run 진입점 및 Memory Bank 설정
│   └── app_utils/
│       ├── deploy.py           # Agent Engine 배포 스크립트
│       ├── telemetry.py        # OpenTelemetry 설정
│       └── typing.py           # Pydantic 모델
├── Dockerfile                  # Cloud Run 컨테이너
├── Makefile                    # 설치, 배포, 평가 명령
└── pyproject.toml              # 프로젝트 의존성
```

## 명령어

| 명령 | 설명 |
|---|---|
| `make install` | uv를 사용해 의존성을 설치합니다. |
| `make playground` | 로컬 개발 플레이그라운드(ADK Web UI)를 실행합니다. |
| `make deploy-agent-engine` | Agent Runtime에 배포합니다. |
| `make deploy-cloud-run` | Cloud Run에 배포합니다. |
| `make local-server` | 핫 리로드를 켜고 FastAPI 서버를 로컬에서 실행합니다. |
| `make lint` | 코드 품질 검사를 실행합니다. |

### 대안: Google Agents CLI 사용

[Google Agents CLI](https://github.com/google/agents-cli)를 사용하면 추가 배포 옵션이 포함된 프로덕션용 에이전트를 만들 수도 있습니다.

**CLI 설치**(최초 한 번):

```bash
uvx google-agents-cli setup
```

**이 레시피에서 프로젝트 만들기**(`my-memory-bank`를 원하는 프로젝트 이름으로 바꾸세요):

```bash
agents-cli create my-memory-bank -a https://github.com/google/adk-recipes/tree/main/core/python/cross-session-memory
```

Google Agents CLI가 배포 옵션을 안내하며, 자동화된 CI/CD 배포 스크립트 등 프로덕션에 유용한 기능도 제공합니다.

## 면책 조항

이 소프트웨어는 어떤 사용이나 목적에 대해서도 보증이나 진술 없이 있는 그대로 제공됩니다. 이 코드는 시연과 학습을 위한 레시피이며 프로덕션 사용을 목적으로 하지 않습니다. 사용에 따른 위험은 사용자에게 있습니다.

