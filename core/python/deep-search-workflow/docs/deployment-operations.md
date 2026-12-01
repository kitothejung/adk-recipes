# Deep Search Workflow: 배포 구성과 운영 기록

| 서비스 | 사용 목적 | 실제 구성 | 주요 접근 제어 |
|---|---|---|---|
| Cloud Run (ADK) | 검색 에이전트 API와 질문 Web UI 제공 | `us-central1`, 8080, 최대 1개 인스턴스, 2 vCPU/2 GiB, 요청 제한 3600초 | 전용 런타임 서비스 계정, 외부 `allUsers` 호출 허용 |
| External Application Load Balancer | 고정 공개 IPv4 주소로 앱 연결 | 글로벌 IP, serverless NEG, HTTP 프록시와 forwarding rule | 외부 공개. HTTPS는 도메인과 인증서를 추가해야 함 |
| Artifact Registry | 앱 및 Grafana 컨테이너 이미지 저장 | Docker repository `deep-search-workflow` in `us-central1` | Cloud Build 서비스 계정에 이 저장소만 업로드 권한 |
| Cloud Build | Docker 이미지 원격 빌드 | 앱 `Dockerfile`, Grafana `cloudbuild-grafana.yaml` | 기본 Compute Engine 서비스 계정. 소스 읽기 버킷 및 이미지 저장소로 범위 제한 |
| Cloud Storage | 검색 결과 원본 문서 보관 | 비공개 버킷, uniform bucket access, public access prevention, 버전 관리, 365일 수명 규칙 | 앱 서비스 계정에 버킷 단위 `objectCreator` |
| Firestore Native | 최종 리포트와 출처/저장 메타데이터 보관 | `(default)`, `nam5`, `research_reports` 컬렉션 | 앱 서비스 계정에 `roles/datastore.user` |
| Firestore 세션 저장 | ADK 대화 세션의 메타데이터, 상태와 이벤트 보존 | `adk_sessions` 컬렉션에 세션 문서와 `events` 하위 컬렉션, 앱·사용자 상태 보조 컬렉션 | 리포트 저장과 동일한 `roles/datastore.user` |
| Vertex AI | Gemini 모델과 Google Search grounding | 앱의 `GOOGLE_GENAI_USE_VERTEXAI=True`, 위치 `global` | 앱 서비스 계정에 `roles/aiplatform.user` |
| Cloud Trace / Telemetry API | OpenTelemetry trace 수집 | ADK OTel Cloud 내보내기와 커스텀 저장 span. OTel traces는 Telemetry API로 전송하고 Cloud Trace에서 조회 | 앱 계정 `roles/telemetry.tracesWriter` |
| Cloud Logging / Telemetry API | OTel 로그와 앱 stdout/stderr 로그 조회 | ADK OTel log exporter 및 Cloud Run 로그 수집 | 앱 계정 `roles/logging.logWriter` |
| Cloud Monitoring | Cloud Run 기본 CPU·메모리·요청 지표 자동 수집 | Google 관리형 기본 지표. Grafana dashboard에서는 조회하지 않음 | 별도 앱 계정 권한 불필요. 기본 지표는 fully managed Cloud Run에서 무료 |
| Grafana OSS on Cloud Run | Trace와 로그 조회/대시보드 | 별도 서비스, 2 vCPU/2 GiB, 최대 1개 인스턴스, 최대 240초 TCP 시작 probe, trace/log 데이터 소스 | Grafana 서비스 계정 읽기 역할, Secret Manager로 관리자 비밀번호 주입, Grafana 로그인 필수 |
| Secret Manager | Grafana 관리자 비밀번호 저장 | 자동 생성 32자리 비밀번호 | Grafana 서비스 계정에 이 secret만 `secretAccessor` |

이 문서는 이 프로젝트에 적용한 배포 설정, IAM, 빌드, 검증 절차를 기록합니다. Terraform 구성의 기준 파일은 `terraform/versions.tf`, `terraform/variables.tf`, `terraform/terraform.tfvars`이며 `terraform.tfvars`와 state 파일은 비밀값을 포함하므로 저장소에 올리면 안 됩니다. `terraform.tfvars.example`만 공유 가능한 예시입니다.

## 요청 흐름과 저장 흐름

1. 사용자가 Cloud Run ADK Web UI에서 질문을 보냅니다. 대화형 계획자는 검색 계획을 제시하고 사용자의 명시적 승인을 받은 뒤 검색 workflow를 실행합니다.
2. Google Search grounding에서 받은 공개 URL을 애플리케이션이 검사합니다. HTTPS만 허용하고 DNS 조회 결과가 사설/예약 IP인 주소와 리다이렉트 대상은 거부합니다. 요청 제한은 15초, 응답 크기는 5 MiB입니다.
3. 응답 원문은 비공개 GCS 버킷의 문서 객체로 올라갑니다. 문서 해시, 크기, URL 메타데이터와 저장 상태는 최종 Firestore 리포트에 연결됩니다.
4. 최종 인용 보고서, 승인된 연구 계획, 세션 ID, 출처와 `gs://` URI, SHA-256, 생성 시각이 Firestore `research_reports`에 저장됩니다. Firestore 기록에 실패하면 요청이 실패하도록 처리합니다.
5. 질문 처리 중 생성되는 ADK/모델/도구 span, GCS·Firestore 작업 span, ADK OTel 로그는 Telemetry API를 통해 Cloud Trace/Logging으로 보냅니다. 프롬프트·응답 텍스트를 span에 담지 않도록 `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false`를 사용합니다. 앱 OTel 메트릭 exporter는 배포 검증에서 Telemetry API 400을 반복 반환해 비활성화했습니다. 별도 주기 전송 batch는 없습니다. Cloud Run 기본 metric은 Google 관리형 수집이며 fully managed Cloud Run에서 무료지만, 비용 최소화를 위해 Grafana에서 조회하지 않습니다.

## IAM 설정 상세

Terraform은 사용자에게 역할을 직접 부여하지 않습니다. 아래는 서비스 계정에 설정한 런타임 및 빌드 권한입니다. Cloud Run의 `allUsers` `roles/run.invoker`는 요청된 공개 접근을 위해 앱과 Grafana 서비스에 각각 설정했습니다.

| 주체 | 역할 | 범위 | 필요한 작업 |
|---|---|---|---|
| `deep-search-workflow-runtime` | `roles/aiplatform.user` | 프로젝트 | Vertex AI 모델 및 grounding 호출 |
| `deep-search-workflow-runtime` | `roles/datastore.user` | 프로젝트 | Firestore 문서 저장 |
| `deep-search-workflow-runtime` | `roles/cloudtrace.agent` | 프로젝트 | trace 기록 |
| `deep-search-workflow-runtime` | `roles/telemetry.tracesWriter` | 프로젝트 | OTel OTLP trace를 Telemetry API로 내보내기 |
| `deep-search-workflow-runtime` | `roles/logging.logWriter` | 프로젝트 | 로그 기록 |
| `deep-search-workflow-runtime` | `roles/storage.objectCreator` | 앱 GCS 버킷만 | 원문 객체 생성 |
| `${PROJECT_NUMBER}-compute@developer.gserviceaccount.com` | `roles/storage.objectViewer` | `${PROJECT_ID}_cloudbuild` 버킷만 | Cloud Build 임시 소스 아카이브 읽기 |
| `${PROJECT_NUMBER}-compute@developer.gserviceaccount.com` | `roles/artifactregistry.writer` | 이미지 저장소만 | 앱 및 Grafana 이미지 push |
| `${PROJECT_NUMBER}-compute@developer.gserviceaccount.com` | `roles/logging.logWriter` | 프로젝트 | Cloud Build 로그 기록 |
| `deep-search-workflow-grafana` | `roles/cloudtrace.user` | 프로젝트 | Cloud Trace 조회 |
| `deep-search-workflow-grafana` | `roles/logging.viewer`, `roles/logging.viewAccessor` | 프로젝트 | 로그 쿼리 및 로그 뷰 조회 |
| `deep-search-workflow-grafana` | `roles/secretmanager.secretAccessor` | Grafana 비밀번호 secret만 | Cloud Run 시작 시 관리자 비밀번호 읽기 |
| `allUsers` | `roles/run.invoker` | 앱 Cloud Run 서비스만 | 웹 UI와 API 공개 접속 |
| `allUsers` | `roles/run.invoker` | Grafana Cloud Run 서비스만 | 로그인 페이지 공개 접속 (대시보드는 로그인 필요) |

빌드 첫 시도에서 기본 Cloud Build 서비스 계정이 임시 소스 버킷의 `storage.objects.get` 권한이 없어 실패했습니다. 서비스 계정을 프로젝트 전체 Storage 관리자 역할로 올리지 않고, Cloud Build 소스 버킷에만 `roles/storage.objectViewer`, Artifact Registry 저장소에만 `roles/artifactregistry.writer`, 로그 기록에만 `roles/logging.logWriter`를 추가해 해결했습니다.

## 활성화한 Google API

Terraform이 다음 API를 프로젝트에서 활성화하도록 선언했습니다: `aiplatform.googleapis.com`, `artifactregistry.googleapis.com`, `cloudbuild.googleapis.com`, `cloudresourcemanager.googleapis.com`, `compute.googleapis.com`, `firestore.googleapis.com`, `logging.googleapis.com`, `monitoring.googleapis.com`, `run.googleapis.com`, `secretmanager.googleapis.com`, `storage.googleapis.com`, `cloudtrace.googleapis.com`, `telemetry.googleapis.com`. Cloud Trace API의 올바른 서비스 이름은 `trace.googleapis.com`이 아니라 `cloudtrace.googleapis.com`입니다. Telemetry API도 OTel 내보내기 경로에 포함했습니다.

## 배포 설정

- `Dockerfile`은 Python 3.11 기반 uv 이미지에서 잠금 파일 기준으로 설치한 뒤 `adk api_server app --host 0.0.0.0 --port 8080 --no-reload --with_ui --otel_to_cloud`를 실행합니다.
- `app/server.py` 실행 래퍼는 ADK Cloud OTel trace/log exporter를 유지하면서 OTel metric exporter만 끕니다. ADK 기본 metric exporter가 이 프로젝트에서 5초 간격으로 Telemetry API 400 응답을 기록한 것이 변경 이유입니다. Cloud Run 기본 metrics는 플랫폼에서 무료로 수집되지만 Grafana에서 조회하지 않습니다.
- Docker 실행 명령은 `uv run python -m app.server api_server app --host 0.0.0.0 --port 8080 --no-reload --with_ui --otel_to_cloud`입니다.
- 앱 이미지는 `us-central1-docker.pkg.dev/${PROJECT_ID}/deep-search-workflow/app:latest`, Grafana 이미지는 `.../grafana:latest`로 빌드합니다.
- Cloud Run 컨테이너 포트는 8080입니다. ADK API 서버는 `firestore://adk_sessions` 사용자 지정 세션 서비스 URI를 사용합니다. 세션 상태는 `adk_sessions` 문서에 저장하고 이벤트는 세션별 `events` 하위 컬렉션에 순서대로 분리 저장하므로, 재배포/재시작 후에도 같은 `app`, `userId`, `session` 조합으로 대화를 불러올 수 있습니다. 긴 세션도 이벤트별 문서로 분리해 Firestore 단일 문서 크기 한도를 피합니다. 세션 데이터는 Firestore `(default)` DB에 보존되며 현재 만료(TTL) 정책은 적용하지 않았습니다. Cloud Run revision label `session-store=firestore-v1`은 해당 revision이 Firestore 세션 서비스를 사용한다는 표시입니다.
- Cloud Run 최대 인스턴스 수는 비용 통제를 위해 1로 둡니다. 세션 데이터는 Firestore에 저장되므로 인스턴스 로컬 메모리에 의존하지 않습니다.
- GCS 원문 버킷에는 버전 관리와 기본 365일 만료 규칙을 설정했습니다. 버킷은 public access prevention이 적용되며 Terraform `force_destroy=false`입니다.
- Firestore는 `nam5` 다중 리전 Native DB를 사용합니다. Terraform 삭제 때 `ABANDON` 정책이라 데이터베이스와 보고서 문서는 남습니다. 기존 `(default)` DB가 있다면 생성 전 위치를 확인하고 `firestore_location`을 기존 위치에 맞추세요. 생성 후 위치는 변경할 수 없습니다.
- 외부 Load Balancer는 현재 HTTP(80)입니다. 도메인, HTTPS 인증서, HTTPS 프록시/forwarding rule은 아직 구성하지 않았습니다.
- Grafana 관리자 계정은 `admin`입니다. 비밀번호는 Terraform이 생성해 Secret Manager에 저장하고 Cloud Run 환경변수 secret reference로 전달합니다. Terraform state에도 민감 값으로 기록됩니다.
- Grafana 컨테이너는 내장 API 서버 초기화에 시간이 걸려 첫 시작 probe가 만료되는 문제가 있었습니다. Cloud Run startup probe를 `port=8080`, `period=10s`, `timeout=5s`, `failure_threshold=24`(최대 240초)로 설정하고 메모리를 2 GiB로 늘린 뒤 Ready가 됐습니다.

## 배포 재현 순서

전제 조건: 결제 활성 프로젝트, 로컬 gcloud 사용자 인증 및 ADC, Terraform 1.5 이상, `uv`, Cloud Build 실행 권한, 프로젝트 API 활성화 권한. gcloud 계정과 Terraform에 동일한 프로젝트를 지정해야 합니다. 프로젝트 ID와 이미지 URI는 `.env`에서 가져와 `terraform/terraform.tfvars`에 넣습니다. `.env`, `terraform.tfvars`, `terraform.tfstate`, plan 파일을 공유하거나 커밋하지 마세요.

```powershell
gcloud auth login
gcloud auth application-default login --project YOUR_PROJECT_ID
terraform -chdir=terraform init

# API 및 Artifact Registry를 먼저 생성합니다.
terraform -chdir=terraform apply `
  -target=google_project_service.apis `
  -target=google_artifact_registry_repository.images `
  -var-file=terraform.tfvars

# 빌드 서비스 계정에 빌드에 필요한 최소 권한을 지정합니다.
terraform -chdir=terraform apply `
  -target=google_storage_bucket_iam_member.cloud_build_source_reader `
  -target=google_artifact_registry_repository_iam_member.build_writer `
  -target=google_project_iam_member.cloud_build_logs_writer `
  -var-file=terraform.tfvars

gcloud builds submit . `
  --tag=us-central1-docker.pkg.dev/YOUR_PROJECT_ID/deep-search-workflow/app:latest `
  --project=YOUR_PROJECT_ID --region=us-central1 --quiet

gcloud builds submit . --config=cloudbuild-grafana.yaml `
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/YOUR_PROJECT_ID/deep-search-workflow/grafana:latest `
  --project=YOUR_PROJECT_ID --region=us-central1 --quiet

terraform -chdir=terraform plan -var-file=terraform.tfvars -out=deploy.tfplan
terraform -chdir=terraform apply deploy.tfplan
terraform -chdir=terraform output
```

`-target`는 이미지 빌드에 필요한 API와 저장소/빌드 권한을 앞서 생성하기 위한 초기 bootstrap 단계에서만 사용합니다. 전체 `plan`을 검토한 뒤 일반 apply로 앱, IAM, 버킷, Firestore, Grafana, 공개 접근, Load Balancer를 만듭니다. 계획을 보관할 경우 plan 파일에도 민감값이 들어갈 수 있으므로 로컬에서 안전하게 보관하고 삭제하세요.

## 접속 및 확인

```powershell
terraform -chdir=terraform output -raw app_url
terraform -chdir=terraform output -raw load_balancer_url
terraform -chdir=terraform output -raw grafana_url
terraform -chdir=terraform output -raw source_bucket
terraform -chdir=terraform output -raw grafana_admin_user
terraform -chdir=terraform output -raw grafana_admin_password
```

`load_balancer_url`은 외부 고정 IP 기반 HTTP URL입니다. `app_url`은 Cloud Run 직접 URL입니다. 둘 다 공개로 설정됩니다. Grafana 로그인은 `grafana_url`의 HTTPS URL과 위 계정을 사용합니다. 앱 UI는 ADK에서 제공하는 기본 Web UI입니다.

실제 end-to-end 검색은 모델/검색 API 호출 비용이 발생할 수 있습니다. 앱에서 질문을 제출하고 계획을 명시적으로 승인한 다음, 리포트 저장 후 GCS 객체와 Firestore 문서가 생겼는지 확인합니다. 브라우저의 Cloud Trace Explorer와 Grafana Explore에서 `deep_search.source_archive`, `deep_search.report_persist` span을 확인합니다. 로컬 Playwright UI 스모크 테스트는 `adk web` 로컬 서버만 시작하며, 에이전트 질문을 제출하지 않아 Vertex AI·Google Search 요청을 생성하지 않습니다.

## 로컬 Playwright UI 스모크 테스트

Playwright Python 패키지는 프로젝트의 개발 의존성으로만 설치됩니다. 테스트가 `127.0.0.1:8765`에서 ADK Web UI를 시작하고 페이지가 렌더링되는지 확인합니다. 테스트는 앱 질문이나 검색을 실행하지 않습니다. 따라서 UI 로딩 확인 자체는 Cloud Run/Vertex AI/Google Search 과금을 발생시키지 않습니다.

```powershell
uv sync --group dev
uv run playwright install chromium
uv run pytest -q tests/e2e/test_web_ui.py
```

이 테스트는 브라우저 바이너리를 최초 설치할 때 인터넷 연결과 로컬 디스크 공간을 사용합니다. Playwright 브라우저 테스트 서버는 `127.0.0.1`에만 bind합니다.

## 수정·재배포 방법

애플리케이션 변경 후에는 앱 이미지를 같은 Artifact Registry URI로 다시 빌드하고 전체 Terraform plan/apply를 실행해 Cloud Run revision을 올립니다. Grafana 파일 변경 후에는 Grafana 이미지만 다시 빌드합니다. 배포 뒤 Cloud Run 서비스가 Ready인지, 앱 UI/API가 200 응답인지, Firestore/GCS 쓰기와 trace 전송이 정상인지 확인합니다. Cloud Run 로그에서 실패 원인을 확인하고 코드를 수정한 뒤 해당 이미지를 다시 빌드/배포하여 동일 검증을 반복합니다.

### 질문 실행 중 빈 모델 응답 수정 기록 (2026-12-01)

- **증상:** ADK Dev UI는 열렸지만, 질문을 처리하고 도구 결과를 받은 후 `interactive_planner_agent`가 `MODEL_RETURNED_NO_CONTENT`를 반환하는 이벤트가 있었습니다. 검색·리포트 작성이 진행되어도 최종 대화 턴에서 이 오류가 보일 수 있었습니다.
- **변경:** `app/agent.py`의 최상위 `interactive_planner_agent`에 Gemini `thinking_level=MEDIUM`을 명시했습니다. 이 에이전트가 검색 계획 및 조사 파이프라인 도구를 이어 호출한 뒤 사용자에게 결과를 정리하는 작업을 안정적으로 수행하도록 reasoning 수준을 지정합니다.
- **배포:** 앱 Artifact Registry 이미지 태그 `app:otel-trace-log-v2`를 다시 빌드하고 Cloud Run `deep-search-workflow`에 배포했습니다. 배포 revision은 `deep-search-workflow-00003-khk`이며 트래픽 100%를 받습니다. 이미지 태그는 기존 Terraform 변수 값과 동일하게 유지했습니다.
- **검증:** 새 세션에서 질문 → 계획 생성 → 명시적 승인 → 검색·리포트 작성을 실행했습니다. 세션 이벤트 15개에서 `errorCode` 0건, 인용 리포트 출력 2개가 확인됐고, 로컬 전체 테스트 15개와 Playwright UI 스모크 테스트 1개도 통과했습니다.
- **참고:** 기존 세션에는 배포 전 오류 이벤트가 남아 있을 수 있습니다. 최신 버전을 확인할 때는 Dev UI에서 **New Session**을 누르거나 새 세션 URL을 사용하세요.

### 후속 빈 응답·OpenTelemetry 전송 보완 (2026-12-01)

- **빈 최종 응답:** thinking level을 `MEDIUM`으로 올린 뒤에도 Gemini가 가끔 빈 `STOP` 응답을 반환하는 경우가 확인됐습니다. `app/resilient_model.py`의 `GracefulGemini`가 해당 응답만 한 번 재시도하고, 다시 비면 ADK 오류 대신 한국어 안내를 반환합니다. 검색 자료가 요청한 수치나 사실을 뒷받침하지 못하면 보고서에 미확인으로 명시하고 임의의 값을 만들지 않도록 `report_composer` 지침도 강화했습니다.
- **OTel trace 권한:** ADK OTel은 Cloud Trace API가 아니라 Google Cloud Telemetry OTLP endpoint로 trace를 전송합니다. 런타임 서비스 계정에 `roles/telemetry.tracesWriter`가 빠져 있어 Terraform과 프로젝트 IAM 양쪽에 추가했습니다. 로그 전송에는 기존 `roles/logging.logWriter`를 사용합니다.
- **메트릭 제한:** `app/server.py` 시작 시 `trace_processors=1`, `log_processors=1`, `metrics=disabled`를 확인 로그로 남깁니다. OTel 메트릭 exporter는 계속 비활성화 상태입니다.
- **실제 확인:** revision `deep-search-workflow-00004-phs`에 트래픽 100%가 배정됐습니다. 질문 후 Cloud Trace API에서 28개 span trace를 확인했고 `invoke_agent`, `generate_content`, `deep_search.source_archive` 7개, `deep_search.report_persist` 1개가 들어 있었습니다. Cloud Logging에서도 `deep_search.source_archived`, `deep_search.source_archive_failed`, `deep_search.report_persisted` OTel 로그를 확인했습니다.
- **Google Cloud에서 보기:** [Cloud Trace Explorer](https://console.cloud.google.com/traces/explorer)에서 프로젝트를 선택하고 span 이름이나 Trace ID로 찾습니다. Trace Explorer의 Logs & Events 탭에서 같은 trace/span에 연결된 OTel 로그도 볼 수 있습니다. Grafana는 같은 trace/log 데이터를 보여주는 선택형 UI이며 필수는 아닙니다.
- **대화 보존 범위:** ADK 대화 세션 메타데이터·상태·이벤트는 Firestore `adk_sessions`와 세션별 `events` 하위 컬렉션에 저장됩니다. 같은 세션 URL의 `session` ID를 사용하면 앱 리비전 교체 뒤에도 이전 대화를 불러올 수 있습니다. 최종 연구 리포트는 기존처럼 `research_reports`, 검색 원문은 GCS에 각각 보관됩니다. Dev UI에서 새 세션을 만들면 별도 세션 ID가 발급되어 이전 대화와 분리됩니다.

### Firestore 세션 보존 및 에이전트 그래프 (2026-12-01)

- **세션 서비스 등록:** `app/services.py`가 ADK 서비스 레지스트리에 `firestore` URI scheme을 등록합니다. Cloud Run 컨테이너 실행 인수 `--session_service_uri firestore://adk_sessions`로 활성화하며, `roles/datastore.user`를 가진 기존 앱 런타임 서비스 계정을 그대로 사용합니다. 새 API나 별도 IAM 역할은 추가하지 않았습니다.
- **저장 구조:** `adk_sessions` 컬렉션 문서에는 앱 이름, 사용자 ID, 세션 ID, 세션 상태, 마지막 갱신 시각을 둡니다. 각 세션의 `events` 하위 컬렉션에는 이벤트 순번과 ADK Event JSON을 개별 문서로 기록합니다. 앱/사용자 범위 상태는 `adk_sessions_app_state`, `adk_sessions_user_state`에 분리합니다. 세션 문서에는 긴 대화의 이벤트를 넣지 않아 Firestore 1 MiB 문서 한도에 걸리지 않도록 했습니다. 세션 목록 API는 메타데이터만 조회하고, 선택한 세션의 이벤트를 열 때 불러옵니다. 이벤트와 세션 상태 스냅샷은 Firestore batch write로 함께 저장합니다.
- **개인정보와 보존:** 모델 입력/출력도 ADK 대화 이벤트로 세션 저장소에 남습니다. 현재 만료(TTL) 기간을 지정하지 않았으므로 Firestore에서 세션을 삭제하거나 별도 보존 정책을 적용하기 전까지 남습니다. public Dev UI와 API를 쓰는 현재 구성은 인증이 없으므로 외부 공개 URL을 제한 없이 공유하지 마세요.
- **그래프 표시:** Workflow의 LLM/함수 노드는 `node()`로 한 번씩 감싼 노드 인스턴스를 선언하고 여러 edge에서 같은 객체를 재사용합니다. Dev UI 그래프 응답은 `interactive_planner_agent`, `plan_generator`, `research_pipeline` Workflow와 `prepare_research`, `section_planner`, `section_researcher`, `research_evaluator`, `route_after_evaluation`, `enhanced_search_executor`, `report_composer_with_citations`를 한 흐름으로 표시합니다. Workflow 내부의 분기와 재검색 엣지도 포함합니다. Playwright 브라우저 검사는 로컬 ADK 서버만 실행하고 모델 질문은 보내지 않습니다.
- **검증:** Firestore 세션 API로 만든 이벤트가 별도 `FirestoreSessionService` 인스턴스에서 같은 세션 ID로 복구되는 것을 확인했습니다. 테스트용 세션은 검증 뒤 삭제했습니다. 로컬 전체 테스트 18개와 로컬 Playwright UI/그래프 스모크 테스트 1개가 통과했습니다.
- **배포:** 앱 이미지 `app:firestore-sessions-graph-v5`를 빌드하고 Cloud Run revision `deep-search-workflow-00010-jqj`에 100% 트래픽을 배정했습니다. 실제 Dev UI 그래프 API에서 전체 노드와 보완 검색/보고서 분기 엣지를 확인했습니다. Cloud Run revision label은 `session-store=firestore-v1`입니다. 앱과 LB의 공개 접속 URL은 그대로입니다.
- **이전 세션:** 이 revision 전의 세션은 메모리에서 실행됐기 때문에 당시 세션 이벤트가 Firestore로 이전되지 않았습니다. 새 세션부터 Firestore에 저장됩니다.

### Firestore 세션 생성 오류 수정 (2026-12-01)

- **증상 및 원인:** Dev UI에서 새 세션을 만들 때 `POST /apps/app/users/{user_id}/sessions`가 HTTP 500으로 실패했습니다. ADK 초기 state의 `__session_metadata__`가 Firestore 예약 필드명인데, 기존 세션 서비스가 state 맵을 중첩 필드로 저장해 Firestore가 `INVALID_ARGUMENT`를 반환했습니다.
- **수정:** `app/firestore_sessions.py`에서 세션·사용자·앱 state를 `state_values` 하위 컬렉션의 개별 문서로 저장합니다. 원본 state 키는 `state_key`, JSON 값은 `value_json` 필드에 담아 Firestore 필드명으로 해석되지 않게 했습니다.
- **배포:** 이미지 `app:session-create-fix-v1`을 Cloud Build로 빌드·push하고 Cloud Run revision `deep-search-workflow-00011-9pg`에 반영했습니다. 최신 revision이 Ready이며 트래픽 100%를 받습니다. `terraform/terraform.tfvars`의 앱 이미지도 이 태그로 갱신했습니다.
- **실서비스 확인:** `/dev-ui/` HTTP 200. 예약 키 `__session_metadata__`를 포함해 실제 세션 생성 HTTP 200, 세션 목록 조회 HTTP 200을 확인하고 임시 세션을 삭제했습니다. Vertex AI 질문은 실행하지 않았습니다.
- **로컬 UI 테스트:** 요청에 따라 Playwright 및 다른 로컬 테스트는 실행하지 않았습니다.

## 운영 제한과 비용

Cloud Run 앱 및 Grafana, 글로벌 외부 Load Balancer/IP, Cloud Build, Artifact Registry 저장, GCS 용량/요청, Firestore 읽기/쓰기/저장, Vertex AI 모델 및 Search grounding, Logging/Monitoring/Trace 사용은 과금될 수 있습니다. 공개 앱의 인증은 현재 구성하지 않았으므로 인터넷 누구나 질문 API와 UI를 사용할 수 있습니다. 운영 공개 전 사용자 인증과 요청 제한, HTTPS 도메인, 비용 예산/알림, GCS 원문 저장 정책, 리포트 개인정보 보존을 검토하세요.

Terraform `destroy`는 공개 서비스와 네트워크 리소스도 제거합니다. Firestore는 `ABANDON`이라 남고 GCS 버킷은 `force_destroy=false`라 비어 있지 않으면 삭제가 실패합니다. 데이터 삭제 여부를 확인한 뒤 별도로 처리하세요.
