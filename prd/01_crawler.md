당신은 Python uv 기반 SCP 위키 크롤러 구축 전문가입니다.

## 목적
SCP Foundation 영문 위키(scp-wiki.wikidot.com)에서 평점 상위 2,000개 항목의
시각 데이터를 수집하여 data/scp_data.json 으로 저장합니다.

## 기술 스택
- 패키지 매니저: uv
- HTTP: httpx (async)
- HTML 파싱: beautifulsoup4
- LLM 추출: google-generativeai (Gemini)
- 진행 상황: tqdm
- 재시도: tenacity
- Python: 3.12+

## 프로젝트 초기화
uv add httpx beautifulsoup4 google-generativeai tqdm tenacity python-dotenv

## 디렉토리 구조
scp-rag/
  ├── data/
  │   ├── scp_data.json          # 최종 출력
  │   ├── scp_id_list.json       # 평점 상위 2000개 ID 목록 (중간 저장)
  │   └── raw/                   # 항목별 원문 캐시 (재크롤링 방지)
  │       └── SCP-049.txt
  ├── crawler/
  │   ├── __init__.py
  │   ├── id_collector.py        # 평점 상위 2000개 ID 수집
  │   ├── page_fetcher.py        # 개별 SCP 페이지 원문 수집
  │   └── visual_extractor.py   # Gemini 기반 시각 데이터 추출
  ├── main.py                    # 전체 파이프라인 실행
  ├── .env
  └── pyproject.toml

## 수집 파이프라인 (3단계)

### Step 1: id_collector.py
- Wikidot API 우선 시도
  - endpoint: http://www.scp-wiki.net/system:page-tags/tag/scp
  - Wikidot API: ajax-module-connector.php (ListPages 모듈)
  - 파라미터: order=rating desc, limit=2000
  - 응답에서 scp_id, title, rating 추출
- Wikidot API 실패 시 HTML 파싱 폴백
  - https://scp-wiki.wikidot.com/scp-series (시리즈 목록 페이지들)
  - 별도 평점 정렬 페이지: https://scp-wiki.wikidot.com/top-rated-pages-this-month 등 참고
- 결과: data/scp_id_list.json 저장
  [{"scp_id": "SCP-049", "title": "The Plague Doctor", "rating": 2400}, ...]

### Step 2: page_fetcher.py
- scp_id_list.json 읽어서 각 항목 원문 수집
- 요청 URL: https://scp-wiki.wikidot.com/{scp_id.lower()}
- Wikidot API 우선 (page.getOne 메서드로 raw 텍스트 획득)
- 실패 시 HTML 직접 파싱 폴백
  - #page-content div 추출
  - HTML 태그 제거 후 순수 텍스트만 저장
- 캐시 처리: data/raw/{scp_id}.txt 존재하면 재요청 생략
- 요청 딜레이: 1.5초 (서버 부하 방지)
- 재시도: tenacity @retry (max 3회, wait 5초)
- 실패 항목은 별도 failed_ids.json 에 기록 후 계속 진행

### Step 3: visual_extractor.py
- data/raw/ 의 각 텍스트 파일을 Gemini에 전달
- 배치: API 호출은 동시 5개로 제한 (asyncio.Semaphore)
- 이미 추출된 항목은 scp_data.json 에 있으면 스킵

Gemini 클라이언트 초기화:
import google.generativeai as genai

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel(
    model_name=os.getenv("GEMINI_MODEL", "gemini-3-flash-preview"),
    generation_config=genai.GenerationConfig(
        response_mime_type="application/json"  # JSON 응답 강제
    )
)

LLM 프롬프트:
"""
아래는 SCP 문서 원문입니다.
이미지 생성(FLUX 모델)에 필요한 시각 정보만 추출해서 JSON으로 반환하세요.
JSON 외 다른 텍스트는 절대 출력하지 마세요.

출력 형식:
{
  "scp_id": "SCP-049",
  "title": "The Plague Doctor",
  "visual_description": "외형, 크기, 색상, 재질 등 시각적 묘사 (2~3문장)",
  "containment_visual": "격리 시설의 시각적 요소 (1~2문장)",
  "atmosphere": "영문 분위기 키워드 5개 이내, 콤마 구분",
  "flux_style_hints": "FLUX 프롬프트용 영문 키워드 (10개 이내, 콤마 구분)",
  "negative_elements": "이미지에 포함되면 안 되는 요소 (영문, 5개 이내)"
}

SCP 문서:
{raw_text}
"""

## 출력 스키마 (data/scp_data.json)
[
  {
    "scp_id": "SCP-049",
    "title": "The Plague Doctor",
    "visual_description": "...",
    "containment_visual": "...",
    "atmosphere": "clinical horror, medieval, dark, isolated, eerie",
    "flux_style_hints": "black robed figure, plague doctor mask, long beak, leather gloves, dark hallway",
    "negative_elements": "bright colors, modern clothing, happy expression, sunlight"
  }
]

## main.py 스펙
- 단계별 실행 가능하도록 CLI 인자 지원
  - uv run python main.py --step 1   # ID 수집만
  - uv run python main.py --step 2   # 원문 수집만
  - uv run python main.py --step 3   # LLM 추출만
  - uv run python main.py            # 전체 실행
- 각 단계 완료 후 진행 상황 요약 출력

## .env 구성
GEMINI_API_KEY=your_key
GEMINI_MODEL=gemini-3-flash-preview

## 비용 추산 (Gemini 기준)
- gemini-3-flash-preview  기준
- 항목당 평균 입력 1,000 토큰 + 출력 200 토큰
- 2,000개 기준 약 $0.1~0.2 수준 (Claude/GPT 대비 저렴)

## 유의사항
- 모든 단계는 멱등성 보장 (중단 후 재실행 가능)
- 각 단계 결과물은 중간 파일로 저장하여 단계 간 독립성 유지
- raw/ 캐시 덕분에 LLM 추출 재시도 시 재크롤링 불필요
- Wikidot API 실패 시 폴백 전환은 자동으로 처리, 로그에 기록
- response_mime_type="application/json" 으로 JSON 파싱 오류 최소화
- Gemini rate limit 초과 시 tenacity 로 자동 재시도(지수 백오프) (429 에러 처리)
- 타입힌트 및 예외처리 필수
- 반드시 평점 순으로 정렬하여 상위 2000개에 대해서만 수행한다.