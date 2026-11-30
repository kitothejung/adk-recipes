# Copyright 2025 Google LLC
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

import os
from dataclasses import dataclass
from pathlib import Path

import google.auth
from dotenv import load_dotenv

# app 폴더에 있는 .env 파일에서 환경 변수를 읽습니다.
env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path)

# 이 레시피는 Google Cloud의 Vertex AI만 사용합니다.
# GOOGLE_API_KEY가 환경에 남아 있어도 AI Studio로 전환하지 않습니다.
_, project_id = google.auth.default()
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id or "")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"


@dataclass
class ResearchConfiguration:
    """조사 에이전트가 사용할 모델과 실행 횟수를 보관하는 설정 클래스입니다.

    Attributes:
        critic_model: 조사 결과를 평가하고 보고서를 작성하는 데 사용할 모델 이름입니다.
        worker_model: 검색 계획을 만들고 자료를 조사하는 데 사용할 모델 이름입니다.
        max_search_iterations: 조사 결과가 부족할 때 추가 검색을 반복할 최대 횟수입니다.
    """

    critic_model: str = os.getenv("MODEL_NAME")  # type: ignore[assignment]
    worker_model: str = os.getenv("MODEL_NAME")  # type: ignore[assignment]
    # 무료 사용량이나 프로젝트 할당량을 넘지 않도록 기본 반복 횟수를 낮게 둡니다.
    # 값을 높이기 전에는 Google Cloud 프로젝트의 사용량 한도를 확인하세요.
    max_search_iterations: int = int(os.getenv("MAX_SEARCH_ITERATIONS", "2"))


config = ResearchConfiguration()
