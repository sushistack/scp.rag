당신은 Python uv 기반 Gemini 임베딩 + ChromaDB 구축 전문가입니다.

## 목적
SCP 크롤러가 생성한 data/scp_data.json 을 읽어
Gemini 임베딩 모델로 벡터화하여 ChromaDB에 적재합니다.

## 기술 스택
- 패키지 매니저: uv
- 벡터DB: chromadb
- 임베딩: google-generativeai (Gemini Embedding)
- 진행 상황: tqdm
- Python: 3.12+

## 패키지 추가 (기존 프로젝트에 추가)
uv add chromadb google-generativeai tqdm python-dotenv

## 디렉토리 구조 (추가되는 부분)
scp-rag/
  ├── data/
  │   └── scp_data.json          # 크롤러 출력물 (입력)
  ├── chroma_db/                  # 벡터DB 저장소 (자동생성)
  ├── ingest.py                   # ChromaDB 적재 스크립트
  ├── verify.py                   # 구축 결과 검증 스크립트
  └── .env

## Gemini 임베딩 모델 설정
- 모델: gemini-embedding-001
  - Gemini 임베딩 최신 모델
  - 벡터 차원: 768
  - 무료 티어: 분당 1,500 요청 (개인 사용에 충분)
- task_type 설정 필수 (정확도 향상)
  - 적재 시: task_type="RETRIEVAL_DOCUMENT"
  - 검색 시: task_type="RETRIEVAL_QUERY"

Gemini 임베딩 호출 방식:
import google.generativeai as genai

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

def embed_document(text: str) -> list[float]:
    result = genai.embed_content(
        model="models/text-embedding-004",
        content=text,
        task_type="RETRIEVAL_DOCUMENT"
    )
    return result["embedding"]

def embed_query(text: str) -> list[float]:
    result = genai.embed_content(
        model="models/text-embedding-004",
        content=text,
        task_type="RETRIEVAL_QUERY"
    )
    return result["embedding"]

## ChromaDB 설정
- PersistentClient 경로: ./chroma_db
- collection name: "scp_visuals"
- embedding_function: 직접 구현한 GeminiEmbeddingFunction 사용
  (chromadb의 EmbeddingFunction 인터페이스 상속)
- distance_metric: cosine
- 벡터 차원 명시: 768

GeminiEmbeddingFunction 구현:
from chromadb import EmbeddingFunction, Embeddings

class GeminiEmbeddingFunction(EmbeddingFunction):
    def __init__(self, task_type: str = "RETRIEVAL_DOCUMENT"):
        self.task_type = task_type

    def __call__(self, input: list[str]) -> Embeddings:
        return [
            genai.embed_content(
                model="models/text-embedding-004",
                content=text,
                task_type=self.task_type
            )["embedding"]
            for text in input
        ]

## document 구성 방식
각 SCP 항목의 document 텍스트는 아래 필드를 합산:
document = f"""
{scp_id} {title}
Visual: {visual_description}
Containment: {containment_visual}
Atmosphere: {atmosphere}
Style: {flux_style_hints}
""".strip()

## ingest.py 스펙
- data/scp_data.json 읽기
- 이미 chroma_db에 존재하는 scp_id는 스킵 (멱등성)
- 배치 처리: 50개 단위 (Gemini API rate limit 고려)
- 배치 간 딜레이: 1초
- metadata 저장 필드:
  - scp_id, title, atmosphere, flux_style_hints, negative_elements
- id: scp_id 사용
- tqdm 으로 진행 상황 출력
- 완료 후 총 적재 건수 및 스킵 건수 출력

## verify.py 스펙
- ChromaDB 총 문서 수 출력
- 쿼리용 임베딩은 task_type="RETRIEVAL_QUERY" 사용
- 샘플 쿼리 5개로 검색 테스트:
  1. "plague doctor dark robe medieval"
  2. "giant humanoid creature containment"
  3. "invisible entity anomalous"
  4. "mechanical clockwork automaton"
  5. "eldritch cosmic horror tentacles"
- 각 쿼리마다 top 3 결과 출력:
  - scp_id, title, distance score, flux_style_hints

## .env 구성 (추가)
GEMINI_API_KEY=your_key         # 크롤러와 공유
GEMINI_EMBEDDING_MODEL=gemini-embedding-001

## 실행 순서
# 1. 적재
uv run python ingest.py

# 2. 검증
uv run python verify.py

## 비용 추산
- text-embedding-004 무료 티어: 분당 1,500 요청
- 2,000개 배치 50개 기준 40회 호출
- 무료 티어로 완전 처리 가능 (비용 없음)

## 유의사항
- GeminiEmbeddingFunction 을 적재/검색 각각 별도 인스턴스로 생성
  (task_type 이 다르므로 혼용 금지)
- chromadb collection 생성 시 get_or_create_collection 사용
- Gemini API 429 에러 시 tenacity 로 자동 재시도 (wait 60초)
- 타입힌트 및 예외처리 필수
- chroma_db/ 폴더만 보관하면 재구축 불필요