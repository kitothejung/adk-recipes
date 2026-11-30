# Deep Search 백엔드 흐름 설명

이 문서는 Deep Search 백엔드가 **어디서 시작해 어떤 순서로 실행되는지**를 따라가며 설명합니다. 파일 하나씩 따로 읽는 대신, 실행 준비 → 요청 받기 → 계획 만들기 → 승인 뒤 조사 → 보고서 반환 순서로 연결했습니다.

## 1. 전체 흐름 한눈에 보기

```mermaid
flowchart TD
  START[PowerShell에서 ADK 서버 실행] --> ADK[ADK API 서버: FastAPI]
  ADK --> INIT[app/__init__.py 로드]
  INIT --> ENV[.env 값과 Google ADC 준비]
  ENV --> CONFIG[app/config.py: 모델·반복 횟수 설정]
  CONFIG --> AGENT[app/agent.py: root_agent 구성]
  UI[React 화면] -->|Vite /api 프록시| ADK
  ADK --> SESSION[세션 생성]
  SESSION --> REQUEST[사용자 메시지: /run_sse]
  REQUEST --> PLAN[interactive_planner_agent]
  PLAN -->|계획 생성 도구| GENERATOR[plan_generator]
  GENERATOR --> WAIT[사용자에게 계획 제시 및 승인 대기]
  WAIT -->|수정 의견| PLAN
  WAIT -->|명시적 승인| PIPE[research_pipeline]
  PIPE --> OUTLINE[section_planner]
  OUTLINE --> SEARCH[section_researcher + google_search]
  SEARCH --> SOURCES[출처 수집 콜백]
  SOURCES --> EVAL[research_evaluator]
  EVAL --> CHECK{통과?}
  CHECK -->|아니오, 반복 한도 이내| FOLLOW[enhanced_search_executor]
  FOLLOW --> SOURCES
  CHECK -->|예 또는 반복 종료| COMPOSE[report_composer]
  COMPOSE --> CITATION[인용 태그를 링크로 변환]
  CITATION --> EVENTS[ADK가 이벤트를 SSE로 전송]
  EVENTS --> UI
```

## 2. 시작: PowerShell 명령이 백엔드를 띄우는 과정

개발자는 프로젝트 폴더에서 다음처럼 실행합니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
$env:GOOGLE_CLOUD_PROJECT = "project-29f713e7-8db0-4fdd-a41"
uv run --python 3.12 adk api_server app --allow_origins="*"
```

- `cd`는 현재 터미널의 폴더를 프로젝트 폴더로 바꿉니다. ADK가 `app` 패키지와 설정 파일을 찾는 기준이 됩니다.
- `uv run`은 이 프로젝트의 `.venv`에 설치된 Python 도구를 실행합니다. `--python 3.12`는 사용할 Python 버전을 지정합니다.
- `adk api_server app`은 ADK의 HTTP API 서버를 실행하고 `app` 패키지를 로드하라고 지시합니다. 개발용 서버는 기본적으로 `localhost:8000`에 열립니다.
- `--allow_origins="*"`은 브라우저 요청의 출처 제한을 넓히는 개발 설정입니다. 로컬 개발에서 Vite 화면이 요청할 수 있게 사용합니다.
- `$env:GOOGLE_CLOUD_PROJECT`는 현재 PowerShell 창에서만 유효한 환경 변수입니다. Google Cloud 프로젝트의 ID를 ADK와 Google Gen AI 라이브러리에 알려줍니다.

`app`은 파일명이 아니라 Python 패키지 이름입니다. ADK는 이를 불러오며 [app/__init__.py](app/__init__.py)를 실행합니다. 파이썬에서 패키지를 가져오면 그 폴더의 `__init__.py`가 초기화 코드로 먼저 실행됩니다.

## 3. 초기화: 인증과 설정을 준비하는 순서

### `app/__init__.py`

이 파일은 에이전트를 불러오기 전에 환경을 준비합니다.

1. `load_dotenv(Path(__file__).parent / ".env")`가 `app/.env` 파일이 있으면 환경 변수로 읽습니다. `Path(__file__).parent`는 현재 `__init__.py`가 들어 있는 `app` 폴더입니다. PowerShell에서 이미 설정한 변수는 dotenv의 기본 동작상 기존 값을 유지합니다.
2. `google.auth.default()`가 Application Default Credentials(ADC)를 찾습니다. 로컬에서는 보통 `gcloud auth application-default login`으로 저장한 사용자 인증 정보를 사용합니다.
3. `os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id or "")`는 프로젝트 변수가 아직 없을 때만 ADC에서 발견한 프로젝트 ID를 채웁니다. 실행 명령에서 직접 프로젝트를 지정했다면 그 값을 유지합니다.
4. `GOOGLE_CLOUD_LOCATION`이 정해지지 않았으면 `global`을 기본 리전으로 설정합니다.
5. `GOOGLE_GENAI_USE_VERTEXAI`를 `True`로 고정합니다. 이 레시피는 Gemini API 키 방식 대신 Google Cloud Vertex AI를 사용합니다.
6. 마지막의 `from app.agent import root_agent`가 에이전트 정의를 가져옵니다. 환경 변수 준비 전에 에이전트를 가져오면 모델 객체가 잘못된 인증 모드나 모델 설정을 읽을 수 있으므로, 이 순서가 중요합니다.

### `app/config.py`

`config.py`는 모델 객체가 참조할 값들을 묶습니다.

- `load_dotenv(...)`는 `app/.env`를 읽습니다. `.env.example`은 복사용 예시일 뿐 자동 적용되지 않습니다.
- `google.auth.default()`와 `os.environ.setdefault(...)`는 패키지 초기화 때와 마찬가지로, 프로젝트 ID와 기본 리전이 비어 있을 때 보완합니다.
- `os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"`는 다른 환경 변수에 `False`가 있어도 Vertex AI 사용을 유지합니다.
- `ResearchConfiguration`은 설정들을 담는 데이터 클래스입니다. `worker_model`은 조사/생성 에이전트용 모델, `critic_model`은 평가와 보고서 작성용 모델, `max_search_iterations`는 품질 보완 반복 상한입니다.
- `os.getenv("MODEL_NAME")`은 `.env`에 설정된 모델 이름을 읽습니다. `MAX_SEARCH_ITERATIONS`가 없으면 기본값 `2`를 사용합니다.
- `config = ResearchConfiguration()`은 위 설정을 읽어 실제 설정 객체를 하나 만듭니다.

### `.env`와 ADC가 각각 하는 일

`.env`는 **어느 프로젝트·리전·모델을 쓸지** 알려줍니다. ADC는 **누구의 Google Cloud 권한으로 요청할지** 알려줍니다. Chrome에서 Cloud Console에 로그인한 것과 로컬 ADC 로그인은 별개입니다. 로컬 ADC는 다음 명령으로 준비합니다.

```powershell
gcloud auth application-default login
```

이 예제에서 확인된 동작 모델은 `gemini-3.5-flash-lite`입니다. 실제 `app/.env`의 `MODEL_NAME`도 그 값으로 맞춰야 합니다. 로그에 `404 NOT_FOUND`가 나오면 프로젝트가 그 모델에 접근할 수 없거나, 해당 위치에서 모델을 사용할 수 없다는 뜻입니다.

## 4. 서버가 `app/agent.py`에서 에이전트들을 만드는 과정

`app/agent.py`는 요청이 오기 전에 에이전트 객체와 워크플로를 선언합니다. 선언했다고 바로 검색을 시작하는 것은 아닙니다. ADK가 요청을 받을 때 이 객체들을 실행합니다.

### 공통 모델과 자료 형식

- `model = Gemini(model=config.worker_model)`은 조사 및 계획 역할의 Gemini 모델 연결 설정을 만듭니다.
- `critic_model = Gemini(model=config.critic_model)`은 평가자와 최종 보고서 작성자가 사용할 Gemini 설정입니다. 현재 둘 다 `MODEL_NAME`에서 읽으므로 같은 모델 이름을 사용합니다.
- `SearchQuery(BaseModel)`는 검색 질문 하나를 담는 자료 형식이며, `search_query` 문자열 필드를 가집니다.
- `Feedback(BaseModel)`는 조사 평가 결과의 자료 형식입니다. `grade`는 `pass` 또는 `fail`, `comment`는 이유, `follow_up_queries`는 보완 검색어 목록입니다. Pydantic 모델을 `output_schema`로 지정하면 모델 응답을 이 구조로 제한합니다.

### 첫 요청과 계획 작성

1. ADK가 브라우저 요청의 메시지를 세션에 넣고 `root_agent` 실행을 시작합니다.
2. `root_agent = interactive_planner_agent`이므로 처음 실행되는 것은 `interactive_planner_agent`입니다.
3. 이 에이전트는 요청에 바로 답하지 않고 `AgentTool(plan_generator)`를 호출해 조사 계획 초안을 만듭니다.
4. `plan_generator`는 `LlmAgent`입니다. `instruction`은 모델에게 줄 역할 지침, `tools=[google_search]`는 필요할 때 사용할 수 있는 검색 도구입니다. 계획 단계에서는 원칙적으로 본 조사 내용을 검색하지 않습니다.
5. `output_key="research_plan"`은 에이전트의 계획 결과를 세션 상태의 `research_plan`이라는 이름으로 저장합니다.
6. 계획이 화면에 전달되면 프로그램은 대화를 계속 받을 준비가 됩니다. 사용자가 계획을 고치라고 하면 `interactive_planner_agent`가 `plan_generator`를 다시 호출해 상태의 계획을 다듬습니다.

`instruction` 안의 `{research_plan}` 같은 표시는 ADK 세션 상태에서 값을 끼워 넣는 템플릿입니다. 따라서 `output_key` 이름과 다음 에이전트가 읽는 상태 키가 서로 같아야 데이터가 이어집니다.

### 사용자가 승인한 뒤: `research_pipeline`

명시적 승인 문장을 받으면 `interactive_planner_agent`가 `research_pipeline`으로 작업을 넘깁니다. 이것은 `SequentialAgent`라서 목록에 적힌 하위 에이전트를 순서대로 실행합니다.

1. **`section_planner`**: 주제와 `research_plan`을 바탕으로 최종 보고서의 4~6개 섹션 개요를 만듭니다. `output_key="report_sections"`에 결과를 저장합니다.
2. **`section_researcher`**: 조사 계획의 각 항목에 대해 검색어를 만들고 `google_search` 도구를 사용해 정보를 모읍니다. 생각/계획 설정은 `BuiltInPlanner`와 `ThinkingConfig`가 담당합니다. 결과는 `output_key="section_research_findings"`에 들어갑니다.
3. **출처 수집 콜백**: `after_agent_callback=collect_research_sources_callback`가 조사 에이전트가 끝난 직후 실행됩니다. 검색 결과의 grounding 자료에서 URL과 근거가 된 문장들을 세션 상태에 모읍니다.
4. **평가와 필요 시 추가 검색**: `LoopAgent(name="iterative_refinement_loop")`는 평가, 종료 검사, 보완 검색 단계를 반복합니다. 반복 횟수는 `config.max_search_iterations`가 제한합니다.
5. **`report_composer`**: 조사 계획, `section_research_findings`, `sources`, `report_sections`를 사용해 구조화된 최종 보고서를 만듭니다.
6. **인용 변환 콜백**: 모델이 작성한 임시 `<cite source="src-1" />` 태그를 실제 Markdown 링크로 바꾸고 `final_report_with_citations` 상태 키에 결과를 저장합니다.

### 평가 루프가 멈추거나 계속되는 기준

- `research_evaluator`는 `section_research_findings`를 비판적으로 평가합니다. `output_schema=Feedback` 때문에 `research_evaluation`에는 예상한 JSON 구조가 저장됩니다.
- `EscalationChecker(BaseAgent)`는 직접 Gemini를 부르는 에이전트가 아니라, 세션 상태를 확인하는 작은 Python 에이전트입니다.
- `_run_async_impl(self, ctx)`는 ADK가 이 커스텀 에이전트를 실행할 때 호출하는 비동기 메서드입니다. `ctx.session.state.get("research_evaluation")`에서 평가 결과를 꺼냅니다.
- 평가의 `grade`가 `pass`면 `EventActions(escalate=True)` 이벤트를 내보내 LoopAgent에게 반복 종료를 알립니다.
- `fail`이면 일반 `Event`만 내보내고 다음 `enhanced_search_executor`가 실행됩니다. 이 에이전트는 `follow_up_queries`로 다시 검색하고 더 나은 결과를 같은 `section_research_findings` 키에 저장합니다.
- 한도까지 반복한 뒤에는 순차 파이프라인이 다음 단계인 `report_composer`로 진행합니다.

## 5. 검색 결과가 인용 링크가 되는 과정

### `collect_research_sources_callback(callback_context)`

이 함수는 조사 이벤트에서 출처 정보를 추출합니다.

- `callback_context`는 현재 실행과 세션 상태에 접근할 수 있게 ADK가 전달합니다.
- `session.events`에는 지금까지 실행된 에이전트 이벤트가 있습니다.
- `grounding_chunks`는 검색으로 연결된 웹 문서(URL, 제목, 도메인)이고, `grounding_supports`는 답변 문장과 출처 청크의 연결 정보입니다.
- `url_to_short_id`는 같은 URL에 같은 짧은 ID를 재사용하도록 만드는 사전입니다. 예: URL → `src-1`.
- `sources`는 `src-1` → 제목, URL, 도메인, 뒷받침하는 문장 목록을 저장합니다.
- 결과를 `callback_context.state`에 다시 기록하면 다음 평가·작성 에이전트가 같은 세션에서 사용할 수 있습니다.

### `citation_replacement_callback(callback_context)`

보고서 작성 모델은 출처를 `<cite source="src-1" />`처럼 표시합니다. 이 함수는 `re.sub(...)` 정규식으로 각 태그를 찾아 `sources` 사전에서 URL과 제목을 가져와 `[제목](URL)` 형태의 Markdown 링크로 바꿉니다. 출처 ID가 없으면 잘못된 태그를 제거하고 로그 경고를 남깁니다. 마지막으로 `final_report_with_citations`에 저장하고 화면으로 전달할 `Content` 객체를 반환합니다.

## 6. 브라우저 요청이 백엔드로 가고 결과가 돌아오는 길

프런트엔드는 이 저장소의 `frontend` 폴더에 있습니다. 사용자는 `npm --prefix frontend run dev`로 Vite 개발 서버를 시작합니다.

1. 브라우저가 `http://localhost:5173` 화면을 엽니다. `frontend/src/App.tsx`의 `App()` 컴포넌트가 앱 상태를 관리합니다.
2. `checkBackendHealth()`가 `/api/docs`를 요청합니다. 백엔드가 준비될 때까지 `BACKEND_HEALTH_CHECK_MAX_ATTEMPTS`(60회)와 `BACKEND_HEALTH_CHECK_INTERVAL_MS`(2초) 간격으로 확인합니다.
3. 주제를 입력하면 화면의 입력 컴포넌트가 `handleSubmit(query)`를 부릅니다.
4. `createSession()`이 새 `uuidv4()` 세션 ID를 만들고 ADK의 세션 생성 API로 보냅니다. 응답의 `userId`, `id`, `appName`을 React 상태에 저장합니다.
5. `handleSubmit()`이 `/api/run_sse`에 사용자 텍스트와 세션 정보를 POST합니다. 새 대화가 아니면 기존 `userId`, `sessionId`, `appName`을 재사용합니다.
6. `frontend/vite.config.ts`의 `server.proxy`가 `/api`로 시작하는 요청을 `http://127.0.0.1:8000`으로 넘기면서 `/api` 접두사를 제거합니다. 예를 들어 브라우저의 `/api/run_sse`는 백엔드의 `/run_sse`가 됩니다.
7. ADK는 `app`이라는 앱 세션에서 `root_agent`를 실행합니다. 에이전트가 만든 진행 이벤트를 서버 응답 스트림으로 보냅니다.
8. `App.tsx`의 `handleSubmit()`이 `response.body.getReader()`로 응답을 조금씩 읽고 `data:` 줄을 구분합니다. 빈 줄은 SSE 이벤트 하나의 끝을 뜻합니다.
9. `processSseEventData()`가 이벤트 JSON을 `extractDataFromSSE()`로 해석합니다. 에이전트 이름, 텍스트, 도구 호출/응답, 출처 수, 최종 보고서를 React 상태에 반영합니다.
10. `ChatMessagesView`와 `ActivityTimeline`이 진행 과정을 보여주고 최종 보고서와 출처 링크를 화면에 렌더링합니다.

## 7. 주요 이름 빠르게 찾기

| 이름 | 어디서 | 쉬운 설명 |
|---|---|---|
| `root_agent` | `app/agent.py` | ADK가 처음 실행하는 최상위 에이전트 |
| `interactive_planner_agent` | `app/agent.py` | 사용자와 계획을 만들고 승인 후 조사에 넘기는 에이전트 |
| `plan_generator` | `app/agent.py` | 계획 초안을 만들고 사용자 의견에 따라 고치는 하위 에이전트 |
| `research_pipeline` | `app/agent.py` | 승인된 조사를 순서대로 실행하는 `SequentialAgent` |
| `research_plan` | ADK 세션 상태 | 사용자가 검토하고 승인할 조사 계획 |
| `report_sections` | ADK 세션 상태 | 최종 보고서의 목차/섹션 개요 |
| `section_research_findings` | ADK 세션 상태 | 검색으로 모은 본문 조사 결과 |
| `research_evaluation` | ADK 세션 상태 | 조사 품질 평가 결과 (`pass`/`fail`) |
| `sources` | ADK 세션 상태 | `src-1` 같은 ID와 실제 웹 출처의 대응 정보 |
| `final_report_with_citations` | ADK 세션 상태 | 링크 인용으로 바뀐 최종 보고서 |
| `CallbackContext` | `app/agent.py` 콜백 | ADK의 콜백에서 세션 상태와 실행 정보를 읽는 객체 |
| `InvocationContext` | `app/agent.py` 커스텀 에이전트 | 현재 에이전트 실행과 세션 상태를 읽는 객체 |
| `Event` / `EventActions` | `app/agent.py` | 에이전트가 실행 결과나 반복 종료 신호를 ADK에 돌려주는 자료 |
| `app` (`App`) | `app/agent.py` | 에이전트들을 묶어 ADK 서버에 제공하는 앱 객체 |
| `handleSubmit` | `frontend/src/App.tsx` | 입력을 세션에 보내고 스트림 응답을 읽는 화면 함수 |
| `vite.config.ts`의 proxy | `frontend/vite.config.ts` | 브라우저 API 요청을 백엔드 포트로 전달하는 개발용 연결 |

## 8. 초보자가 기억하면 좋은 구분

- **백엔드 초기화와 조사 실행은 다릅니다.** 서버 시작 때는 인증과 에이전트 구성을 준비합니다. 모델 호출과 웹 검색은 사용자가 메시지를 보내야 발생합니다.
- **프로젝트 ID와 인증은 서로 다릅니다.** `GOOGLE_CLOUD_PROJECT`는 요청을 청구/처리할 프로젝트를 가리키고, ADC는 실제 요청자의 계정을 증명합니다.
- **에이전트 변수는 대부분 실행 계획표입니다.** `LlmAgent(...)` 선언은 역할과 도구를 구성하고, ADK가 실제 요청을 받았을 때 모델을 호출합니다.
- **상태 키는 에이전트 사이의 전달 통로입니다.** `output_key="section_research_findings"`로 쓴 값은 다른 에이전트의 지침에서 `{section_research_findings}`로 읽습니다.
- **`async`와 `await`는 기다리는 작업을 표현합니다.** 모델·웹 요청은 시간이 걸리므로 ADK는 비동기 메서드에서 응답을 기다리는 동안 다른 요청을 처리할 수 있습니다.
- **SSE는 한 번의 응답을 작은 이벤트 여러 개로 보내는 방식입니다.** 그래서 화면은 최종 결과가 완성되기 전에도 현재 어떤 에이전트가 일하는지 보여줄 수 있습니다.

## 9. 코드가 시작되지 않거나 모델 호출이 실패할 때

1. PowerShell의 현재 폴더가 `C:\project\adk-recipes\core\python\deep-search`인지 확인합니다.
2. `app/.env`의 `MODEL_NAME`이 프로젝트에서 호출 가능한 모델 이름인지 확인합니다. 현재 이 프로젝트에서 직접 호출 성공을 확인한 모델은 `gemini-3.5-flash-lite`입니다.
3. `GOOGLE_CLOUD_PROJECT`와 `GOOGLE_CLOUD_LOCATION`이 올바른지 확인합니다.
4. `gcloud auth application-default login`으로 로컬 ADC 로그인을 준비했는지 확인합니다. Chrome 로그인만으로는 로컬 Python 프로그램의 ADC가 만들어지지 않습니다.
5. Google Cloud에서 Agent Platform/Vertex AI API가 켜져 있고, ADC 계정이 해당 프로젝트에서 모델을 사용할 수 있는지 확인합니다.
6. 서버를 바꾼 뒤에는 백엔드 프로세스를 종료하고 다시 시작합니다. React 프런트엔드는 소스 변경이 없으면 재시작할 필요가 없습니다.

이 레시피는 로컬 ADK API 서버에서 외부 Google Cloud Vertex AI 모델과 Google 검색 도구를 호출합니다. 조사 에이전트나 모델을 Google Cloud에 배포하는 절차는 여기 포함되어 있지 않습니다.
