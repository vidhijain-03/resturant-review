"""Aggregate-only recommendations with scoped, versioned database cache."""
import hashlib
import json
import logging
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from src.services.ai_client import ask_json, get_model
from src.prompt.recommendation_prompt import SYSTEM, PROMPT_VERSION

logger = logging.getLogger(__name__)
PRIORITIES = {'High': 0, 'Medium': 1, 'Opportunity': 2}
OWNERS = {'Business owner', 'Reputation OS team'}
FIELDS = ('priority', 'owner', 'title', 'reason', 'action', 'timeline', 'target', 'evidence')
METRICS = ('total_reviews', 'average_rating', 'positive_rate', 'response_rate', 'awaiting_response', 'negative', 'average_response_hours')
OUTLET_FIELDS = ('Outlet', 'Reviews', 'Average rating', 'Low ratings', 'Response rate (%)')
# Keep this aligned with your review classifier. Unknown labels are excluded.
TOPICS = set('waiting_time food_quality food_temperature service staff_behaviour staff_behavior hygiene cleanliness ambience pricing order_accuracy appointment_booking billing accessibility communication administrative_experience availability facilities parking other'.split())
MIN_ANALYZED_REVIEWS = 5
MIN_ANALYSIS_COVERAGE = 0.80
SENTIMENTS = {'positive', 'neutral', 'negative'}


def _decode(value):
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return value


def _number(value):
    return float(value) if isinstance(value, Decimal) else value


def build_payload(metrics, outlets, evidence_rows, business_type):
    facts = []
    def add(kind, value):
        facts.append({'id': f'E{len(facts)+1}', 'kind': kind, 'value': value})
    add('business_metrics', {k: _number(metrics[k]) for k in METRICS})
    for o in sorted(outlets, key=lambda x: str(x['Outlet'])):
        add('outlet_metrics', {k: _number(o[k]) for k in OUTLET_FIELDS})
    counts = Counter()
    critical = 0
    analyzed = 0
    invalid_topics = 0
    for row in evidence_rows:
        if row.get('analysis_status') != 'completed':
            continue
        analyzed += 1
        critical += row.get('severity') == 'critical'
        try:
            topics = _decode(row.get('topics'))
        except (ValueError, TypeError):
            topics = []
            invalid_topics += 1
        if not isinstance(topics, list):
            invalid_topics += 1
            continue
        seen = set()
        for item in topics:
            if not isinstance(item, dict):
                invalid_topics += 1
                continue
            topic, sentiment = item.get('topic'), item.get('sentiment')
            if not isinstance(topic, str) or not isinstance(sentiment, str):
                invalid_topics += 1
                continue
            topic = topic.strip().lower().replace(' ', '_')
            sentiment = sentiment.strip().lower()
            if topic not in TOPICS or sentiment not in SENTIMENTS:
                invalid_topics += 1
                continue
            seen.add((topic, sentiment))
        counts.update(seen)
    add('analysis_coverage', {'analyzed_reviews': analyzed, 'matching_reviews': metrics['total_reviews'], 'unanalyzed_reviews': metrics['total_reviews'] - analyzed, 'coverage_pct': round(100 * analyzed / metrics['total_reviews'], 2) if metrics['total_reviews'] else 0, 'critical_flagged_reviews': critical, 'ignored_topic_entries': invalid_topics})
    for sentiment in sorted(SENTIMENTS):
        ranked = sorted(((t, n) for (t, s), n in counts.items() if s == sentiment), key=lambda x: (-x[1], x[0]))
        for topic, count in ranked[:6]:
            add('topic_count', {'topic': topic, 'sentiment': sentiment, 'review_count': count})
    return {'business_type': 'clinic' if str(business_type).lower().strip() == 'clinic' else 'restaurant', 'evidence': facts}


def _valid(items, payload):
    if not isinstance(items, list) or not 1 <= len(items) <= 5:
        return None
    ids = {f['id'] for f in payload['evidence']}
    out = []
    for item in items:
        if not isinstance(item, dict) or set(item) != set(FIELDS):
            return None
        if any(not isinstance(item[k], str) or not item[k].strip() or len(item[k]) > 1200 for k in FIELDS[:-1]):
            return None
        if item['priority'] not in PRIORITIES or item['owner'] not in OWNERS:
            return None
        refs = item['evidence']
        if not isinstance(refs, list) or not refs or any(not isinstance(r, str) or r not in ids for r in refs):
            return None
        out.append({**item, 'evidence': list(dict.fromkeys(refs))})
    return sorted(out, key=lambda r: PRIORITIES[r['priority']])


def coverage_issue(coverage, evidence_count):
    """Return a safe explanation, or None when coverage is sufficient."""
    total = coverage['matching_reviews']
    analyzed = coverage['analyzed_reviews']
    if total != evidence_count or not 0 <= analyzed <= total:
        return 'Review counts changed or do not match. Refresh the dashboard.'
    if analyzed < MIN_ANALYZED_REVIEWS:
        return f'At least {MIN_ANALYZED_REVIEWS} analyzed reviews are required.'
    if analyzed / total < MIN_ANALYSIS_COVERAGE:
        return f'At least {MIN_ANALYSIS_COVERAGE:.0%} analysis coverage is required.'
    if coverage['ignored_topic_entries']:
        return 'Some completed reviews contain missing or invalid topic data. Check the stored analysis.'
    return None


def format_evidence(fact):
    """Convert validated source facts into readable text without another AI call."""
    kind, value = fact['kind'], fact['value']

    def number(v, suffix=''):
        return 'Not available' if v is None else f'{v:g}{suffix}'

    if kind == 'topic_count':
        topic = value['topic'].replace('_', ' ').capitalize()
        count = value['review_count']
        noun = 'review' if count == 1 else 'reviews'
        return f"{topic} — {count} {value['sentiment']} {noun} (analyzed reviews only)."
    if kind == 'analysis_coverage':
        text = (f"Analysis coverage: {value['analyzed_reviews']} of "
                f"{value['matching_reviews']} reviews ({value['coverage_pct']:.2f}%). "
                f"{value['unanalyzed_reviews']} not analyzed.")
        text += f" Critical-severity reviews among analyzed reviews: {value['critical_flagged_reviews']}."
        if value['ignored_topic_entries']:
            text += f" Invalid topic entries: {value['ignored_topic_entries']}."
        return text
    if kind == 'outlet_metrics':
        return (f"{value['Outlet']} — {value['Reviews']} reviews; "
                f"average rating: {number(value['Average rating'], '/5')}; "
                f"low ratings: {value['Low ratings']}; "
                f"response rate: {number(value['Response rate (%)'], '%')}.")
    if kind == 'business_metrics':
        return (f"Business overview — {value['total_reviews']} reviews; "
                f"average rating: {number(value['average_rating'], '/5')}; "
                f"positive ratings: {number(value['positive_rate'], '%')}; "
                f"response rate: {number(value['response_rate'], '%')}; "
                f"awaiting response: {value['awaiting_response']}; "
                f"low ratings: {value['negative']}; "
                f"average response time: {number(value['average_response_hours'], ' h')}.")
    raise ValueError('Unknown evidence kind.')


def generate(metrics, outlets, evidence_rows, business_type, sql, client_id, *, start_date, end_date, outlet_id=None, platform=None, allow_generate=False):
    """Return (recommendations, from_cache). Read cache on reruns; only call AI on request."""
    payload = build_payload(metrics, outlets, evidence_rows, business_type)
    coverage = next(f['value'] for f in payload['evidence'] if f['kind'] == 'analysis_coverage')
    issue = coverage_issue(coverage, len(evidence_rows))
    if issue:
        logger.info('AI recommendation eligibility: %s', issue)
        return None, False
    try:
        model = get_model()
        context = {'client_id': int(client_id), 'start_date': str(start_date), 'end_date': str(end_date), 'outlet_id': outlet_id, 'platform': platform, 'model': model, 'prompt_version': PROMPT_VERSION, 'payload': payload}
        key = hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        cached = sql.fetch_query('SELECT payload FROM recommendation_cache WHERE client_id=%s AND cache_key=%s AND expires_at > NOW()', (client_id, key))
        if cached is None:
            logger.warning('Recommendation cache read failed; check database schema and connection.')
            return None, False
        recs = None
        from_cache = False
        if cached:
            try:
                recs = _valid(_decode(cached[0]['payload']), payload)
            except (ValueError, TypeError, KeyError):
                recs = None
            from_cache = recs is not None
        if recs is None and allow_generate:
            raw = ask_json(SYSTEM, payload, model=model)
            recs = _valid(raw, payload)
            if recs is None:
                logger.warning('Gemini returned no valid recommendations; check provider logs and output validation.')
            if recs:
                ok = sql.execute_query('''INSERT INTO recommendation_cache
                    (client_id, cache_key, payload, model_name, prompt_version, expires_at)
                    VALUES (%s,%s,%s,%s,%s,DATE_ADD(NOW(), INTERVAL 24 HOUR))
                    ON DUPLICATE KEY UPDATE payload=%s, expires_at=DATE_ADD(NOW(), INTERVAL 24 HOUR)''',
                    (client_id, key, json.dumps(recs), model, PROMPT_VERSION, json.dumps(recs)))
                if not ok:
                    logger.warning('Recommendation cache write unsuccessful')
        if recs:
            facts = {f['id']: f for f in payload['evidence']}
            # Render source facts from Python, not model-generated evidence text.
            recs = [{**r, 'evidence': '\n'.join(format_evidence(facts[i]) for i in r['evidence']),
                     'evidence_facts': [facts[i] for i in r['evidence']]} for r in recs]
        return recs, from_cache
    except Exception as exc:
        logger.warning('AI recommendation unavailable: %s', type(exc).__name__)
        return None, False
