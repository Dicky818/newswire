"""TF-IDF + cosine matching over title and lead; strictly greater than 0.80."""
from datetime import timedelta
from threading import RLock
import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from .models import News, RelatedSource, utcnow
from .database import write_lock
from .scraper import ScrapedArticle

WRITE_LOCK = RLock()

def comparison_text(title: str, content: str) -> str:
    paragraphs = [p.strip() for p in content.splitlines() if p.strip()]
    lead = paragraphs[0] if paragraphs else ''
    return re.sub(r'\s+',' ', f'{title}\n{lead[:1500]}').strip().lower()

class Deduplicator:
    def __init__(self, session: Session, threshold: float = 0.80):
        self.session, self.threshold = session, threshold
        cutoff = utcnow() - timedelta(hours=24)
        self.candidates = list(session.scalars(select(News).where(News.fetched_at >= cutoff).order_by(News.id).execution_options(populate_existing=True)))

    def match(self, title: str, content: str):
        if not self.candidates:
            return None, 0.0
        texts = [comparison_text(n.title,n.content) for n in self.candidates]
        texts.append(comparison_text(title,content))
        # Character n-grams work without a Chinese word-segmentation API/model.
        try:
            matrix = TfidfVectorizer(analyzer='char',ngram_range=(2,5),sublinear_tf=True).fit_transform(texts)
            similarities = cosine_similarity(matrix[-1],matrix[:-1]).ravel()
        except ValueError:
            return None, 0.0
        best = int(similarities.argmax())
        score = float(similarities[best])
        return (self.candidates[best] if score > self.threshold else None), score

    def ingest(self, article: ScrapedArticle):
        existing = self.session.scalar(select(RelatedSource).where(RelatedSource.url == article.url).execution_options(populate_existing=True))
        if existing:
            return {'action':'existing_url','news_id':existing.news_id,'url':article.url}
        # Original source is also unique, even if importing older data without source rows.
        original = self.session.scalar(select(News).where(News.url == article.url).execution_options(populate_existing=True))
        if original:
            self.session.add(RelatedSource(news_id=original.id,url=article.url,media_name=article.media_name))
            self.session.flush()
            return {'action':'existing_url','news_id':original.id,'url':article.url}
        matched, similarity = self.match(article.title,article.content)
        if matched:
            self.session.add(RelatedSource(news_id=matched.id,url=article.url,media_name=article.media_name))
            matched.updated_at = utcnow()
            self.session.flush()
            return {'action':'merged','news_id':matched.id,'similarity':round(similarity,6),'url':article.url}
        news = News(title=article.title,url=article.url,media_name=article.media_name,
                    content=article.content,content_origin=article.content_origin,
                    published_at=article.published_at,status='pending')
        self.session.add(news)
        self.session.flush()
        self.candidates.append(news)
        return {'action':'created','news_id':news.id,'url':article.url}

def ingest_articles(session: Session, articles: list[ScrapedArticle], threshold=0.80):
    with WRITE_LOCK:
        try:
            with write_lock(session):
                matcher = Deduplicator(session, threshold)
                results = [matcher.ingest(article) for article in articles]
                session.commit()
        except Exception:
            session.rollback()
            raise
    return results
