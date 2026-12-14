import logging
import streamlit as st
from src.services.customer_review import CustomerReview

logger = logging.getLogger(__name__)


def reviews_page(user):
    st.caption('Latest 100 reviews across your authorized active outlets.')
    try:
        reviews = CustomerReview().get_reviews(user)
    except PermissionError:
        st.error('You do not have permission to view reviews.')
        return
    except Exception:
        logger.exception('Unable to load review dashboard.')
        st.error('Unable to load reviews.')
        return
    if not reviews:
        st.info('No reviews received yet.')
        return
    cols = st.columns(3)
    cols[0].metric('Loaded reviews', len(reviews))
    cols[1].metric('Pending / draft', sum(r['response_status'] != 'responded' for r in reviews))
    cols[2].metric('Average rating', f"{sum(r['rating'] for r in reviews) / len(reviews):.1f}")
    status = st.selectbox('Response status', ['All', 'pending', 'draft', 'responded'])
    for r in reviews:
        if status != 'All' and r['response_status'] != status:
            continue
        with st.container(border=True):
            st.text(f"{r['company_name']} · {r['outlet_name']}")
            st.caption(f"{r['platform']} · {r['reviewed_at']} · {r['response_status'].title()}")
            st.write('⭐' * r['rating'])
            st.text(r['reviewer_name'] or 'Anonymous')
            st.text(r['review_text'] or 'Rating only')
            if r['published_response']:
                st.caption('Published response')
                st.text(r['published_response'])
            elif r['response_draft']:
                st.caption('Response draft · not published')
                st.text(r['response_draft'])
            else:
                st.caption('Awaiting response')
