# Cloud Run 배포와 저장소 구성

서비스별 상세 설정, IAM 권한, Cloud Build 문제 해결, 전체 배포 순서와 로컬 Playwright 테스트는 [deployment-operations.md](deployment-operations.md)를 참고하세요.

이 구성은 ADK API와 Web UI를 Cloud Run에 배포하고, 외부 HTTP Load Balancer와 고정 IP를 연결합니다. Cloud Storage 버킷, Firestore Native 데이터베이스, Grafana 대시보드 서비스, 전용 런타임 서비스 계정도 만듭니다.

## 포함된 구성

- **Cloud Run**: `Dockerfile`로 빌드한 ADK API 서버와 기본 Web UI(`--with_ui`), Vertex AI 및 저장소 접근용 전용 서비스 계정. 대화형 세션은 ADK 기본 메모리 저장소를 쓰므로 세션의 생명 주기는 Cloud Run 인스턴스에 종속됩니다. 단일 인스턴스로 제한합니다.
- **외부 접속**: Cloud Run `allUsers` 호출 권한과 글로벌 외부 Application Load Balancer. `terraform output load_balancer_url`이 `http://<IP>` 주소를 돌려줍니다. 기본은 HTTP입니다. 실제 사용자 데이터가 오가는 운영 배포에는 도메인을 연결하고 HTTPS 인증서를 구성하세요.
- **Cloud Storage**: 비공개 원문 보관 버킷. Public Access Prevention과 Uniform Bucket-Level Access가 켜지고, 기본 보존 기간은 365일입니다.
- **Firestore**: Native 모드의 `(default)` 데이터베이스. 삭제 시 데이터 보존(`ABANDON`)을 기본으로 합니다.
- **GCS 원문 보관**: grounding metadata의 공개 HTTPS 원문을 최대 5 MiB까지 가져와 비공개 버킷에 저장합니다. 비공개·예약 IP, HTTP 주소, 5 MiB 초과 응답은 거부하고 Firestore 문서에 보관 결과를 남깁니다.
- **Firestore 리포트**: 최종 인용 보고서, 조사 계획, 출처 메타데이터와 GCS URI를 `research_reports` 컬렉션에 기록합니다.
- **Firestore 세션**: ADK 대화 세션의 상태/메타데이터를 `adk_sessions` 컬렉션에, 각 이벤트를 세션 문서의 `events` 하위 컬렉션에 저장합니다. 재배포 뒤에도 기존 `session` ID를 열어 대화 이벤트를 복구합니다. 앱·사용자 상태도 별도 보조 컬렉션에 저장합니다.
- **Dev UI 에이전트 그래프**: `interactive_planner_agent`에서 계획 생성과 승인된 조사를 거쳐 조사·평가·보완 검색·보고서 작성으로 이어지는 내부 노드와 분기 엣지를 한 그래프에 표시합니다.
- **관측성**: `google-adk[otel-gcp]`와 전용 실행 래퍼가 ADK·모델·도구 span 및 OTel 로그를 Cloud Trace/Logging에 보냅니다. GCS 원문 보관과 Firestore 저장에도 span을 추가합니다. 주기적 OTel 메트릭 내보내기는 꺼 두었고, 프롬프트와 응답 본문은 span에 넣지 않습니다. [Cloud Trace Explorer](https://console.cloud.google.com/traces/explorer)에서 직접 볼 수 있습니다.
- **Grafana (선택)**: Cloud Run에서 로그인 보호된 Grafana를 띄우고 Google Cloud Trace, Cloud Logging 데이터 소스와 `docs/grafana-dashboard.json`을 구성합니다. Cloud Trace Explorer가 있으므로 Grafana는 OTel 조회에 필수는 아닙니다. CPU·메모리·요청률 metrics는 Grafana에서 조회하지 않습니다.

## 배포

요구 사항: 결제가 활성화된 GCP 프로젝트, 로그인된 Google Cloud CLI, Terraform 1.5 이상, Cloud Build 실행 권한. Firestore 위치는 생성 후 바꿀 수 없으므로 기존 데이터베이스와 같은 위치를 지정하세요.

```powershell
gcloud auth login
gcloud auth application-default login
# terraform.tfvars에 project_id와 이미지 URI를 입력합니다.
terraform -chdir=terraform init
terraform -chdir=terraform apply -target=google_project_service.apis -target=google_artifact_registry_repository.images -var-file=terraform.tfvars
gcloud builds submit . --tag us-central1-docker.pkg.dev/YOUR_PROJECT_ID/deep-search-workflow/app:latest --project YOUR_PROJECT_ID --region us-central1 --quiet
gcloud builds submit . --config cloudbuild-grafana.yaml --substitutions=_IMAGE=us-central1-docker.pkg.dev/YOUR_PROJECT_ID/deep-search-workflow/grafana:latest --project YOUR_PROJECT_ID --region us-central1 --quiet
terraform -chdir=terraform plan -var-file=terraform.tfvars
terraform -chdir=terraform apply -var-file=terraform.tfvars
terraform -chdir=terraform output
terraform -chdir=terraform output
```

배포 완료 후 `load_balancer_url`은 외부 HTTP Load Balancer 주소이고 `app_url`은 HTTPS가 적용된 Cloud Run 직접 주소입니다. 둘 다 ADK Web UI를 제공합니다. 서비스와 Grafana는 공개 호출이 가능하며 Grafana는 로그인 암호로 보호됩니다. ADK API 자체에는 사용자 인증 계층이 없으므로 이 설정은 임시 테스트용으로만 사용하고, 운영 전에 IAP 또는 별도 인증 프록시와 사용량·비용 제한을 추가하세요.

## 원문과 리포트 저장 연동

Terraform이 관리하는 원문 버킷 이름은 `${project_id}-${name}-sources`로 고정됩니다. 같은 프로젝트, 서비스 이름, Terraform state로 재배포하면 기존 버킷을 계속 사용합니다. Cloud Build는 별도 `${PROJECT_ID}_cloudbuild` 임시 버킷을 사용하며, 각 빌드가 timestamp가 붙은 새 소스 아카이브 객체를 올립니다. 이는 앱 원문 보관 버킷을 새로 만드는 동작이 아닙니다.

Terraform은 비공개 GCS 버킷과 Firestore Native `(default)` 데이터베이스를 만듭니다. 검색기 grounding metadata에서 얻은 출처 URL은 공개 HTTPS만 허용하고, DNS가 사설·예약 IP로 해석되면 저장하지 않습니다. 리다이렉트도 같은 검사를 하며 다운로드는 15초와 5 MiB 제한을 적용합니다. 원본 응답 바이트를 `sources/<session-hash>/<source-id>-<url-hash>` 객체로 저장하고 SHA-256, content type, 원문 URL, 보관 실패 유형을 리포트에 남깁니다. 로그에는 전체 원문 URL이나 본문을 기록하지 않습니다.

보고서 작성이 끝나면 `research_reports` 컬렉션에 보고서 마크다운, 승인된 조사 계획, 사용자/세션 ID, 출처와 GCS URI, 생성 시각, SHA-256을 기록합니다. Firestore 쓰기 실패는 요청 오류로 돌려 저장 실패를 숨기지 않습니다. 각 Firestore 문서는 1 MiB 제한보다 충분히 작게 유지해야 합니다. `(default)` 데이터베이스가 이미 다른 위치에 있으면 `firestore_location`을 그 위치와 일치시켜야 하며, 생성 후 위치는 바꿀 수 없습니다.

원문 수집은 접근 가능한 공개 자료만 대상으로 하고, HTTPS만 허용하며, 응답 크기/시간 제한과 사설 IP 차단을 적용하세요. robots.txt, 사이트 이용 약관, 저작권 및 문서별 접근 제한을 확인해야 합니다. 가능하면 전체 HTML 대신 본문 텍스트와 메타데이터를 저장하고 출처 URL을 함께 보관하세요.

## 계측 및 Grafana

ADK의 OpenTelemetry 내보내기는 Cloud Trace와 Cloud Logging으로 갑니다. Cloud Run 요청, ADK agent/model/tool 실행, 커스텀 GCS 원문 저장, Firestore 세션 이벤트/상태 저장과 최종 리포트 저장을 추적합니다. 로그에서 요청 오류와 소스 보관 실패를 확인하고, trace에서는 모델·검색 단계별 지연과 앱 저장 작업을 확인합니다. `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false`로 프롬프트·응답 본문은 trace에 넣지 않습니다.

Terraform은 Grafana OSS를 별도 Cloud Run 서비스에 배포하며 Google Cloud Trace/Logging 데이터 소스와 `docs/grafana-dashboard.json`을 자동 구성합니다. Grafana 로그인 계정은 `admin`이고 암호는 Secret Manager에서 읽습니다. 암호는 Terraform state에도 있으므로 `terraform/terraform.tfstate`를 저장소에 추가하거나 공유하지 마세요. 암호를 확인하려면 다음을 실행합니다.

~~~powershell
terraform -chdir=terraform output -raw grafana_admin_password
~~~

대시보드는 질문 처리에서 생긴 OTel trace/log를 확인하는 방법을 안내합니다. Cloud Run 기본 CPU·메모리·요청 지표는 자동 수집되지만 Grafana에서는 조회하지 않습니다. Google 문서에 따르면 fully managed Cloud Run 지표 ingestion은 무료입니다. OTel 앱 메트릭 exporter는 비활성화해 주기적인 exporter batch가 없습니다. Trace와 로그의 저장·조회, Cloud Run 리소스, GCS, Firestore, Cloud Build, 외부 Load Balancer 비용은 별도로 발생할 수 있습니다.

질문 단계별 분석은 Trace Explore에서 agent/model/tool span과 `deep_search.source_archive`, `deep_search.report_persist`를 확인하고, Logs Explore에서 같은 Trace ID의 로그를 여세요. 프롬프트와 응답 본문은 trace/log에 기록하지 마세요. 필요한 경우 리포트 접근 자체를 별도 인증으로 보호하세요.

## 제거

```powershell
terraform -chdir=terraform destroy -var-file=terraform.tfvars
```

Storage 버킷의 `force_destroy`는 꺼져 있고 Firestore 삭제 정책은 `ABANDON`입니다. 데이터를 지우려면 리소스 삭제 전에 보존 정책을 검토하고 별도로 정리하세요. Cloud Run과 외부 IP/LB는 과금될 수 있습니다.
