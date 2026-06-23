"""NLP utility for thesignal backend.
Extracted from news_analyzer/rss_fetcher.py — same logic, same spaCy model.
Used by signal_pipeline to fill key_topics and companies without Groq.
"""
try:
    import spacy
    nlp = spacy.load("en_core_web_sm")
except OSError:
    nlp = None


def extract_nlp(title: str, description: str, language: str = "en") -> dict:
    """NLP extraction only for English articles.
    Non-English articles return empty structures."""
    empty = {"topics": [], "companies": [], "people": [], "locations": []}

    if language and not language.lower().startswith("en"):
        return empty

    if nlp is None:
        return empty

    text = ((title or "") + " " + (description or ""))[:1000]
    if not text.strip():
        return empty

    try:
        doc = nlp(text)
    except Exception:
        return empty

    topics, seen_topics = [], set()
    for chunk in doc.noun_chunks:
        topic = chunk.text.strip()
        if len(topic) > 3 and topic.lower() not in seen_topics:
            seen_topics.add(topic.lower())
            topics.append(topic)
        if len(topics) >= 10:
            break

    companies, seen_orgs = [], set()
    people, seen_people = [], set()
    locations, seen_locations = [], set()

    for ent in doc.ents:
        value = ent.text.strip()
        if len(value) < 3:
            continue
        if ent.label_ == "ORG":
            if value.lower() not in seen_orgs:
                seen_orgs.add(value.lower())
                companies.append(value)
        elif ent.label_ == "PERSON":
            if value.lower() not in seen_people:
                seen_people.add(value.lower())
                people.append(value)
        elif ent.label_ in ("GPE", "LOC"):
            if value.lower() not in seen_locations:
                seen_locations.add(value.lower())
                locations.append(value)

    return {
        "topics": topics[:10],
        "companies": companies[:5],
        "people": people[:5],
        "locations": locations[:5],
    }