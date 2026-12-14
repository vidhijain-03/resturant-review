import logging
import streamlit as st
from src.services.customer_review import CustomerReview

logger = logging.getLogger(__name__)


@st.fragment(run_every="30s")
def public_reviews_section(outlet_id, company_name):
    """Read from MySQL on every refresh; never generate AI replies here."""
    st.subheader("Customer Reviews")
    st.caption("Latest 50 shared reviews · automatically refreshes every 30 seconds")
    st.button("Refresh reviews", key=f"refresh_reviews_{outlet_id}", width="content")
    try:
        reviews = CustomerReview().get_public_reviews(outlet_id)
    except Exception:
        logger.exception("Unable to load public reviews for outlet %s", outlet_id)
        st.warning("Reviews are temporarily unavailable.")
        return
    if not reviews:
        st.info("No public reviews yet.")
        return

    average = sum(r["rating"] for r in reviews) / len(reviews)
    col1, col2 = st.columns(2)
    col1.metric("Recent public reviews", len(reviews))
    col2.metric("Average of recent ratings", f"{average:.1f} / 5")
    for review in reviews:
        with st.container(border=True):
            st.markdown("**Customer**")
            st.caption(str(review["reviewed_at"]))
            rating = int(review["rating"])
            st.write("⭐" * rating + f"  ({rating}/5)")
            st.text(review["review_text"] or "Rating only")
            with st.container(border=True):
                st.text(f"Response from {company_name}")
                if review.get("published_response"):
                    st.text(review["published_response"])
                else:
                    st.caption("Awaiting a published response.")


def customer_review_page():
    outlet_param = st.query_params.get("outlet")
    try:
        outlet_id = int(outlet_param)
        if not 1 <= outlet_id <= 2147483647:
            raise ValueError
    except (TypeError, ValueError):
        st.error("Invalid review link.")
        return

    # Instantiate per run rather than sharing a connection-owning helper
    # across public Streamlit sessions.
    try:
        customer_review = CustomerReview()
        outlet = customer_review.get_outlet(outlet_id)
    except Exception:
        logger.exception("Unable to fetch outlet.")
        st.error("Unable to load the review page.")
        return
    if not outlet:
        st.error("This outlet is unavailable.")
        return

    is_restaurant = str(outlet["business_type"] or "").strip().lower() == "restaurant"
    # main.py already uses centered layout, so do not nest narrow columns.
    st.title(outlet["company_name"])
    st.subheader(outlet["outlet_name"])
    st.caption(outlet["city"] or "")
    st.divider()

    success_key = f"review_submitted_{outlet_id}"
    submitted = st.session_state.get(success_key)
    if submitted:
        st.success("Thank you for your feedback!")
        if isinstance(submitted, dict):
            with st.container(border=True):
                st.caption("Your review · visible to you in this session")
                st.text(submitted["reviewer_name"])
                st.write("⭐" * submitted["rating"])
                st.text(submitted["review_text"] or "Rating only")
                st.caption("Shared anonymously in the review feed." if submitted.get("is_public") else "Your review is not displayed publicly.")
            with st.container(border=True):
                st.text(f"Response from {outlet['company_name']}")
                if submitted.get("reply"):
                    st.caption("AI-generated response")
                    st.text(submitted["reply"])
                else:
                    st.caption("Automated acknowledgement")
                    st.write("Thank you for sharing your feedback. We appreciate your time.")
    else:
        with st.container(border=True):
            st.subheader("How was your experience?")
            st.write("We value your feedback and would love to hear from you.")
            with st.form(f"customer_review_form_{outlet_id}"):
                rating = st.radio(
                    "Rate your experience", options=[1, 2, 3, 4, 5],
                    format_func=lambda x: "⭐" * x, horizontal=True, index=None,
                )
                reviewer_name = st.text_input("Full Name (Optional)", max_chars=255)
                review_text = st.text_area(
                    "Share your experience", placeholder="Tell us about your experience...",
                    height=150, max_chars=2000,
                )
                allow_public = False
                if is_restaurant:
                    st.caption("Feedback may be processed by AI. Do not include personal, payment or health details, including names in your review text.")
                    allow_public = st.checkbox("Allow my rating and review to be displayed publicly without my name.", value=False)
                else:
                    st.caption("Your feedback is private. Please do not include medical records or sensitive health information.")
                submit = st.form_submit_button("Submit Review", width="stretch", type="primary")
                if submit:
                    if rating is None:
                        st.warning("Please select a star rating.")
                    else:
                        with st.spinner("Saving feedback and preparing a response..."):
                            status, response = customer_review.submit_review(
                                outlet_id=outlet_id, reviewer_name=reviewer_name,
                                rating=rating, review_text=review_text, allow_public=allow_public,
                            )
                        if status:
                            st.session_state[success_key] = response
                            st.rerun()
                        else:
                            st.error(response)

    # Deliberately outside the submitted/form branches: other reviews
    # are visible both before and after the customer submits feedback.
    if is_restaurant:
        st.divider()
        public_reviews_section(outlet_id, outlet["company_name"])
    st.divider()
    st.caption("Powered by Reputation OS")
