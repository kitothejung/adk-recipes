# Deep Search — ADK Workflow

Google ADK 그래프 API를 사용한 CLI 기반 조사 에이전트입니다. 기존 deep-search는 그대로 두고 별도 구현으로 추가했습니다.

계획 담당 LlmAgent가 조사 계획을 제안하고, 사용자가 명시적으로 승인한 뒤에만 연구 그래프를 시작합니다. 그래프는 목차 작성, 웹 조사, 품질 평가, 필요 시 제한된 보완 검색, 인용 보고서 작성을 수행합니다.

## 실행

필요 항목: Python 3.11 또는 3.12, uv, Google Cloud CLI, Vertex AI를 켠 Google Cloud 프로젝트.

~~~
uv sync
Copy-Item app/.env.example app/.env
# app/.env에서 GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION, MODEL_NAME 설정
gcloud auth application-default login
uv run adk run app --in_memory
~~~

CLI에 조사 주제를 입력하고, 제안된 계획을 검토한 뒤 명시적으로 승인하면 조사가 시작됩니다. 종료하려면 exit를 입력합니다.

## 그래프 흐름

~~~mermaid
flowchart TD
  U["사용자 조사 주제"] --> P["interactive_planner_agent · LlmAgent<br/>app/agent.py:481<br/>계획 도구: plan_generator · app/agent.py:206"]
  P -->|계획 수정| P
  P -->|"명시적 승인 · Workflow 도구 호출"| S["research_pipeline · Workflow<br/>app/agent.py:458"]
  S --> I["prepare_research() · 계획 입력 및 상태 초기화<br/>app/agent.py:422"]
  I --> O["section_planner · LlmAgent<br/>app/agent.py:248"]
  O --> R["section_researcher · LlmAgent + google_search<br/>app/agent.py:271<br/>grounding 출처 수집: app/agent.py:89"]
  R --> E["research_evaluator · LlmAgent<br/>app/agent.py:325 · 결과 구조 Feedback: app/agent.py:57"]
  E --> Q["route_after_evaluation() · Event 라우팅<br/>app/agent.py:430 · 횟수 판정: app/agent.py:412"]
  Q -->|보완 검색| F["enhanced_search_executor · LlmAgent<br/>app/agent.py:355"]
  F --> E
  Q -->|"pass 또는 반복 상한"| C["report_composer · LlmAgent<br/>app/agent.py:378<br/>인용 변환: app/agent.py:155"]
  C --> D["최종 보고서"]
~~~

ADK와 LangGraph의 공통 업무 흐름 및 주요 호출 비교는 ../deep-search-design.md를 참고하세요.

## 설정과 테스트

app/.env에서 Vertex AI 프로젝트, 리전, 모델을 설정합니다. MAX_SEARCH_ITERATIONS는 추가 조사 횟수이며 0이면 최초 조사 후 보고서를 작성합니다.

~~~
uv run pytest -q
~~~

테스트는 모듈 로드, 그래프 구성, pass/fail 분기, 반복 상한을 확인합니다. Vertex AI와 Google Search grounding을 사용하는 ADK CLI 실행도 확인했습니다.
