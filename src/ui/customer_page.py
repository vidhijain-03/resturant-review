import logging
import streamlit as st
from src.services.customer_review import CustomerReview

logger = logging.getLogger(__name__)
customer_review = CustomerReview()


def customer_review_page():

    # Get outlet ID from URL
    outlet_param = st.query_params.get("outlet")

    if not outlet_param:

        st.error("Invalid review link.")
        return

    try:

        outlet_id = int(outlet_param)

        if not 1 <= outlet_id <= 2147483647:
            raise ValueError

    except ValueError:

        st.error("Invalid outlet ID.")
        return

    # Fetch outlet information
    try:

        outlet = customer_review.get_outlet(outlet_id)

    except Exception:

        logger.exception("Unable to fetch outlet.")
        st.error("Unable to load the review page.")
        return

    if not outlet:

        st.error("This outlet is unavailable.")
        return

    # Center the review form
    left, center, right = st.columns([1, 2, 1])

    with center:

        st.title(outlet["company_name"])

        st.subheader(outlet["outlet_name"])

        st.caption(outlet["city"] or "")

        st.divider()

        success_key = f"review_submitted_{outlet_id}"

        # Display success page after submission
        if st.session_state.get(success_key):

            st.success("Thank you for your feedback!")

            st.balloons()

            st.write(
                "Your feedback helps us improve "
                "our service."
            )

            return

        with st.container(border=True):

            st.subheader("How was your experience?")

            st.write(
                "We value your feedback and would "
                "love to hear from you."
            )

            rating_labels = {
                1: "⭐",
                2: "⭐⭐",
                3: "⭐⭐⭐",
                4: "⭐⭐⭐⭐",
                5: "⭐⭐⭐⭐⭐"
            }

            with st.form("customer_review_form"):

                rating = st.radio(
                    "Rate your experience",
                    options=[1, 2, 3, 4, 5],
                    format_func=lambda x: rating_labels[x],
                    horizontal=True,
                    index=None
                )

                reviewer_name = st.text_input(
                    "Full Name (Optional)",
                    placeholder="Enter your name",
                    max_chars=255
                )

                review_text = st.text_area(
                    "Share your experience",
                    placeholder=(
                        "Tell us what you liked or "
                        "what we could improve..."
                    ),
                    height=150,
                    max_chars=2000
                )

                if outlet["business_type"] == "clinic":

                    st.caption(
                        "Please do not include medical "
                        "records or sensitive health "
                        "information in your feedback."
                    )

                submit = st.form_submit_button(
                    "Submit Review",
                    use_container_width=True,
                    type="primary"
                )

                if submit:

                    if rating is None:

                        st.warning(
                            "Please select a star rating."
                        )

                    else:

                        status, message = (
                            customer_review.submit_review(
                                outlet_id=outlet_id,
                                reviewer_name=reviewer_name,
                                rating=rating,
                                review_text=review_text
                            )
                        )

                        if status:

                            st.session_state[
                                success_key
                            ] = True

                            st.rerun()

                        else:

                            st.error(message)

        st.divider()

        st.markdown(
            """
            <p style="text-align:center; color:gray;">
                Powered by Reputation OS
            </p>
            """,
            unsafe_allow_html=True
        )



