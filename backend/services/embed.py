from sklearn.feature_extraction.text import TfidfVectorizer
import json
from pathlib import Path
from typing import List, Optional
import numpy as np

# The "meaning" model. Other people trained it on a huge amount of text. It is
# downloaded once, then reused. Every text becomes 384 numbers.
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class TfidfEmbedder:
    def __init__(self):
        self.vectorizer: Optional[TfidfVectorizer] = None

    def fit(self, corpus: List[str]):
        self.vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            max_df=0.9,
            min_df=1,
            strip_accents="unicode",
        )
        self.vectorizer.fit(corpus)

    def encode(self, texts: List[str]) -> np.ndarray:
        if self.vectorizer is None:
            raise RuntimeError("TF-IDF vectorizer is not fitted")
        m = self.vectorizer.transform(texts)
        return m.astype(np.float32).toarray()


class SemanticEmbedder:
    """Turns text into numbers that capture meaning, not just shared words.

    It has the same two actions as TfidfEmbedder (fit and encode), so the rest of
    the code can use either one.
    """

    def __init__(self, model_name: str = DEFAULT_MODEL):
        self.model_name = model_name
        self._model = None  # loaded the first time it is needed

    def fit(self, corpus: List[str]):
        # Nothing to learn here: the model is already trained.
        pass

    def encode(self, texts: List[str]) -> np.ndarray:
        if self._model is None:
            # Imported here, so the old word-counting setup still runs without this library.
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(self.model_name)
        vectors = self._model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


def load_embedder(index_dir):
    """Create the number maker that built the saved index in `index_dir`.

    It reads the label file (embedder.json). An index with no label is an old
    word-counting index, so it is treated as one.
    """
    index_dir = Path(index_dir)
    label_path = index_dir / "embedder.json"
    label = {"type": "tfidf"}
    if label_path.exists():
        label = json.loads(label_path.read_text(encoding="utf-8"))

    if label.get("type") == "semantic":
        return SemanticEmbedder(label.get("model") or DEFAULT_MODEL)

    embedder = TfidfEmbedder()
    vectorizer_path = index_dir / "tfidf_vectorizer.joblib"
    if vectorizer_path.exists():
        from joblib import load
        embedder.vectorizer = load(str(vectorizer_path))
    return embedder
