# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""조사 계획을 세우고, 자료를 찾아 종합 보고서를 만드는 Deep Search 에이전트입니다."""

import os
from pathlib import Path

from dotenv import load_dotenv

# .env 파일이 있으면 설정값을 읽습니다. Cloud Run이나 GKE 같은 운영 환경에서는
# 플랫폼이 이미 설정값을 제공하므로 .env 파일이 없어도 정상입니다.
load_dotenv(Path(__file__).parent / ".env")

# 이 레시피는 Vertex AI만 사용합니다. gcloud ADC 인증에서 프로젝트 ID를
# 가져오며, GOOGLE_CLOUD_PROJECT를 지정한 경우에는 그 값을 유지합니다.
import google.auth

_, project_id = google.auth.default()
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id or "")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"

# 에이전트는 불러오는 순간 환경 변수를 읽습니다. 따라서 위에서 환경 설정을
# 먼저 마친 다음 에이전트를 불러와야 합니다.
from app.agent import root_agent  # noqa: E402
