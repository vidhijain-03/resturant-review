"""Client-facing, read-only Streamlit dashboard."""
import logging
from collections import defaultdict
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from src.services.business_dashboard import BusinessDashboard, summarize
from src.services.recommendation_service import RecommendationService
from src.services import ai_recommendations

logger = logging.getLogger(__name__)


def _fmt(value, suffix='', decimals=1):
    return '—' if value is None else f'{value:.{decimals}f}{suffix}'


def _group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return groups


def _safe_csv(value):
    # Prevent spreadsheet formula interpretation of user-entered outlet names.
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def business_dashboard(user):
    st.title('Business Overview')
    st.caption('Reputation analytics · Read-only client workspace')

    if not isinstance(user, dict) or user.get('role') != 'client':
        st.error('Client access required.')
        return

    today = date.today()
    with st.container(border=True):
        filters = st.columns([1, 2, 1])
        period = filters[0].selectbox('Period', ['Last 7 days', 'Last 30 days', 'Last 90 days', 'Custom'], index=1)
        if period == 'Custom':
            dates = filters[1].date_input('Date range', (today - timedelta(days=29), today), max_value=today)
            if not isinstance(dates, (tuple, list)) or len(dates) != 2:
                st.info('Select a start and end date.')
                return
            start, end = dates
        else:
            days = int(period.split()[1])
            start, end = today - timedelta(days=days-1), today
            filters[1].caption(f'{start:%d %b %Y} – {end:%d %b %Y}')
        filters[2].button('Refresh', width='stretch')

    try:
        data = BusinessDashboard().get_dashboard_data(user, start, end)
    except PermissionError:
        st.error('You are not authorized to view this business.')
        return
    except ValueError as exc:
        st.warning(str(exc))
        return
    except Exception:
        logger.exception('Business dashboard query failed.')
        st.error('Unable to load business analytics. Please try again.')
        return

    st.subheader(data['business']['company_name'])
    st.caption(f"Business type: {data['business']['business_type']}")
    all_rows = data['rows']
    if not all_rows:
        st.info('No active outlets are available for this business.')
        return

    outlets = {r['outlet_id']: f"{r['outlet_name']} · {r['city'] or 'City not set'} (#{r['outlet_id']})" for r in all_rows}
    f1, f2 = st.columns(2)
    selected = f1.selectbox('Outlet', [None, *outlets], format_func=lambda v: 'All outlets' if v is None else outlets[v])
    outlet_rows = [r for r in all_rows if selected is None or r['outlet_id'] == selected]
    platforms = sorted({r['platform'] or 'Unknown' for r in outlet_rows if r['total_reviews']})
    platform = f2.selectbox('Platform', [None, *platforms], format_func=lambda v: 'All platforms' if v is None else v)
    rows = [r for r in outlet_rows if platform is None or (r['total_reviews'] and (r['platform'] or 'Unknown') == platform)]
    m = summarize(rows)
    with st.container(border=True):
        st.subheader('Reputation snapshot')
        a, b, c, d = st.columns(4)
        a.metric('Active outlets in scope', len({r['outlet_id'] for r in outlet_rows}))
        b.metric('Total reviews', m['total_reviews'])
        c.metric('Average rating', _fmt(m['average_rating'], ' / 5'))
        d.metric('Positive reviews', _fmt(m['positive_rate'], '%'))
        a, b, c, d = st.columns(4)
        a.metric('Response rate', _fmt(m['response_rate'], '%'))
        b.metric('Awaiting response', m['awaiting_response'])
        c.metric('Low-rating reviews', m['negative'])
        d.metric('Avg. response time', _fmt(m['average_response_hours'], ' h'))
        st.caption('Sentiment uses rating: 4–5 positive, 3 neutral, 1–2 negative. Response rate and time use currently published replies for reviews received in the selected dates.')

    if m['total_reviews'] == 0:
        st.info('No reviews match the selected filters. Outlets without reviews are included in the comparison below.')
    else:
        left, right = st.columns(2)
        with left:
            st.subheader('Customer satisfaction')
            st.bar_chart(pd.DataFrame({'Reviews': [m['positive'], m['neutral'], m['negative']]}, index=['Positive', 'Neutral', 'Negative']))
        with right:
            st.subheader('Rating distribution')
            st.bar_chart(pd.DataFrame({'Reviews': [m[f'rating_{i}'] for i in range(1, 6)]}, index=[str(i) + ' star' for i in range(1, 6)]))
        st.subheader('Review trends')
        daily = _group([r for r in rows if r['review_date'] is not None], 'review_date')
        records = []
        for day in pd.date_range(start, end):
            s = summarize(daily.get(day.date(), []))
            records.append({'Date': day, 'Reviews': s['total_reviews'], 'Average rating': s['average_rating']})
        trend = pd.DataFrame(records).set_index('Date')
        left, right = st.columns(2)
        with left:
            st.caption('Daily review volume')
            st.bar_chart(trend[['Reviews']])
        with right:
            st.caption('Daily average rating (days without reviews are blank)')
            st.line_chart(trend[['Average rating']])
        left, right = st.columns(2)
        with left:
            st.subheader('Response performance')
            other = m['awaiting_response'] - m['pending'] - m['drafts']
            st.bar_chart(pd.DataFrame({'Reviews': [m['responded'], m['drafts'], m['pending'], other]}, index=['Published', 'Draft', 'Pending', 'Other / incomplete']))
            st.caption(f"Average response time uses {m['timed_responses']} published replies with valid timestamps.")
        with right:
            st.subheader('Review sources')
            sources = defaultdict(int)
            for r in rows:
                if r['total_reviews']:
                    sources[r['platform'] or 'Unknown'] += int(r['total_reviews'])
            st.bar_chart(pd.DataFrame({'Reviews': sources}))

    st.subheader('Outlet performance')
    grouped = _group(rows, 'outlet_id')
    comparison = []
    for oid in dict.fromkeys(r['outlet_id'] for r in outlet_rows):
        s = summarize(grouped.get(oid, []))
        comparison.append({'Outlet ID': oid, 'Outlet': outlets[oid], 'Reviews': s['total_reviews'],
                           'Average rating': s['average_rating'], 'Low ratings': s['negative'],
                           'Response rate (%)': s['response_rate'], 'Awaiting response': s['awaiting_response']})
    frame = pd.DataFrame(comparison).sort_values(['Average rating', 'Reviews'], ascending=[False, False], na_position='last')
    for column in ['Average rating', 'Response rate (%)']:
        frame[column] = pd.to_numeric(frame[column], errors='coerce').round(2)
    st.dataframe(frame, hide_index=True, width='stretch')
    export = frame.copy()
    export['Outlet'] = export['Outlet'].map(_safe_csv)
    st.download_button('Download outlet report (CSV)', export.to_csv(index=False).encode('utf-8-sig'),
                       file_name=f'outlet_performance_{start}_{end}.csv', mime='text/csv')

    st.subheader('Business insights')
    # Minimum review threshold avoids overinterpreting a handful of ratings.
    eligible = [r for r in comparison if r['Reviews'] >= 5]
    if len(eligible) >= 2:
        best = max(eligible, key=lambda r: (r['Average rating'], r['Reviews']))
        worst = min(eligible, key=lambda r: (r['Average rating'], -r['Reviews']))
        st.success(f"Highest-rated eligible outlet: {best['Outlet']} ({best['Average rating']:.1f}/5, {best['Reviews']} reviews).")
        if worst['Average rating'] < best['Average rating']:
            st.info(f"Lowest-rated eligible outlet: {worst['Outlet']} ({worst['Average rating']:.1f}/5). Review its customer feedback for improvement opportunities.")
    else:
        st.caption('Outlet rankings require at least two outlets with five or more reviews each in the selected scope.')
    if m['awaiting_response']:
        st.info(f"{m['awaiting_response']} reviews have no published reply yet. Drafts are not counted as published.")
    if m['negative']:
        st.info(f"{m['negative']} reviews received one or two stars. These are low-rating reviews, not necessarily open complaint tickets.")
    if m['total_reviews'] and not m['negative'] and not m['awaiting_response']:
        st.success('No low-rating reviews or unpublished replies in the selected scope.')
    st.caption('These insights are calculated from review metrics. Optional AI recommendations below use aggregate data only.')


    st.divider()
    st.subheader('Recommended Next Steps')
    st.caption('Suggested actions based on the selected dates, outlets and platforms. Timelines and targets are recommendations, not assigned tasks or service commitments.')
    requested = st.button('Generate AI recommendations', type='primary')
    recommendations, cached = None, False
    issue = None
    try:
        service = BusinessDashboard()
        evidence = service.get_evidence(user, start, end, selected, platform)
        payload = ai_recommendations.build_payload(m, comparison, evidence, data['business']['business_type'])
        coverage = next(f['value'] for f in payload['evidence'] if f['kind'] == 'analysis_coverage')
        analyzed = coverage['analyzed_reviews']
        total = coverage['matching_reviews']
        st.caption(f'Analysis coverage: {analyzed}/{total} matching reviews ({coverage["coverage_pct"]:.2f}%).')
        issue = ai_recommendations.coverage_issue(coverage, len(evidence))
        if not issue and analyzed < total:
            st.caption('Partial analysis: topic and risk insights cover analyzed reviews only; rating and response metrics cover all matching reviews.')
        with st.spinner('Checking recommendations...' if requested else 'Loading recommendations...'):
            recommendations, cached = ai_recommendations.generate(
                m, comparison, evidence, str(data['business']['business_type'] or ''),
                sql=service.sql, client_id=data['business']['client_id'],
                start_date=start, end_date=end, outlet_id=selected, platform=platform,
                allow_generate=requested,
            )
    except Exception as exc:
        logger.warning('Unable to load AI recommendations: %s', type(exc).__name__)
        issue = 'Unable to retrieve or process recommendation data.'
    if recommendations:
        st.caption('AI-generated from aggregate metrics and analyzed topics. Review before acting.' + (' (cached)' if cached else ''))
    else:
        if requested:
            st.info((issue or 'Gemini generation or cache access was unsuccessful. Check server logs and configuration.') + ' Showing rule-based suggestions.')
        recommendations = RecommendationService.generate(
            m, comparison, business_type=str(data['business']['business_type'] or ''),
            all_platforms=platform is None,
        )
        st.caption('Rule-based recommendations from rating and response metrics.')
    if not recommendations:
        st.info('Not enough matching data to recommend actions. Try a broader date range or all platforms.')
    for owner in ('Business owner', 'Reputation OS team'):
        items = [r for r in recommendations if r['owner'] == owner]
        if not items:
            continue
        st.markdown(f'**{owner} — suggested actions**')
        for item in items:
            with st.container(border=True):
                st.caption(f"{item['priority']} priority" if item['priority'] != 'Opportunity' else 'Growth opportunity')
                st.text(item['title'])
                st.text(item['reason'])
                st.markdown('**Recommended action**')
                st.text(item['action'])
                st.text(f"Suggested timeline: {item['timeline']}")
                st.text(f"Success target: {item['target']}")
                if item.get("evidence"):
                    with st.expander("Supporting evidence", expanded=True):
                        facts = item.get("evidence_facts") or []
                        if not facts:
                            st.text(item["evidence"])
                        for fact in facts:
                            kind, value = fact['kind'], fact['value']
                            if kind == 'outlet_metrics':
                                st.text(value['Outlet'])
                                a, b, c = st.columns(3)
                                a.metric('Average rating', _fmt(value['Average rating'], ' / 5'))
                                b.metric('Low ratings', f"{value['Low ratings']}/{value['Reviews']}")
                                c.metric('Response rate', _fmt(value['Response rate (%)'], '%'))
                            elif kind != 'topic_count':
                                st.text(ai_recommendations.format_evidence(fact))
                        topic_facts = [f for f in facts if f['kind'] == 'topic_count']
                        if topic_facts:
                            st.caption('Topic mentions by sentiment (analyzed reviews only)')
                            topic_data = pd.DataFrame([
                                {'Topic': f['value']['topic'].replace('_', ' ').capitalize(),
                                 'Sentiment': f['value']['sentiment'].capitalize(),
                                 'Reviews': f['value']['review_count']}
                                for f in topic_facts
                            ])
                            st.bar_chart(topic_data, x='Topic', y='Reviews', color='Sentiment', horizontal=True, stack=False)
                            for fact in topic_facts:
                                st.text(ai_recommendations.format_evidence(fact))
                            st.caption('One review may mention multiple topics; counts are not additive.')
    st.caption("Recommendations identify possible improvement areas; they do not establish root causes or verify reported incidents.")
