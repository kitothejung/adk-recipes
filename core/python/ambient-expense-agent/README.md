# Ambient Expense Agent (이벤트 기반 경비 처리 에이전트)

## OIDC · IAP · OAuth · IdP 인증 흐름

![IAP와 외부 IdP의 OAuth/OIDC 인증 및 GCP IAM 권한 확인 흐름](image_a88a4f9e.jpeg)


## 배포 URL

- 승인 UI: [https://expense-approval-ui-dccqfabtza-ue.a.run.app/](https://expense-approval-ui-dccqfabtza-ue.a.run.app/)
- ADK UI: [https://expense-approval-ui-dccqfabtza-ue.a.run.app/adk/](https://expense-approval-ui-dccqfabtza-ue.a.run.app/adk/)

## 배포된 클라우드 구조

아래 구조도는 현재 Terraform과 앱 코드가 구성하는 인증, 서비스 간 요청, 이벤트 처리, 모델 호출, 빌드, 관측 흐름을 한 장에 모았습니다. 점선은 권한이나 구성 연결입니다.

![Ambient Expense Agent Google Cloud 아키텍처](cloud-architecture.svg)


## 클라우드 서비스 목록

| 서비스 | 구성 요소 | 역할 |
| --- | --- | --- |
| Cloud Run | `expense-approval-ui`, `ambient-expense-agent` | IAP 보호 승인 UI 및 비공개 ADK 백엔드 실행 |
| IAP | 프런트엔드 Cloud Run | Google 계정 로그인과 IAP IAM 접근 검사 |
| Google Auth Platform | External OAuth 웹 클라이언트 | IAP 로그인 자격 증명. 콜백 URI 형식: `https://iap.googleapis.com/v1/oauth/clientIds/CLIENT_ID:handleRedirect` |
| Cloud IAM | IAP Web App User, Cloud Run Invoker, Pub/Sub Publisher, Vertex AI User, Service Account Token Creator | 사용자·서비스 계정 권한 통제. 승인 UI 런타임 계정은 경비 테스트 이벤트를 Pub/Sub 토픽에 게시합니다. |
| IAM Credentials API | Pub/Sub OIDC 토큰 발급 | Pub/Sub 서비스 에이전트가 push용 토큰을 생성 |
| Pub/Sub | `expense-reports`, `expense-reports-push`, `expense-reports-dead-letter` | 외부 게시자와 승인 UI 테스트 폼의 경비 이벤트를 받고, push 재시도와 실패 메시지 격리를 처리합니다. 브라우저는 IAP로 UI에 접속하고, UI 서버가 `approval-ui-invoker` 서비스 계정으로 토픽에 게시합니다. |
| Vertex AI | Gemini | 고액 경비 위험 분석 |
| Cloud Build / Artifact Registry | 두 서비스의 컨테이너 이미지 | 이미지 빌드·저장·배포 |
| Cloud Logging / Cloud Monitoring | 구조화 로그, 로그 기반 metric, 알림 정책, 이메일 채널 | 검토 이벤트를 감지해 승인 링크 알림 전송 |

### DB와 파일 스토리지

앱용 Cloud SQL, Firestore, Filestore, Cloud Storage는 배포하지 않습니다. ADK 세션·이벤트·artifact는 현재 인스턴스 메모리에 있어 재시작이나 인스턴스 교체 후 보존되지 않으며, 여러 인스턴스 사이에서도 공유되지 않습니다. Pub/Sub 트리거 세션은 ADK Dev UI 기본 사용자 ID인 `user`로 기록해 UI에서 조회할 수 있게 합니다. Dead-letter 토픽은 실패 Pub/Sub 메시지 보관용이며 DB가 아닙니다. Cloud Build 내부 소스 staging은 앱 데이터 저장소가 아닙니다.

---


이 레시피는 Pub/Sub로 들어오는 경비 보고서를 ADK 2.0 그래프 워크플로우로 처리하는 **앰비언트 에이전트** 예제입니다. 사용자가 매번 채팅창에 질문을 입력하는 대신, 경비 이벤트가 도착하면 백그라운드에서 자동으로 처리합니다.

100달러 미만 경비는 코드의 기준에 따라 자동 승인합니다. 100달러 이상은 LLM이 위험 요소를 검토하고, 워크플로우를 일시 정지해 관리자의 승인을 기다립니다.

## 주요 기능

- **ADK 2.0 그래프 워크플로우**: 일반 함수 노드와 LLM 에이전트를 하나의 그래프로 연결합니다. 금액 기준 같은 명확한 업무 규칙은 코드에서 처리하고, 판단이 필요한 고액 경비만 LLM에 보냅니다.
- **이벤트 기반 실행**: Pub/Sub 푸시 이벤트가 경비 데이터를 전달하면 에이전트가 자동으로 실행됩니다.
- **사람 승인 단계(HITL)**: 고액 경비에서 워크플로우가 `RequestInput`으로 멈춥니다. 관리자는 승인 UI에서 승인 또는 거절한 뒤 처리를 재개합니다.
- **클라우드 배포 구성**: Terraform으로 Cloud Run 서비스 2개, Pub/Sub, Cloud Monitoring 알림, IAM, IAP를 구성하는 예제를 제공합니다.

| 항목 | 설명 |
|---|---|
| 상호작용 방식 | 이벤트 기반 자동 처리 및 사람 승인 |
| 복잡도 | 중급 |
| 에이전트 유형 | ADK 2.0 그래프 워크플로우 |
| 트리거 | Pub/Sub 푸시 |

## 모듈 간 요청 흐름

프론트엔드와 백엔드를 좌우로 나눠 API 경로, 주요 함수, Pub/Sub 게시 흐름을 표시했습니다. 실제 배포에서는 Cloud Run IAM이 Pub/Sub OIDC 호출을 인증하고, 로컬에서는 트리거 엔드포인트를 직접 호출해 시험할 수 있습니다.

```mermaid
flowchart LR
  subgraph FE["프론트엔드 · 승인 UI :8081"]
    MANAGER["관리자 브라우저"]
    APPROVAL["GET /approval<br/>approval_ui()"]
    PAGE["approval.html"]
    LOAD["loadPending()"]
    DECIDE["decide()"]
    PENDING["GET /pending-approvals<br/>pending_approvals()"]
    EXTRACT["_extract_pending_approval()"]
    APPROVE["POST /approve<br/>approve()"]

    MANAGER --> APPROVAL --> PAGE
    PAGE --> LOAD --> PENDING
    PENDING --> EXTRACT
    PAGE --> DECIDE --> APPROVE
  end

  subgraph BE["백엔드 · FastAPI + ADK :8080"]
    TRIGGER["POST /apps/expense_agent/trigger/pubsub"]
    AUTH["verify_trigger_request()"]
    NORMALIZE["normalize_pubsub_subscription()"]
    WORKFLOW["ADK Workflow<br/>root_agent"]
    SESSIONAPI["ADK Session API<br/>보류 세션·이벤트 조회"]
    SESSIONSTORE[("ADK Session Service<br/>세션 상태·이벤트")]
    RUN["POST /run<br/>Workflow 재개"]
    DECISION["process_decision()"]
    LOGS["구조화 로그 출력"]

    TRIGGER --> AUTH --> NORMALIZE --> WORKFLOW
    WORKFLOW --> SESSIONSTORE
    SESSIONAPI --> SESSIONSTORE
    RUN --> WORKFLOW
    WORKFLOW --> DECISION --> LOGS
  end

  subgraph PS["Google Cloud Pub/Sub"]
    PUBLISHER["경비 이벤트 게시자"]
    TOPIC[("Topic<br/>expense-reports")]
    SUBSCRIPTION["Push Subscription<br/>expense-reports-push<br/>OIDC 인증"]
    PUBLISHER --> TOPIC --> SUBSCRIPTION
  end

  subgraph MON["배포 환경 알림"]
    CLOUDLOG["Cloud Logging"]
    METRIC["로그 기반 Metric"]
    ALERT["Cloud Monitoring Alert"]
    EMAIL["관리자 이메일"]
    CLOUDLOG --> METRIC --> ALERT --> EMAIL
  end

  SUBSCRIPTION -->|"OIDC Push"| TRIGGER
  LOAD -->|"세션·이벤트 조회"| SESSIONAPI
  EXTRACT -->|"보류 승인 카드 목록 반환"| PAGE
  APPROVE -->|"functionResponse 전달"| RUN
  DECISION -->|"처리 결과 반환"| APPROVE
  LOGS --> CLOUDLOG
  EMAIL -.->|"승인 UI 열기"| MANAGER

  LOCAL["로컬 테스트 요청<br/>curl / PowerShell"] -.->|"Pub/Sub 생략<br/>트리거 직접 호출"| TRIGGER
```

## ADK 그래프 워크플로우

백엔드 안에서는 경비 금액에 따라 그래프가 자동 승인 경로와 LLM 검토·관리자 승인 경로로 분기합니다. 고액 경비가 `RequestInput`에서 멈추면 Pub/Sub 푸시 응답은 먼저 완료되고, 관리자의 결정은 별도 `/run` 요청으로 워크플로우에 전달됩니다.

```mermaid
flowchart TD
  START["Pub/Sub 트리거 데이터"] --> PARSE["parse_expense_email()<br/>JSON / Base64 디코딩<br/>ExpenseData 필드 추출"]
  PARSE --> ROUTE["route_by_amount()<br/>ctx.state에 expense_data 저장"]
  ROUTE --> AMOUNT{"금액 기준<br/>$100"}

  AMOUNT -->|"< $100"| AUTO["auto_approve()<br/>자동 승인 + INFO 로그"]
  AUTO --> DONE["처리 완료"]

  AMOUNT -->|">= $100"| REVIEW["review_agent<br/>LLM 위험 요소 검토"]
  REVIEW --> REQUEST["request_approval()<br/>RequestInput 발생"]
  REVIEW -.->|"도구 호출"| EMIT["emit_expense_alert()<br/>WARNING 구조화 로그"]
  EMIT -.->|"도구 결과 반환"| REVIEW
  REQUEST --> PAUSE["Workflow 일시정지<br/>관리자 승인 대기"]
  PAUSE -.->|"배포 시 알림"| MONITOR["Cloud Logging → Metric<br/>→ Cloud Monitoring 이메일"]
  PAUSE --> UI["승인 UI에서 대기 건 표시"]
  UI -->|"승인 / 거절"| RESUME["POST /run<br/>functionResponse로 재개"]
  RESUME --> DECISION["process_decision()<br/>결정 기록 및 결과 반환"]
  DECISION --> DONE
```

로컬 트리거는 Pub/Sub 메시지를 실제로 게시하지 않고, 같은 백엔드 트리거 엔드포인트에 요청을 직접 보냅니다. 이메일 알림은 배포 환경에서 Cloud Logging과 Cloud Monitoring이 구성된 경우에 동작합니다. IAP(Identity-Aware Proxy)는 배포된 승인 UI의 관리자 접근을 보호합니다.

## 내부 그래프 구성

전체 그래프와 경비 데이터 형식은 [`expense_agent/agent.py`](expense_agent/agent.py)에 정의돼 있습니다.

1. `parse_expense_email`: Pub/Sub 메시지의 데이터를 읽어 금액, 제출자, 분류, 설명, 날짜를 추출합니다. 실제 Pub/Sub의 Base64 데이터와 로컬 테스트용 일반 JSON을 처리합니다.
2. `route_by_amount`: `config.review_threshold`와 비교해 경로를 정합니다. 파싱한 경비 정보는 `ctx.state["expense_data"]`에도 저장합니다.
3. `auto_approve`: 기준 금액 미만이면 자동 승인하고 구조화 로그를 남깁니다.
4. `review_agent`: 기준 금액 이상인 경우에만 LLM이 위험 요인을 분석합니다. 분석 결과를 `emit_expense_alert` 도구로 로그에 남깁니다.
5. `request_approval`: `RequestInput` 이벤트를 내보내 워크플로우를 멈추고 관리자 결정을 기다립니다.
6. `process_decision`: 관리자 응답을 승인/거절로 처리하고 결과를 로그와 출력으로 남깁니다.

**핵심 개념:** 100달러 기준은 프롬프트에 적힌 제안이 아니라 코드의 분기 조건입니다. LLM은 기준을 바꾸지 않고, 고액 경비의 위험 요소를 검토하는 역할만 맡습니다.

## 시작하기

### 사전 준비

- Python 3.11 이상
- `uv`
- 로컬 LLM 호출에는 Google AI Studio API 키 또는 Vertex AI 인증이 필요합니다.
- 클라우드 배포에는 Google Cloud SDK와 Terraform이 추가로 필요합니다.

### 1. 저장소 준비

```bash
git clone https://github.com/google/adk-recipes.git
cd adk-recipes/core/python/ambient-expense-agent
```

### 2. 인증 설정

`.env.example`을 참고해 이 폴더에 `.env`를 만듭니다.

**옵션 A: Google AI Studio API 키**

```text
GOOGLE_API_KEY=<Gemini API 키>
MODEL_NAME=<사용 가능한 Gemini 모델명>
```

`config.py`는 `GOOGLE_API_KEY`가 설정되어 있으면 AI Studio 경로를 선택합니다.

**옵션 B: Google Cloud Vertex AI**

```text
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=<Google Cloud 프로젝트 ID>
GOOGLE_CLOUD_LOCATION=global
MODEL_NAME=<사용 가능한 Gemini 모델명>
```

그 다음 Application Default Credentials를 설정합니다.

```bash
gcloud auth application-default login
```

### 3. 설치 및 로컬 실행 (Windows PowerShell, 저장소 공용 `.venv`)

백엔드와 승인 UI는 둘 다 Python `>=3.11,<3.13`을 요구합니다. 이 안내에서는 Python 3.12를 사용하고, 두 서비스를 저장소 루트의 공용 `.venv`로 실행합니다. 아래 명령은 터미널에서 해당 가상환경이 이미 활성화되어 있다는 기준입니다. 먼저 저장소 루트에서 기본 개발 의존성을 설치합니다.

```powershell
cd C:\project\adk-recipes
uv sync --python C:\Python312\cpython-3.12.16-windows-x86_64-none\python.exe
```

루트 프로젝트의 `local-agents` 의존성 그룹에 Safety Plugins와 경비 에이전트의 공용 패키지가 선언되어 있으므로, 이후 `uv sync`를 다시 실행해도 이 패키지들이 유지됩니다.

`.env`에 AI Studio API 키와 `MODEL_NAME`이 설정되어 있어야 합니다. 로컬 승인 UI에는 Cloud Run 인증이 필요하지 않으므로 `USE_SERVICE_AUTH=false`를 사용합니다. 아래 설정은 백엔드와 UI를 서로 다른 터미널에서 실행합니다.

백엔드를 시작합니다.

```powershell
cd C:\project\adk-recipes\core\python\ambient-expense-agent
python .\expense_agent\fast_api_app.py
```

별도 터미널에서 승인 UI를 시작합니다.

```powershell
cd C:\project\adk-recipes\core\python\ambient-expense-agent
$env:BACKEND_URL = "http://localhost:8080"
$env:USE_SERVICE_AUTH = "false"
$env:FRONTEND_PORT = "8081"
python .\frontend\main.py
```

로컬 기본 주소는 백엔드 `http://localhost:8080`, 프론트엔드 `http://localhost:8081`입니다. VS Code에서는 저장소 루트 `.venv`를 Python 인터프리터로 선택한 뒤 `Ambient Expense: Backend + Approval UI` 디버그 구성을 실행하면 두 서비스를 함께 시작할 수 있습니다.

로컬 Pub/Sub 트리거는 `localhost`에서 온 요청만 허용합니다. 따라서 로컬 시험용 `curl`/PowerShell 요청에는 Google OIDC 토큰이 필요하지 않습니다. 배포 환경에서는 Terraform의 Cloud Run IAM이 Pub/Sub 서비스 계정의 OIDC 호출을 제한합니다. Cloud Run IAM 바인딩을 공개 접근으로 바꾸지 마세요.

같은 공용 인터프리터를 Safety Plugins에도 사용하려면 레시피 폴더를 작업 디렉터리로 두고 다음처럼 실행합니다.

```powershell
cd C:\project\adk-recipes\core\python\safety-plugins
python -m safety_plugins.main --plugin llm_judge
```

### 4. 에이전트 시험하기

ADK 웹 플레이그라운드를 실행할 수 있습니다.

```bash
make playground
```

브라우저에서 `http://localhost:8501`을 엽니다. 이 화면은 에이전트와 직접 상호작용하는 플레이그라운드이며, 전체 Pub/Sub 트리거와 관리자 승인 흐름을 시험하려면 아래와 같이 트리거 엔드포인트를 호출합니다.

고액 경비 예시(250달러):

```bash
curl -s http://localhost:8080/apps/expense_agent/trigger/pubsub \
  -H "Content-Type: application/json" \
  -d '{"message":{"data":"eyJhbW91bnQiOjI1MCwic3VibWl0dGVyIjoiYWxpY2VAY29tcGFueS5jb20iLCJjYXRlZ29yeSI6InRyYXZlbCIsImRlc2NyaXB0aW9uIjoiRmxpZ2h0IHRvIE5ZQyIsImRhdGUiOiIyMDI2LTA0LTEwIn0=","attributes":{"source":"test"}},"subscription":"test-sub"}'
```

이 요청은 검토와 관리자 승인이 필요한 경비를 만듭니다. 승인 UI는 `http://localhost:8081/approval`에서 엽니다. 100달러 미만 경로를 시험하려면 이벤트의 `amount`를 `45`로 바꿉니다. 250달러 페이로드를 Base64로 다시 만들려면 다음 내용을 인코딩해 `data`에 넣으면 됩니다.

```json
{"amount":250,"submitter":"alice@company.com","category":"travel","description":"Flight to NYC","date":"2026-04-10"}
```

## Google Cloud 배포

배포에는 Google Cloud SDK와 Terraform이 필요합니다. 프로젝트를 선택하고 알림을 받을 이메일 주소를 지정합니다.

```bash
gcloud config set project <Google Cloud 프로젝트 ID>
make deploy NOTIFICATION_EMAIL=finance@example.com
```

이 명령은 컨테이너 이미지를 빌드하고 Terraform으로 두 Cloud Run 서비스, Pub/Sub(데드레터 포함), Cloud Monitoring 알림, IAM, IAP를 배포합니다. 최초 배포 뒤 IAP 설정이 전파되기까지 **5~10분** 걸릴 수 있습니다. 그 사이 승인 UI에서 `403 Forbidden`이 나오면 잠시 기다렸다가 새로고침합니다.

### 배포된 에이전트 시험

```bash
make remote-test
```

250달러 여행 경비를 배포된 Pub/Sub 토픽에 전송합니다. 에이전트는 검토 후 이메일 알림을 보내고 관리자 승인 입력을 기다립니다. `make deploy`가 출력한 승인 UI 주소에서 결정합니다.

### 리소스 정리

```bash
make clean NOTIFICATION_EMAIL=finance@example.com
```

이 명령은 Terraform으로 배포한 클라우드 리소스를 삭제합니다.

## 수정할 수 있는 부분

| 변경 항목 | 위치와 방법 |
|---|---|
| 승인 기준 금액 | `expense_agent/config.py`의 `review_threshold` |
| LLM 모델 | 같은 파일의 `model` 설정 및 `MODEL_NAME` 환경 변수 |
| 경비 데이터 형식 | `expense_agent/agent.py`의 `ExpenseData` Pydantic 모델 |
| 검토 지침 | `expense_agent/agent.py`의 `review_agent` 지침 |
| 승인 UI | `frontend/static/approval.html` |
| 후속 처리 | 워크플로우 노드로 Slack, DB, 알림 등을 추가 |
| 여러 단계의 라우팅 | 예: 1,000달러 초과 건을 별도 에스컬레이션 경로에 연결 |
| 알림 채널 | `terraform/monitoring.tf`에서 이메일을 Slack, PagerDuty, SMS 등으로 변경 |
| 이메일 내용 | 현재 알림은 정적 템플릿입니다. 금액·제출자 같은 동적 내용을 넣으려면 템플릿 변수를 지원하는 사용자 지정 메트릭 구성을 검토합니다. |

## 문제 해결과 주의사항

- 일반 ADK 질문은 [ADK 문서](https://adk.dev)를 참고합니다.
- 트리거 엔드포인트는 [Ambient Agents 문서](https://adk.dev/runtime/ambient-agents/)를 참고합니다.
- Cloud Run 배포는 [Cloud Run 배포 문서](https://adk.dev/deploy/cloud-run/)를 참고합니다.
- **세션은 기본적으로 메모리에 저장됩니다.** 백엔드가 재시작되거나 재배포되면 대기 중인 승인이 사라질 수 있습니다. 실제 운영에는 영속 세션 서비스를 구성해야 합니다.
- 승인 금액 기준은 백엔드 `config.review_threshold`와 `frontend/main.py`의 `REVIEW_THRESHOLD` 두 곳에 있습니다. UI와 에이전트의 판단이 달라지지 않도록 함께 변경해야 합니다.
- Pub/Sub 구독 이름이 세션의 `user_id`로 쓰입니다. 요청의 구독 이름과 `PUBSUB_SUBSCRIPTION` 설정이 일치하지 않으면 승인 UI에 대기 건이 나타나지 않을 수 있습니다.
- `MODEL_NAME`은 기본값 없이 읽힙니다. `.env`에 유효한 모델명을 설정해야 합니다.
- API 키가 없으면 Vertex AI 인증을 사용하며, 인증 정보가 없는 환경에서는 에이전트 모듈을 불러오는 단계에서 실패할 수 있습니다.
- 로컬에서는 알림 함수가 로그만 출력합니다. 관리자 이메일 알림은 Cloud Monitoring이 설정된 배포 환경에서 동작합니다.

## 코드 읽기 순서

처음에는 다음 순서로 따라가면 전체 구조가 보입니다.

1. `expense_agent/fast_api_app.py` — Pub/Sub 트리거 서버 시작점
2. `expense_agent/agent.py` — 이벤트 파싱, 금액 분기, LLM 검토, 승인 대기, 결정 처리
3. `expense_agent/config.py` — 모델·승인 금액·인증 모드
4. `frontend/main.py` — 대기 중 승인 검색과 승인 응답 전달
5. `terraform/` — Pub/Sub, 서비스, IAM, IAP, 알림 인프라

## 면책 사항

이 레시피는 동작 패턴을 설명하기 위한 예제이자 출발점입니다. 운영에 사용하기 전에 조직의 요구사항에 맞춰 검토, 보안 강화, 오류 처리, 테스트 및 배포 구성을 추가해야 합니다. 파생된 시스템의 개발·보안 검토·운영 책임은 이를 적용하는 사용자에게 있습니다.

---

원본 문서: [`README.md`](README.md) · 워크플로우 구현: [`expense_agent/agent.py`](expense_agent/agent.py)
