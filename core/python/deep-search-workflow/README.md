# Deep Search Workflow

Google ADK 기반 리서치 앱입니다. 사용자는 글로벌 HTTP Load Balancer를 거쳐 Cloud Run 앱에 접속하고, 앱은 Gemini와 Google Search grounding으로 조사한 뒤 보고서와 세션을 저장합니다.

## Google Cloud 구조

![Google Cloud 리소스와 권한 구조](docs/images/cloud-architecture.svg)

서비스 아이콘은 [Google Cloud 공식 아이콘 라이브러리](https://cloud.google.com/icons)에서 가져왔습니다.

앱은 Vertex AI, Firestore Native(`nam5`), 비공개 Cloud Storage를 사용합니다. OpenTelemetry trace와 앱 로그는 Cloud Trace 및 Cloud Logging으로 전달되고, Grafana Cloud Run 서비스에서도 조회할 수 있습니다.

## 배포된 화면

### 앱 사용 화면

![Cloud Run에 배포된 ADK 앱 화면](docs/images/deployed-app.png)

### Cloud Run 서비스 모니터링

Cloud Run 콘솔에서 요청 수와 지연 시간 등 앱 서비스 지표를 확인합니다.

![Cloud Run 서비스 모니터링 화면](docs/images/cloud-run-service.png)

### ADK Traces 탭

![앱에서 확인한 trace span](docs/images/adk-trace.png)

### Google Cloud Trace · OpenTelemetry

Cloud Run 앱의 OTel span을 Trace 탐색기에서 확인한 화면입니다.

![OpenTelemetry trace 탐색기](docs/images/otel-trace-explorer.png)

## 권한 요약

| 주체 | 범위와 역할 |
|---|---|
| 앱 런타임 서비스 계정 | 프로젝트: `roles/aiplatform.user`, `roles/datastore.user`, `roles/cloudtrace.agent`, `roles/telemetry.tracesWriter`, `roles/logging.logWriter`; 원문 버킷: `roles/storage.objectCreator` |
| Cloud Build 기본 Compute 서비스 계정 | 소스 버킷: `roles/storage.objectViewer`; Artifact Registry 저장소: `roles/artifactregistry.writer`; 프로젝트: `roles/logging.logWriter` |
| Grafana 서비스 계정 | 프로젝트: `roles/cloudtrace.user`, `roles/logging.viewer`, `roles/logging.viewAccessor`; 비밀번호 secret: `roles/secretmanager.secretAccessor` |
| 공개 접근 | 앱과 Grafana Cloud Run 서비스에 `allUsers` `roles/run.invoker`; Grafana 화면은 로그인 필요 |

외부 Load Balancer는 HTTP 80으로 동작합니다.

세부 구성은 [배포 운영 문서](docs/deployment-operations.md)를 참고하세요. [README.ko.md](README.ko.md)는 별도로 유지합니다.
