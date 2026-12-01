# Deep Search — LangGraph Only (Windows)

LangGraph로만 구성한 Windows CMD/PowerShell용 조사 CLI입니다. LLM은 Ollama에서 **CPU 전용**으로 로컬 실행하고, 웹 검색만 Tavily 인터넷 API를 사용합니다. Vertex AI, Google Cloud CLI, 프론트엔드는 필요하지 않습니다.

## 준비

1. [Ollama for Windows](https://ollama.com/download/windows)를 설치합니다. Ollama는 Windows에서 로컬 API 서버를 실행합니다.
2. CMD에서 비추론형 Qwen3 4B Instruct 모델을 내려받습니다. CPU에서 불필요하게 긴 thinking 출력을 생성하지 않는 모델 변형입니다.
3. Tavily 계정을 만들고 검색 API 키를 준비합니다. 웹 검색은 외부 API를 사용하므로 인터넷 연결과 키가 필요합니다.

~~~cmd
ollama pull qwen3:4b-instruct
~~~

Ollama는 실행 시 GPU 사용을 끄도록 설정되어 있어 모델 추론은 CPU에서 진행됩니다. Qwen3 4B 모델은 내려받을 때 약 2.5GB가 필요합니다. 속도는 CPU와 메모리에 따라 달라집니다.

## 설치 및 검색 실행

저장소 루트에서:

~~~cmd
cd /d C:\project\adk-recipes\core\python\deep-search-langgraph-only
uv sync
copy app\.env.example app\.env
notepad app\.env
~~~

`app/.env`에 Tavily 키를 입력합니다. Ollama 모델과 주소는 기본값 그대로 사용할 수 있습니다.

~~~dotenv
OLLAMA_MODEL=qwen3:4b-instruct
OLLAMA_BASE_URL=http://localhost:11434
TAVILY_API_KEY=발급받은_Tavily_API_키
MAX_SEARCH_ITERATIONS=2
CHECKPOINT_DB=deep_search.sqlite
~~~

CMD에서 검색어를 명령 뒤에 입력해 실행합니다.

~~~cmd
uv run python -m app.cli "갤럭시 폴드와 아이폰 폴드의 최근 1개월 선호도 조사"
~~~

제안된 조사 계획이 나오면 `approve`를 입력합니다. 수정 의견을 입력하면 계획을 다시 만듭니다. 검색 결과와 출처를 바탕으로 로컬 모델이 보고서를 씁니다. 중단된 승인 단계는 출력된 thread ID를 SQLite 체크포인트에 보관하며, 다음 실행에서 `uv run python -m app.cli resume`으로 이어갈 수 있습니다.

검색어를 인자로 주지 않으면 CLI가 직접 물어봅니다.

~~~cmd
uv run python -m app.cli
~~~

## VS Code 디버깅

이 폴더를 VS Code에서 엽니다. `.vscode/launch.json`에서 `Deep Search LangGraph Only (CPU + Tavily)`를 고르고 F5를 누르면 검색 주제를 입력하는 창이 뜹니다. 계획 승인과 수정 입력은 통합 터미널에서 합니다.

## 흐름 및 코드 위치

```mermaid
flowchart TD
  U["CMD 검색어 · app/cli.py:16"] --> P["draft_plan() · CPU Ollama<br/>app/graph.py:146"]
  P --> A["request_approval() · interrupt / SQLite<br/>app/graph.py:169"]
  A -->|수정| P
  A -->|승인| O["create_outline() · CPU Ollama<br/>app/graph.py:196"]
  O --> R["research() · Tavily 검색 + CPU 요약<br/>app/graph.py:208"]
  R --> E["evaluate() · CPU Ollama<br/>app/graph.py:248"]
  E --> Q{"통과 또는 재시도 상한?"}
  Q -->|보완 검색| F["refine() · Tavily + CPU 요약<br/>app/graph.py:285"]
  F --> E
  Q -->|완료| C["compose_report() · CPU Ollama<br/>app/graph.py:313"]
  C --> D["CMD 보고서 출력 · app/cli.py:82"]
```

`build_graph()`는 [app/graph.py:343](app/graph.py#L343), 검색·출처 수집은 [app/graph.py:87](app/graph.py#L87), CLI 진입은 [app/cli.py:16](app/cli.py#L16)입니다.

## 테스트

외부 API를 호출하지 않는 로컬 테스트:

~~~cmd
uv run pytest -q
~~~

## 구성 요소

- [Ollama Windows 설치](https://ollama.com/download/windows)
- [LangChain ChatOllama](https://docs.langchain.com/oss/python/integrations/chat/ollama)
- [Tavily Search API](https://docs.tavily.com/documentation/api-reference/endpoint/search)
