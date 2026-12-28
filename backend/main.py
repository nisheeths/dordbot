from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import os
from pathlib import Path

from backend.models.schemas import CfpRequest, AnalyzeResponse, RecommendRequest, RecommendResponse
from backend.services.decompose import decompose_cfp
from backend.services.vector_store import FaissStore
from backend.services.embed import TfidfEmbedder, SemanticEmbedder, load_embedder
from backend.services.pdf_text import extract_pdf_text, persist_cfp_text


app = FastAPI(title="CfP Team Matcher")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA_DIR = Path("backend/data")
# Which saved index to search:
#   1. DORDBOT_INDEX_DIR if it is set (for example the old word-counting index, to compare)
#   2. otherwise the meaning (semantic) index in backend/data_semantic, if it has been built
#   3. otherwise the original word-counting index in backend/data
SEMANTIC_DIR = Path("backend/data_semantic")
_env_dir = os.environ.get("DORDBOT_INDEX_DIR")
if _env_dir:
    INDEX_DIR = Path(_env_dir)
elif (SEMANTIC_DIR / "embedder.json").exists():
    INDEX_DIR = SEMANTIC_DIR
else:
    INDEX_DIR = DATA_DIR
CACHE_DIR = DATA_DIR / "cfp_cache"

store = FaissStore()
embedder = TfidfEmbedder()  # placeholder; replaced at startup by the one named in the label


@app.on_event("startup")
def startup_event():
    global embedder
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    store.load(str(INDEX_DIR))
    embedder = load_embedder(INDEX_DIR)  # same number maker that built the index
    if isinstance(embedder, SemanticEmbedder):
        embedder.encode(["warm up"])  # load the model now, so a problem shows at startup
    print("DordBot search ready:", type(embedder).__name__, "| index:", INDEX_DIR)


@app.get("/healthz")
def healthz():
    return {"ok": True, "indexed": len(store.metadata), "embedder": type(embedder).__name__}


@app.post("/cfp/analyze", response_model=AnalyzeResponse)
def analyze_cfp(req: CfpRequest):
    elements = decompose_cfp(req.text)
    return AnalyzeResponse(work_elements=elements)


@app.post("/recommend", response_model=RecommendResponse)
def recommend(req: RecommendRequest):
    from backend.services.match import recommend_team

    return recommend_team(req, store, embedder)


@app.post("/cfp/upload")
async def upload_cfp(file: UploadFile = File(...)):
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    res = extract_pdf_text(data)
    if res.chars < 20:
        raise HTTPException(status_code=400, detail="No extractable text detected; please OCR or trim to textual sections")
    persist_cfp_text(CACHE_DIR, res, meta={"filename": file.filename, "content_type": file.content_type})
    preview = res.text[:800]
    return {"cfp_id": res.sha256, "pages": res.pages, "chars": res.chars, "preview": preview}


@app.post("/recommend/pdf", response_model=RecommendResponse)
async def recommend_from_pdf(file: UploadFile = File(...), top_k: int = 3, min_similarity: float = 0.25):
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    res = extract_pdf_text(data)
    if res.chars < 20:
        raise HTTPException(status_code=400, detail="No extractable text detected; please OCR or trim to textual sections")
    # Go through the regular recommend flow using extracted text
    from backend.models.schemas import RecommendRequest as RR
    req = RR(text=res.text, top_k=top_k, min_similarity=min_similarity)
    from backend.services.match import recommend_team
    return recommend_team(req, store, embedder)
