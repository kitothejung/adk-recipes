# Deep Search Agent Development Kit (ADK) 빠른 시작

**Deep Search Agent Development Kit (ADK) 빠른 시작**은 Gemini로 웹 조사 에이전트를 만드는 예제입니다. ADK로 여러 에이전트의 작업 순서를 정하고, 사용자가 조사 계획을 확인하고 승인하는 단계를 넣는 방법을 보여줍니다.

<table>
  <thead>
    <tr>
      <th colspan="2">주요 기능</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>🏗️</td>
      <td><strong>프런트엔드와 백엔드를 함께 제공:</strong> React 화면과 ADK 기반 FastAPI 서버가 들어 있습니다. <a href="https://cloud.google.com/run">Google Cloud Run</a>이나 <a href="https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/runtime">Agent Runtime</a>에 배포할 수 있습니다.</td>
    </tr>
    <tr>
      <td>🧠</td>
      <td><strong>여러 단계로 조사:</strong> Gemini가 조사 계획을 만들고, 찾은 자료에 빠진 내용이 있는지 살핀 뒤 종합 보고서를 작성합니다.</td>
    </tr>
    <tr>
      <td>🔄</td>
      <td><strong>사용자 승인과 반복 조사:</strong> 사용자가 계획을 승인한 뒤 검색과 결과 보완을 반복합니다. 충분한 자료가 모이면 조사를 마칩니다.</td>
    </tr>
  </tbody>
</table>

에이전트가 동작하는 모습입니다:

<img src="https://github.com/GoogleCloudPlatform/agent-starter-pack/blob/main/docs/images/adk_gemini_fullstack.gif?raw=true" width="80%" alt="Gemini Fullstack ADK Preview">

프런트엔드는 [Gemini FullStack LangGraph Quickstart](https://github.com/google-gemini/gemini-fullstack-langgraph-quickstart)의 아이디어를 참고해 만들었습니다.

## 설치 및 실행 준비

### 필요한 프로그램

-   Python 3.10+
-   [Node.js](https://nodejs.org/)
-   패키지 관리 도구 [uv](https://github.com/astral-sh/uv)
    ```bash
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```
-   [Google Cloud SDK](https://cloud.google.com/sdk/docs/install)와 **Vertex AI API를 켠 Google Cloud 프로젝트**

## Google Agents CLI로 프로젝트 만들기 (권장)

[Google Agents CLI](https://github.com/google/agents-cli)를 사용하면 이 예제로 새 프로젝트를 만들고 배포할 곳([Agent Runtime](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/runtime) 또는 [Cloud Run](https://cloud.google.com/run))을 선택할 수 있습니다. 배포 자동화 기능도 함께 설정할 수 있습니다.

**CLI 설치** (최초 한 번):

```bash
uvx google-agents-cli setup
```

**이 예제로 프로젝트 만들기** (`my-deep-search-agent`를 원하는 프로젝트 이름으로 바꾸세요):

```bash
agents-cli create my-deep-search-agent -a https://github.com/google/adk-recipes/tree/main/core/python/deep-search
```

Google Agents CLI가 배포 방법을 선택하고 Google Cloud 프로젝트를 설정하도록 안내합니다.

새로 만든 프로젝트 폴더(예: `my-deep-search-agent`)에서 필요한 패키지를 설치하고 서버를 실행합니다:

```bash
cd my-deep-search-agent && make install && make dev
```

이제 `http://localhost:5173`에서 에이전트를 사용할 수 있습니다.

---

<details>
<summary>다른 방법: 이 레시피 저장소에서 직접 실행하기</summary>

### Google Cloud Vertex AI

Google Cloud 프로젝트에서 **Vertex AI API**를 사용 설정합니다. 아래 명령의 프로젝트 ID는 현재 설정값이며, PowerShell을 어느 폴더에서 열었든 `cd`로 저장소 폴더에 먼저 이동합니다.

#### 1단계: 저장소 복제
저장소를 복제한 다음 프로젝트 폴더로 이동합니다.

```bash
git clone https://github.com/google/adk-recipes.git
cd adk-recipes/core/python/deep-search
```

#### 2단계: 환경 변수 설정
`app` 폴더에 `.env` 파일을 만들고 Vertex AI 프로젝트 설정을 넣습니다. 예시는 `.env.example`에서 확인할 수 있습니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
Copy-Item app/.env.example app/.env
notepad app/.env
```

`app/.env`에는 프로젝트 ID `project-29f713e7-8db0-4fdd-a41`와 리전 `global`을 입력합니다. 이 프로젝트는 Vertex AI를 사용하므로 `GOOGLE_API_KEY`를 설정하지 않습니다.

Google Cloud CLI를 설치한 다음 PowerShell에서 Google 계정으로 로그인하고 ADC 인증을 준비합니다.

```powershell
cd C:\project\adk-recipes\core\python\deep-search
gcloud auth login
gcloud auth application-default login
gcloud config set project project-29f713e7-8db0-4fdd-a41
gcloud auth application-default set-quota-project project-29f713e7-8db0-4fdd-a41
```

프로젝트 ID는 명령에 직접 지정되어 있습니다. Google Cloud Console에서 결제를 연결하고 Vertex AI API를 사용 설정해야 합니다.

#### 3단계: 설치 및 실행
`deep-search` 폴더에서 필요한 패키지를 설치하고 서버를 실행합니다.

```bash
make install && make dev
```
이제 `http://localhost:5173`에서 에이전트를 사용할 수 있습니다.

</details>

## 클라우드에 배포하기

> **참고:** 클라우드 배포 방법은 **google-agents-cli**로 만든 프로젝트에서 사용할 수 있습니다.

**먼저 실행할 명령:**
```powershell
gcloud components update
gcloud config set project project-29f713e7-8db0-4fdd-a41
```

#### 방법 1: ADK 기본 웹 화면으로 배포

기본 제공되는 [adk-web](https://github.com/google/adk-web) 화면으로 간단히 배포하려면 다음 명령을 실행합니다:

```bash
make deploy IAP=true
```

#### 방법 2: React 화면을 함께 배포

이 에이전트에는 React 화면이 포함되어 있습니다. 함께 배포하려면 다음 단계를 따릅니다:

1. **Dockerfile 설정** - 필요한 Dockerfile 변경 방법은 [화면 배포 안내](https://github.com/google/agents-cli)를 참고하세요.

2. **프런트엔드 포트로 배포:**
```bash
make deploy IAP=true PORT=5173
```

#### 배포 후 설정

배포가 끝나면 [사용자 액세스 관리 안내](https://cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run#manage_user_or_group_access)를 참고해 IAP로 보호된 서비스에 접근할 사용자를 추가합니다.

배포 자동화를 포함한 운영 환경 설정은 [Google Agents CLI 개발 안내](https://github.com/google/agents-cli)를 참고하세요.

## 에이전트 정보

| 항목 | 설명 |
| :--- | :--- |
| **상호작용 방식** | 정해진 순서에 따라 작업 |
| **복잡도** | 고급 |
| **에이전트 종류** | 여러 에이전트 사용 |
| **구성 요소** | 여러 에이전트, 함수 호출, 웹 검색, React 화면, 사용자 승인 |
| **적용 분야** | 여러 분야에서 사용 가능 |

## 에이전트 동작 방식: 두 단계로 진행

백엔드 에이전트는 `app/agent.py`에 정의되어 있습니다. 사용자가 주제를 입력하면 계획을 만들고, 조사한 뒤 보고서를 작성합니다.

아래 그림은 에이전트의 구성과 작업 순서를 보여줍니다:

![ADK Gemini Fullstack Architecture](https://github.com/GoogleCloudPlatform/agent-starter-pack/blob/main/docs/images/adk_gemini_fullstack_architecture.png?raw=true)

전체 작업은 크게 두 단계로 나뉩니다:

### 1단계: 계획을 만들고 사용자와 다듬기

이 단계에서는 에이전트와 함께 조사 계획을 정합니다.

1. **조사할 주제를 입력합니다.**
2. 에이전트가 중요한 조사 목표를 담은 계획을 만듭니다. 예: “시장에 미친 영향 분석”, “주요 경쟁사 찾기”.
3. 계획을 확인합니다. 승인하거나 대화로 목표를 추가·삭제·수정할 수 있습니다. 사용자가 명확히 승인하기 전에는 조사를 시작하지 않습니다.

계획에는 뒤에서 작업할 에이전트가 목표 종류와 변경 내용을 알아볼 수 있도록 다음 표시가 붙습니다:
  - 조사 종류 표시

    - `[RESEARCH]`: 검색으로 정보를 모아야 하는 목표입니다.
    - `[DELIVERABLE]`: 표나 보고서처럼 만들어야 하는 결과물입니다.
  
  - 계획 변경 표시

    - `[MODIFIED]`: 기존 목표를 수정했습니다.
    - `[NEW]`: 사용자의 요청으로 목표를 추가했습니다.
    - `[IMPLIED]`: 계획을 완성하는 데 필요해 에이전트가 결과물을 추가했습니다.

### 2단계: 조사하고 보고서 작성하기

계획을 승인하면 `research_pipeline` 에이전트가 조사와 보고서 작성을 진행합니다.

1. **보고서 목차 만들기:** 승인된 계획을 보고서의 큰 항목들로 정리합니다.
2. **조사하고 검토하기:** 목차의 각 항목을 조사하고, 결과를 검토한 뒤 부족한 점을 보완합니다. 이 과정을 반복합니다:
    * **검색:** 웹에서 관련 정보를 찾습니다.
    * **평가:** 평가 담당 모델이 조사 결과에서 빠진 내용이나 약한 부분을 찾습니다.
    * **보완:** 부족한 부분이 있으면 더 구체적인 질문을 만들어 다시 검색합니다. 충분히 조사했거나 정해진 반복 횟수에 도달하면 이 과정을 끝냅니다.
3. **최종 보고서 작성:** 보고서 담당 에이전트가 조사 결과를 정리합니다. 각 내용에 원래 자료로 연결되는 출처 링크를 붙입니다.

사용 모델이나 반복 조사 횟수는 `app/config.py`의 `ResearchConfiguration`에서 바꿀 수 있습니다.

## 직접 수정하기

백엔드 코드를 수정해 에이전트의 동작을 바꿀 수 있습니다.

* **에이전트 동작 바꾸기:** 계획 담당, 조사 담당, 평가 담당, 보고서 담당 에이전트는 `app/agent.py`에 정의되어 있습니다. 이 파일에서 각 에이전트의 지시문, 도구, 작업 단계를 바꿀 수 있습니다.
* **조사 설정 바꾸기:** 사용할 Gemini 모델과 반복 조사 횟수는 `app/config.py`의 `ResearchConfiguration`에서 조정할 수 있습니다.
* **프런트엔드와 이름 맞추기:** 화면은 백엔드 에이전트 이름을 보고 조사 진행 상황을 표시하고, 검색한 웹사이트 수와 최종 보고서를 구분합니다. 다음 이름들이 코드에서 사용됩니다:
    Important agent names include:
    * `section_researcher`, `enhanced_search_executor` - 검색한 웹사이트 수를 셉니다.
    * `report_composer_with_citations` - 최종 보고서를 표시합니다.
    * `interactive_planner_agent` - 계획을 세우는 동안의 대화를 표시합니다.
    * `plan_generator`, `section_planner` - 진행 타임라인의 이름을 정합니다.
    
    `app/agent.py`에서 에이전트 이름을 바꾸면 프런트엔드 코드에서도 같은 이름을 바꿔야 화면이 계속 동작합니다.


### 대화 예시

> **사용자:** 최근 Google I/O에 대한 보고서를 써 줘
>
> **에이전트:** 최근 Google I/O 보고서를 위한 조사 계획입니다:
>
> * Google I/O 2025에서 발표된 주요 소식과 제품 업데이트를 분석합니다.
> * AI, Android, Android XR 등 행사에서 강조한 핵심 주제와 앞으로의 방향을 찾습니다.
> * 주요 제품 공개와 기능 개선에 대한 반응, 업계에 미친 영향을 조사합니다.
> * 행사에서 발표된 Google의 개발자 지원 방향에 큰 변화가 있었는지 살펴봅니다.
> * 발표된 기술과 계획이 개발자, 사용자, 기술 업계 전반에 어떤 영향을 줄지 살펴봅니다.
>
> 이 계획으로 진행할까요, 아니면 더 다듬을까요? 승인하면 조사를 시작하겠습니다.
>
> **사용자:** 좋아요!
> *(에이전트가 조사를 시작하고 타임라인에 진행 상황을 표시합니다.)*
>
> **Agent:**
> 
> Google I/O 2025: 주요 발표와 핵심 내용
> ....

## 문제 해결

설치나 실행 중 문제가 생기면 다음 안내를 확인하세요:
- [ADK 문서](https://google.github.io/adk-docs/): Agent Development Kit 사용 설명
- [Vertex AI 인증 안내](https://cloud.google.com/vertex-ai/docs/authentication): Google Cloud 인증 설정 방법
- [Google Agents CLI 문제 해결](https://github.com/google/agents-cli): 자주 발생하는 문제


## 사용 기술

### 백엔드
* [**Agent Development Kit (ADK)**](https://github.com/google/adk-python): 대화 상태를 기억하며 여러 단계를 수행하는 에이전트를 만드는 기반 도구입니다.
* [**FastAPI**](https://fastapi.tiangolo.com/): 백엔드 API를 제공하는 웹 프레임워크입니다.
* [**Google Gemini**](https://cloud.google.com/vertex-ai/generative-ai/docs): 계획 수립, 분석, 검색어 만들기와 보고서 작성에 사용합니다.

### 프런트엔드
* [**React**](https://reactjs.org/) ([Vite](https://vitejs.dev/) 사용): 사용자가 조작할 수 있는 화면을 만듭니다.
* [**Tailwind CSS**](https://tailwindcss.com/): 화면의 모양과 배치를 꾸밉니다.
* [**Shadcn UI**](https://ui.shadcn.com/): 버튼, 카드처럼 화면에서 사용하는 구성 요소 모음입니다.

## 안내

이 레시피는 동작 원리를 보여주는 예제입니다. 이를 바탕으로 각자 필요한 에이전트를 만들 수 있습니다.

이 예제를 바탕으로 만든 에이전트의 추가 개발, 테스트, 보안 강화와 배포는 사용자의 책임입니다. 실제 서비스나 중요한 업무에 적용하기 전에 코드를 충분히 검토하고 테스트하며 필요한 안전 장치를 마련하세요.
