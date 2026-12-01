# Deep Search ADK 레시피

Gemini와 Google Agent Development Kit(ADK)로 조사 계획을 세우고, 웹 자료를 조사·검토한 뒤 출처가 포함된 보고서를 작성하는 풀스택 에이전트 레시피입니다. React 프런트엔드와 ADK 기반 FastAPI 서버를 포함하며, 조사 전에 사용자가 계획을 승인하는 Human-in-the-Loop(HITL) 단계를 보여줍니다.

## 주요 기능

- **풀스택 구성**: React UI와 FastAPI 기반 ADK 백엔드를 로컬에서 실행합니다.
- **다중 에이전트 조사**: Gemini가 조사 계획을 만들고, 웹 검색 결과를 검토하고, 부족한 부분을 보완해 최종 보고서를 작성합니다.
- **사용자 승인 및 반복 개선**: 사용자가 계획을 승인한 뒤 조사를 시작하며, 평가 결과가 충분하지 않으면 후속 검색을 반복합니다.
- **출처 링크**: 검색 결과의 grounding 메타데이터를 모아 최종 보고서의 인라인 인용으로 바꿉니다.

## 시스템 및 모듈 흐름

### 프런트엔드와 백엔드 연결

```mermaid
flowchart LR
  subgraph UI["React 프런트엔드 · frontend/src"]
    USER["사용자: 조사 주제 입력 / 계획 승인"]
    APP["App()"]
    HEALTH["checkBackendHealth()<br/>GET /api/docs"]
    SESSION["createSession()<br/>POST /api/apps/app/users/.../sessions/{id}"]
    SUBMIT["handleSubmit()<br/>POST /api/run_sse"]
    PARSE["extractDataFromSSE()\nprocessSseEventData()"]
    LABEL["getEventTitle()<br/>에이전트 이벤트 라벨링"]
    VIEW["ActivityTimeline\nChatMessagesView"]
    USER --> APP
    APP --> HEALTH
    APP --> SESSION
    APP --> SUBMIT
    SUBMIT --> PARSE --> LABEL --> VIEW
    VIEW -->|"계획 확인·승인 응답"| SUBMIT
  end

  subgraph SERVER["백엔드 · ADK API Server / FastAPI :8000"]
    PROXY["Vite /api 프록시<br/>/api 접두사 제거 후 전달"]
    API["ADK API 라우트<br/>세션 생성 /run_sse"]
    BOOT["app/__init__.py<br/>.env 및 인증 환경 초기화"]
    ENV["app/.env<br/>.env.example에서 복사"]
    CONFIG["app/config.py<br/>ResearchConfiguration"]
    ROOT["app.agent:root_agent<br/>interactive_planner_agent"]
    MODEL["Vertex AI Gemini 모델"]
    GOOGLE["Google Cloud ADC 인증<br/>프로젝트와 리전"]
    SEARCH["google_search 도구"]
    SOURCES["collect_research_sources_callback()<br/>검색 출처를 세션 상태에 저장"]
    CITATIONS["citation_replacement_callback()<br/>인용 태그를 Markdown 링크로 변환"]
    EVENTS["ADK 이벤트 스트림<br/>/run_sse 응답"]
    PROXY --> API --> ROOT
    BOOT --> ROOT
    ENV --> CONFIG --> ROOT
    ROOT --> MODEL
    CONFIG --> MODEL
    GOOGLE --> MODEL
    MODEL --> SEARCH
    SEARCH --> SOURCES
    ROOT --> CITATIONS
    ROOT --> EVENTS --> PROXY
  end

  SUBMIT --> PROXY
  EVENTS --> PARSE
```

프런트엔드는 Vite 개발 서버 `:5173`에서 실행되고 `/api/*` 요청을 `:8000` ADK API 서버로 전달합니다. `App.tsx`가 세션을 만들고 `/api/run_sse` 이벤트 스트림을 읽으며, `getEventTitle()`이 백엔드의 에이전트 이름을 활동 타임라인 이름으로 바꿉니다. 그래서 에이전트 이름을 바꾸면 프런트엔드의 이벤트 처리 코드도 함께 확인해야 합니다.

### 에이전트의 조사 및 승인 흐름

```mermaid
flowchart TD
  %% Agent nodes use a blue background; the human approval step uses yellow.
  classDef agent fill:#e8f1ff,stroke:#2563eb,stroke-width:2px,color:#172554;
  classDef human fill:#fff4cc,stroke:#d97706,stroke-width:2px,color:#78350f;

  START["사용자가 조사 주제 입력"] --> ROOT["interactive_planner_agent\n계획·대화 담당 root LlmAgent"]
  ROOT -->|"AgentTool 호출"| PLAN["plan_generator<br/>조사 목표와 태그가 있는 계획 작성"]
  PLAN --> REVIEW["사용자에게 계획 표시"]
  REVIEW -->|"수정 요청"| ROOT
  REVIEW -->|"명시적 승인"| PIPE["research_pipeline\nSequentialAgent"]

  subgraph PIPELINE["승인 후 자동 조사 파이프라인"]
    OUTLINE["section_planner<br/>개요 작성 → report_sections"]
    RESEARCH["section_researcher<br/>google_search → section_research_findings"]
    COLLECT["collect_research_sources_callback()<br/>sources / url_to_short_id 수집"]
    EVALUATE["research_evaluator<br/>Feedback: pass/fail + follow_up_queries"]
    CHECK["EscalationChecker._run_async_impl()<br/>pass면 LoopAgent 종료"]
    MORE["enhanced_search_executor<br/>후속 검색 및 조사 결과 보완"]
    COMPOSE["report_composer_with_citations<br/>최종 인용 보고서 생성"]
    REPLACE["citation_replacement_callback()<br/>인용 태그를 Markdown 링크로 교체"]

    OUTLINE --> RESEARCH --> COLLECT --> EVALUATE --> CHECK
    CHECK -->|"pass"| COMPOSE
    CHECK -->|"fail"| MORE --> COLLECT
    COMPOSE --> REPLACE

    %% Apply the background color to agent boxes.
    class ROOT,PLAN,PIPE,OUTLINE,RESEARCH,EVALUATE,CHECK,MORE,COMPOSE agent;
    class REVIEW human;
  end

  PIPE --> OUTLINE
  REPLACE --> RESULT["최종 보고서와 인라인 출처"]
  EVALUATE -.->|"반복 상한: MAX_SEARCH_ITERATIONS"| MORE
```

`research_evaluator`가 `pass`를 반환하면 `EscalationChecker`가 반복 루프를 종료합니다. `fail`이면 `enhanced_search_executor`가 후속 질문을 검색하고, 이 과정은 `MAX_SEARCH_ITERATIONS` 횟수 안에서 반복됩니다. 사용자 승인 전에는 조사 파이프라인이 실행되지 않습니다.

`app/.env`에는 Vertex AI 프로젝트, 리전, 모델 이름과 조사 반복 횟수를 설정합니다.

## 로컬에서 Vertex AI로 실행하기

### 필요한 프로그램

- **Python 3.11 또는 3.12**: 이 레시피의 `pyproject.toml`은 Python `>=3.11,<3.13`을 요구합니다.
- **uv**: Python 가상환경과 패키지를 관리합니다. Windows에서는 WinGet으로 설치할 수 있습니다.
- **Node.js LTS와 npm**: React 개발 서버와 프런트엔드 패키지 설치에 필요합니다. [Node.js 다운로드 페이지](https://nodejs.org/)에서 설치합니다.
- **Google Cloud CLI(gcloud)** 및 Vertex AI API가 활성화된 Google Cloud 프로젝트

```powershell
winget install --id OpenJS.NodeJS.LTS -e
```

Node.js 설치가 끝나면 PowerShell 또는 VS Code 터미널을 새로 열어 PATH를 갱신합니다.

```powershell
winget install --id=astral-sh.uv -e
```

설치 후 새 PowerShell 창을 열어 명령을 확인합니다.

```powershell
uv --version
python --version
node --version
npm --version
```

uv의 다른 설치 방식은 [공식 설치 안내](https://docs.astral.sh/uv/getting-started/installation/)를 참고하세요.

### 전용 가상환경과 패키지 설치

각 레시피의 `pyproject.toml`과 `uv.lock`에 필요한 Python 패키지가 선언되어 있습니다. Deep Search 디렉터리에서 `uv sync`를 실행하면 이 레시피 전용 `.venv`를 만들고 잠금 파일 기준으로 설치합니다. 저장소 루트의 공용 `.venv`가 활성화되어 있어도 이 프로젝트 전용 환경을 사용하세요.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
uv sync --python 3.12
npm --prefix frontend install
```

`uv sync`가 Python 3.12를 찾지 못하면 먼저 승인된 Python 3.12 설치를 준비한 뒤 다시 실행합니다. 이 레시피는 Python 3.13 이상과 호환되지 않습니다.

### Google Cloud 및 Vertex AI 설정

1. Google Cloud Console에서 프로젝트 `project-29f713e7-8db0-4fdd-a41`를 선택하고 결제를 연결합니다.
2. 해당 프로젝트에서 **Vertex AI API**를 사용 설정합니다.
3. [Google Cloud CLI 설치 안내](https://cloud.google.com/sdk/docs/install)에 따라 `gcloud`를 설치합니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
gcloud auth login
gcloud auth application-default login
gcloud config set project project-29f713e7-8db0-4fdd-a41
gcloud auth application-default set-quota-project project-29f713e7-8db0-4fdd-a41
```

설정 예시를 복사하고 프로젝트 ID와 리전을 입력합니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
Copy-Item app/.env.example app/.env
notepad app/.env
```

`app/.env`에는 이미 사용하는 프로젝트 ID `project-29f713e7-8db0-4fdd-a41`와 리전 `global`을 설정해야 합니다. 이 레시피는 Vertex AI 전용이며 `GOOGLE_API_KEY`를 사용하지 않습니다.

인증과 프로젝트가 맞는지 확인합니다.

```powershell
gcloud auth application-default print-access-token
gcloud config get-value project
```

### 백엔드와 웹 UI 실행

각 서버는 별도의 PowerShell 터미널에서 실행합니다. 두 터미널 모두 Deep Search 디렉터리에서 시작합니다. 새 터미널에서 백엔드를 켤 때는 프로젝트 ID를 직접 지정합니다.

터미널 1 — ADK API 백엔드. 프로젝트 폴더로 이동한 뒤 백엔드를 실행합니다:

```powershell
cd C:\project\adk-recipes\core\python\deep-search
$env:GOOGLE_CLOUD_PROJECT = "project-29f713e7-8db0-4fdd-a41"
uv run --python 3.12 adk api_server app --allow_origins="*"
```

터미널 2 — React 프런트엔드:

```powershell
cd C:\project\adk-recipes\core\python\deep-search
npm --prefix frontend run dev
```

브라우저에서 `http://localhost:5173`을 열어 조사 주제를 입력하고, 에이전트가 제안한 계획을 검토한 다음 승인합니다. 백엔드는 `http://localhost:8000`에서 실행됩니다. 프런트엔드의 `/api` 요청은 Vite가 백엔드로 전달합니다.

### ADK 기본 웹 UI로 실행

React 프런트엔드 대신 ADK 기본 플레이그라운드를 실행하려면 백엔드 대신 다음 명령을 사용합니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
uv run --python 3.12 adk web --port 8501
```

브라우저에서 `http://localhost:8501`을 엽니다.

## 에이전트 정보

| 항목 | 설명 |
| --- | --- |
| 상호작용 유형 | 워크플로 |
| 복잡도 | 고급 |
| 에이전트 구성 | 다중 에이전트 |
| 주요 구성요소 | Function Calling, 웹 검색, React UI, Human-in-the-Loop |
| 분야 | 범용 |

## 주요 모듈과 파일

- [`app/agent.py`](app/agent.py): root 에이전트, 하위 에이전트, 순차 파이프라인과 평가 반복, 출처 수집·인용 변환 콜백을 정의합니다.
- [`app/config.py`](app/config.py): 모델명과 검색 반복 횟수를 환경변수에서 읽습니다.
- [`app/__init__.py`](app/__init__.py): `.env`와 Vertex AI 인증 정보를 준비한 뒤 `root_agent`를 내보냅니다.
- [`frontend/src/App.tsx`](frontend/src/App.tsx): 세션 생성, 백엔드 상태 확인, SSE 이벤트 처리, 에이전트별 UI 업데이트를 담당합니다.
- [`frontend/src/components/ActivityTimeline.tsx`](frontend/src/components/ActivityTimeline.tsx): 조사 진행 이벤트를 타임라인으로 렌더링합니다.
- [`frontend/src/components/ChatMessagesView.tsx`](frontend/src/components/ChatMessagesView.tsx): 사용자·에이전트 메시지와 최종 보고서를 표시합니다.
- [`tests/test_runnability.py`](tests/test_runnability.py): 에이전트 초기화를 확인하는 테스트입니다.

## 에이전트 동작 자세히 보기

백엔드 에이전트 정의는 `app/agent.py`에 있습니다. 두 단계로 동작합니다.

### 1단계: 계획 작성과 사용자 검토

1. 사용자가 조사 주제를 입력합니다.
2. `interactive_planner_agent`가 `AgentTool(plan_generator)`를 호출해 조사 목표를 작성합니다.
3. 계획은 사용자가 수정 요청을 할 수 있고, 명시적으로 승인해야 조사로 넘어갑니다.
4. 계획의 `[RESEARCH]`는 자료 조사 작업, `[DELIVERABLE]`은 보고서·표처럼 결과물을 만드는 작업을 표시합니다. `[MODIFIED]`, `[NEW]`, `[IMPLIED]`는 계획 변경 태그입니다.

### 2단계: 조사·평가·보고서 작성

1. `section_planner`가 계획을 보고서 개요(`report_sections`)로 정리합니다.
2. `section_researcher`가 `google_search`로 자료를 조사해 `section_research_findings`에 기록합니다.
3. `collect_research_sources_callback()`이 grounding 출처를 세션 상태의 `sources` 및 `url_to_short_id`에 저장합니다.
4. `research_evaluator`가 조사 품질을 `pass` 또는 `fail`로 평가합니다.
5. `pass`면 `EscalationChecker`가 반복을 멈추고, `fail`이면 `enhanced_search_executor`가 후속 검색을 수행합니다. 반복 횟수는 `MAX_SEARCH_ITERATIONS`로 제한합니다.
6. `report_composer_with_citations`가 출처 태그가 있는 보고서를 작성합니다. `citation_replacement_callback()`이 태그를 Markdown 링크로 바꿉니다.

## 예시 대화

```text
사용자: 최근 Google I/O에 대한 보고서를 작성해줘.
에이전트: 조사 계획을 제안합니다. 수정하거나 승인해 주세요.
사용자: 좋아. 진행해.
에이전트: 계획에 따라 웹 조사, 평가와 보완을 거친 뒤 출처 링크가 포함된 보고서를 작성합니다.
```

## 수정 및 확장

- **에이전트 동작 변경**: `app/agent.py`에서 프롬프트, 도구, 에이전트 구성과 흐름을 변경합니다.
- **모델·조사 횟수 조정**: `app/.env`에서 `MODEL_NAME`, `MAX_SEARCH_ITERATIONS`를 조정합니다.
- **프런트엔드 연동 유지**: `App.tsx`는 `section_researcher`, `enhanced_search_executor`, `report_composer_with_citations` 등 에이전트 이름으로 이벤트를 분류합니다. 이름을 바꾸면 프런트엔드의 `getEventTitle()`과 메시지 렌더링 로직도 함께 바꿔야 합니다.
- **백엔드만 사용**: `app.agent:root_agent`를 ADK 런타임에 연결하면 React UI 없이도 실행할 수 있습니다.

## 문제 해결

- **인증 오류**: Vertex AI API 사용 설정, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, ADC 인증 상태를 확인합니다.
- **429 / 할당량 오류**: Google Cloud Console에서 Vertex AI 프로젝트 할당량을 확인하세요. 필요한 경우 `MAX_SEARCH_ITERATIONS`를 낮춰 전체 검색 횟수를 줄입니다.
- **백엔드 연결 실패**: 백엔드 `:8000`과 프런트엔드 `:5173` 실행 여부를 확인합니다. Vite가 `/api`를 백엔드 `:8000`으로 프록시합니다.
- **에이전트 이벤트가 UI에 표시되지 않음**: `app/agent.py`의 이름과 `frontend/src/App.tsx`의 에이전트 이름 분기가 일치하는지 확인합니다.
- 자세한 내용은 [ADK 문서](https://google.github.io/adk-docs/)와 [Vertex AI 인증 가이드](https://cloud.google.com/vertex-ai/docs/authentication)를 참고하세요.

## 기술 스택

- **백엔드**: [Google ADK](https://github.com/google/adk-python), [FastAPI](https://fastapi.tiangolo.com/), Gemini
- **프런트엔드**: [React](https://react.dev/), [Vite](https://vite.dev/), [Tailwind CSS](https://tailwindcss.com/), [shadcn/ui](https://ui.shadcn.com/)

## 안내

이 레시피는 에이전트 구현을 설명하기 위한 예시입니다. 실제 서비스에 적용하기 전에는 요구사항에 맞는 테스트와 보안 검토, 운영 환경에 맞는 보호 조치를 추가해야 합니다.
