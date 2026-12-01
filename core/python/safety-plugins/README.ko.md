# ADK Safety Plugins 한국어 안내

> 이 문서는 [`README.md`](README.md)의 내용을 한국어로 풀어 설명하고, 초보자를 위한 동작 흐름과 금융 데이터 업무에 적용할 때의 고려사항을 덧붙인 안내서입니다. 원본 레시피는 교육·출발점용 예제이며, 운영 환경에 바로 적용할 완성된 보안 제품은 아닙니다.

## 한눈에 보기

이 레시피는 Google ADK의 **Plugin** 기능을 이용해 에이전트 실행 전반에 공통 안전 검사를 붙이는 방법을 보여줍니다. 에이전트마다 같은 검사를 반복해 작성하는 대신, `Runner`에 플러그인을 등록하면 그 Runner로 실행되는 에이전트와 하위 에이전트의 요청 흐름에 검사 훅을 적용할 수 있습니다.

예제에는 두 가지 검사 방식이 있습니다.

- **Gemini as a Judge (`LlmAsAJudge`)**: 별도의 Gemini 에이전트가 입력이나 도구 결과를 SAFE/UNSAFE로 판정합니다.
- **Model Armor (`ModelArmorSafetyFilterPlugin`)**: Google Cloud Model Armor API에 내용을 보내 구성된 템플릿 정책으로 검사합니다.

## 전체 동작 흐름

```mermaid
flowchart TD
    U[사용자 메시지] --> H1{Safety Plugin<br/>on_user_message}
    H1 -->|안전| A[ADK Runner가 에이전트 실행]
    H1 -->|위험| B[메시지를 제거하고 정해진 차단 응답]
    A --> M[에이전트가 모델에 요청]
    M --> T{도구 호출이 필요한가?}
    T -->|아니오| H4{after_model 검사 설정 여부}
    T -->|예| H2{before_tool 검사 설정 여부}
    H2 -->|위험| C[도구 호출 차단 및 오류 반환]
    H2 -->|통과 또는 검사 생략| TOOL[도구 실행]
    TOOL --> H3{after_tool 검사 설정 여부}
    H3 -->|위험| D[도구 결과를 차단하고 오류 반환]
    H3 -->|통과 또는 검사 생략| M
    H4 -->|설정됨·위험| E[모델 응답을 정해진 문구로 교체]
    H4 -->|안전 또는 검사 생략| R[응답 반환]
    E --> R
```

`before_tool`이나 `after_model` 검사는 플러그인 구현이 지원하더라도 설정에서 활성화해야 실행됩니다. 기본 `LlmAsAJudge` 설정은 사용자 메시지와 도구 출력을 검사합니다. Model Armor 예제는 사용자 프롬프트, 도구 출력, 모델 응답에 대한 훅을 구현합니다.

## 왜 여러 지점에서 검사하나요?

안전 문제는 사용자 입력에서만 생기지 않습니다. 악의적인 프롬프트, 도구가 읽어 온 문서 속 지시문, 예상하지 못한 도구 인자나 결과, 민감한 모델 응답에서도 발생할 수 있습니다. 그래서 예제는 실행 흐름의 여러 지점에서 내용을 검사하고, 위험 판정 시 해당 내용을 제거하거나 도구 호출·결과를 차단합니다.

특히 **세션 오염(session poisoning)** 방지도 고려합니다. 위험하다고 판정된 원문을 단순히 모델에게 보여 준 뒤 응답만 가리는 것이 아니라, 안전하지 않은 사용자 메시지를 대체하고 Runner 실행을 중단하는 구조를 사용합니다. 세션에 악성 지시문이 남아 후속 대화를 오염시키는 위험을 줄이기 위한 패턴입니다.

## 두 플러그인 비교

| 구분 | Gemini as a Judge | Model Armor |
|---|---|---|
| 판정 주체 | 별도 LLM 에이전트 | Google Cloud Model Armor API |
| 정책 구성 | 판정 에이전트의 지침과 결과 파서 | GCP 프로젝트의 Model Armor 템플릿 |
| 검사 지점 | 사용자 메시지·도구 호출·도구 출력·모델 응답 중 선택 | 예제에서는 사용자 프롬프트·도구 출력·모델 응답 훅 구현 |
| 위험 판정 시 | 메시지 대체, 도구 차단, 도구 결과 차단, 모델 응답 대체 | 사용자 입력이나 출력 흐름을 수정하고 정해진 차단 응답 반환 |
| 조정 방법 | 판정 에이전트, 실행 훅, 파서 교체 | 프로젝트·리전·템플릿 ID 및 템플릿 정책 구성 |

## 코드에서 찾아볼 곳

- `safety_plugins/main.py`: 명령행 옵션에 따라 플러그인을 만들고 `InMemoryRunner(..., plugins=plugins)`에 등록합니다. 플러그인 연결의 시작점입니다.
- `safety_plugins/plugins/agent_as_a_judge.py`: `LlmAsAJudge`, 검사 훅, 기본 검사 대상(`USER_MESSAGE`, `TOOL_OUTPUT`), 위험 판정 처리 로직을 확인합니다.
- `safety_plugins/plugins/model_armor.py`: Model Armor 클라이언트와 사용자 입력·도구 출력·모델 응답 검사 구현을 확인합니다.
- `safety_plugins/agent.py`: 루트 에이전트와 하위 에이전트, 각 에이전트가 사용할 도구를 확인합니다.
- `safety_plugins/tools.py`: 안전·위험 동작을 시연하기 위해 준비한 도구 예제를 확인합니다.
- `safety_plugins/prompts.py`: 에이전트와 판정 에이전트의 지침을 확인합니다.

## 설치와 실행

### 필요한 것

- Python 3.12 이상
- `uv`
- Google Cloud 프로젝트와 Google Cloud CLI
- Model Armor 플러그인을 사용할 경우 Model Armor 템플릿

### 의존성 설치

저장소 루트에서 레시피 폴더로 이동한 다음 실행합니다.

```powershell
cd C:\project\adk-recipes\core\python\safety-plugins
uv sync
```

### Google Cloud 설정

`.env.example`을 참고해 환경 변수를 설정합니다.

```text
GOOGLE_GENAI_USE_VERTEXAI=1
GOOGLE_CLOUD_PROJECT=<Google Cloud 프로젝트 ID>
GOOGLE_CLOUD_LOCATION=us-central1
MODEL_ARMOR_TEMPLATE_ID=<Model Armor 템플릿 ID>  # Model Armor 사용 시 필요
```

그 뒤 Google Cloud의 사용자 인증 정보를 설정합니다.

```powershell
gcloud auth application-default login
gcloud auth application-default set-quota-project <Google Cloud 프로젝트 ID>
```

코드는 `python-dotenv`로 `.env`를 읽고 Application Default Credentials(ADC)를 활용합니다. 기본 GCP 프로젝트를 자동으로 찾지 못하거나 다른 프로젝트를 쓸 때 `GOOGLE_CLOUD_PROJECT`를 명시합니다.

### ADK 표준 실행

```powershell
uv run adk run safety_plugins
```

브라우저 UI로 실행하려면:

```powershell
uv run adk web
```

시작된 페이지에서 `safety_plugins` 에이전트를 선택합니다.

### 플러그인별 동작 확인

```powershell
# Gemini를 판정자로 사용
uv run python -m safety_plugins.main --plugin llm_judge

# Model Armor 사용
uv run python -m safety_plugins.main --plugin model_armor

# 안전 플러그인 없이 기준 동작 확인
uv run python -m safety_plugins.main
```

세션을 끝내려면 입력 프롬프트에서 `exit`를 입력합니다. `tools.py`의 도구 결과를 바꿔 필터가 어떻게 동작하는지 실험할 수도 있습니다.

### 테스트

```powershell
uv sync --group dev
uv run pytest tests
```

## 설정을 바꾸는 방법

- **판정 에이전트 변경**: `LlmAsAJudge(judge_agent=...)`에 다른 `LlmAgent`를 전달합니다.
- **검사 지점 선택**: `judge_on`에 `user_message`, `before_tool_call`, `tool_output`, `model_output` 중 검사할 지점을 지정합니다.
- **판정 결과 파싱 변경**: `analysis_parser`를 전달해 판정 에이전트의 응답을 안전/위험으로 해석하는 규칙을 바꿉니다.
- **Model Armor 정책 변경**: 다른 템플릿을 만들고 프로젝트·리전·템플릿 ID를 지정합니다.

## 금융 데이터 시스템에 적용할 때

SAP FI 실적 조회에 이 패턴을 적용한다면, Safety Plugin은 **프롬프트 인젝션이나 부적절한 입력·도구 결과·응답을 검사하는 보조 방어층**으로 둘 수 있습니다. 그러나 이것만으로 사용자의 FI 데이터 조회 권한을 결정해서는 안 됩니다.

별도로 API 서버에서 SSO 사용자와 역할을 확인하고, 에이전트에는 제한된 FI 조회 도구만 제공해야 합니다. 조회 서비스와 데이터베이스에서 회사코드·조직 등 권한을 다시 검증하고, DB가 지원한다면 RLS(Row-Level Security) 같은 DB 측 통제를 적용합니다. 모델에게 DB 자격 증명이나 자유 SQL 실행 권한을 주지 말고, 필요한 기간과 허용된 필터를 받는 읽기 전용 집계 API를 제공하는 방식이 안전합니다.

또한 실제로 외부 안전 판정 서비스에 어떤 정보가 전달되는지 확인해야 합니다. 이 예제에서는 검사 대상 메시지·도구 결과 등을 판정 에이전트 또는 Model Armor 서비스에 전송합니다. FI 원문·개인정보가 검사 서비스로 불필요하게 넘어가지 않도록 마스킹·최소화하고, 해당 서비스의 계약·보존·지역 조건과 로그 정책을 보안 담당자와 확인하세요.

## 한계와 운영 전 확인사항

이 레시피의 README는 예제를 **설명 및 출발점**으로 제공합니다. 레시피 자체도 운영용으로 완성된 제품이 아니며, 충분한 운영 검증·오류 처리·보안 강화·확장성·성능·종합 로깅이 포함되어 있다고 보장하지 않습니다. Safety Plugin은 위험을 줄이는 한 계층일 뿐, 악성 입력이나 정보 유출을 완벽히 막는다고 보장할 수 없습니다.

운영 전에 최소한 다음을 별도로 설계·검증해야 합니다.

- 애플리케이션 및 데이터베이스의 인증·인가와 최소 권한
- 회사코드·조직 단위 데이터 격리 및 DB 정책(RLS 등)
- 도구 입력 스키마 검증과 허용 쿼리 통제
- FI 데이터와 개인정보의 검사 전 마스킹·최소화
- 장애 시 기본 차단 여부, 타임아웃과 재시도 정책
- 감사 로그의 마스킹·접근 통제·보존 기간
- Gemini 및 안전 판정 서비스의 계약, 데이터 처리·보존·지역 조건
- 프롬프트 인젝션, 권한 우회, 세션 오염을 포함한 보안 평가

---

원본 레시피: [`README.md`](README.md) · 주요 구현: [`safety_plugins/plugins/`](safety_plugins/plugins/)
