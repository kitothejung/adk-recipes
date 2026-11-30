# Deep Search — LangGraph

LangGraph `StateGraph`로 구현한 CLI 전용 조사 에이전트입니다. 기존 `deep-search`와 ADK 구현은 유지하고, 이 디렉터리에서 독립적으로 실행합니다.

계획 생성 후 `interrupt()`로 CLI 입력을 기다립니다. 사용자가 승인하면 Vertex AI Gemini의 Google Search grounding으로 조사하고, 평가와 제한된 보완 검색을 거쳐 출처 링크가 포함된 보고서를 작성합니다. SQLite 체크포인터를 사용하므로 출력되는 thread ID로 중단된 계획을 재개할 수 있습니다.

## 실행

Python 3.11 또는 3.12, `uv`, Google Cloud CLI, Vertex AI 권한이 필요합니다.

~~~powershell
uv sync
Copy-Item app/.env.example app/.env
# app/.env에서 프로젝트와 사용 가능한 Gemini 모델 설정
gcloud auth application-default login
uv run python -m app.cli "갤럭시 폴드와 아이폰 폴드의 최근 1개월 선호도 조사"
~~~

CMD/PowerShell 명령 끝의 따옴표 안에 실제 검색 주제를 입력하면 됩니다. 실행 후 제안된 계획이 표시되면 `approve`를 입력해 검색을 시작하거나 수정 의견을 입력합니다. 주제를 명령에 넣지 않고 `uv run python -m app.cli`만 실행하면 프로그램이 주제를 물어봅니다. 저장된 실행을 재개하려면 `uv run python -m app.cli resume`을 실행하고 thread ID를 입력합니다. 종료해도 SQLite 체크포인트는 보존됩니다.

VS Code에서는 저장소 폴더를 열고 **Run and Debug**에서 `Deep Search: LangGraph CLI`를 선택해 F5를 누르면 됩니다. 검색 주제를 입력하는 창이 뜨고, 이후 승인·수정 입력은 통합 터미널에서 진행됩니다.

## 그래프 흐름

~~~mermaid
flowchart TD
  U["CLI에서 조사 주제 입력 · app/cli.py:16"] --> P["draft_plan() · Gemini로 계획 생성<br/>app/graph.py:127"]
  P --> A["request_approval() · interrupt() 승인 대기<br/>app/graph.py:150"]
  A -->|수정 의견| P
  A -->|승인| O["create_outline() · 보고서 목차 작성<br/>app/graph.py:177"]
  O --> R["research() · Gemini + Google Search grounding<br/>app/graph.py:189"]
  R --> E["evaluate() · 조사 품질 평가<br/>app/graph.py:216"]
  E --> Q{"통과 또는 재시도 상한?"}
  Q -->|아니오| F["refine() · 보완 검색 및 횟수 증가<br/>app/graph.py:252"]
  F --> E
  Q -->|예| C["compose_report() · 출처 링크 보고서<br/>app/graph.py:276"]
  C --> D["CLI 최종 보고서 출력 · app/cli.py:79"]
~~~

그래프 노드와 엣지를 연결하는 `build_graph()`는 [app/graph.py:303](app/graph.py#L303), 공유 상태 `ResearchState`는 [app/graph.py:23](app/graph.py#L23), 분기 조건 `_route_label()`은 [app/graph.py:337](app/graph.py#L337)입니다. CLI 시작과 승인 재개는 [app/cli.py:16](app/cli.py#L16), 최종 보고서 출력은 [app/cli.py:79](app/cli.py#L79)에서 처리합니다.

## 설정 및 테스트

`MODEL_NAME`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `MAX_SEARCH_ITERATIONS`, `CHECKPOINT_DB`를 `app/.env`에서 설정할 수 있습니다. 반복 횟수 0은 최초 조사 후 바로 보고서를 작성합니다.

~~~powershell
uv run pytest -q
~~~

테스트는 모델 네트워크 호출 없이 그래프 구성과 평가 라우팅을 확인합니다. ADK와 LangGraph의 공통 흐름 및 함수 호출 비교는 [설계 문서](../deep-search-design.md)를 참고하세요.
