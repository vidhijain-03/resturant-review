
import streamlit as st
import re
import logging
import pandas as pd
from src.services.auth import Authentication
from src.ui.customer_page import customer_review_page
from src.ui.reviews_page import reviews_page
from src.ui.business_dashboard import business_dashboard

logger = logging.getLogger(__name__)

is_customer_link = "outlet" in st.query_params

st.set_page_config(
    page_title="Share your feedback" if is_customer_link else "Reputation OS",
    page_icon="⭐" if is_customer_link else "🛡️",
    layout="centered" if is_customer_link else "wide",
    initial_sidebar_state="collapsed",
)

if is_customer_link:
    customer_review_page()
    st.stop()  

auth = Authentication()


# Initialize session state

if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if "user" not in st.session_state:
    st.session_state.user = None


def login_page():

    st.subheader("Welcome Back")

    st.caption(
        "Sign in to your Reputation OS workspace."
    )

    with st.form("login_form"):

        email = st.text_input(
            "Email Address",
            placeholder="Enter your email"
        )

        password = st.text_input(
            "Password",
            type="password",
            placeholder="Enter your password"
        )

        submit = st.form_submit_button(
            "Login",
            width="stretch",
            type="primary"
        )

        if submit:

            if not email.strip() or not password:
                st.warning("Please enter all fields.")
                return

            status, response = auth.login(
                email,
                password
            )

            if status:

                st.session_state.authenticated = True
                st.session_state.user = response

                st.rerun()

            else:

                st.error(response)


def register_page():

    st.subheader("Create Account")

    st.caption(
        "Register your business with Reputation OS."
    )

    with st.form("registration_form"):

        full_name = st.text_input("Full Name")

        company_name = st.text_input(
            "Company / Chain Name"
        )

        business_type = st.selectbox(
            "Business Type",
            ["Restaurant", "Clinic"]
        )

        email = st.text_input("Email Address")

        password = st.text_input(
            "Password",
            type="password"
        )

        confirm_password = st.text_input(
            "Confirm Password",
            type="password"
        )

        st.markdown("**Your outlets**")
        st.caption("Add one row per outlet. Use the + at the bottom for more.")
        outlets_df = st.data_editor(
            pd.DataFrame([{"Outlet Name": "", "City": "", "Address": ""}]),
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            key="register_outlets",
        )

        submit = st.form_submit_button(
            "Register",
            width="stretch",
            type="primary"
        )

        if submit:

            if not all([
                full_name.strip(),
                company_name.strip(),
                email.strip(),
                password,
                confirm_password
            ]):
                st.warning("Please enter all fields.")
                return

            if not re.fullmatch(
                r"[^@\s]+@[^@\s]+\.[^@\s]+",
                email.strip()
            ):
                st.error("Enter a valid email address.")
                return

            if len(password) < 6:
                st.error(
                    "Password must contain at least "
                    "6 characters."
                )
                return

            if password != confirm_password:
                st.error("Passwords do not match.")
                return

            status, message = auth.register(
                full_name=full_name.strip(),
                company_name=company_name.strip(),
                business_type=business_type.lower(),
                email=email,
                password=password,
                outlet = outlets_df
            )

            if status:
                st.success(message)
                st.info("Please login to continue.")

            else:
                st.error(message)


def authentication_page():

    st.markdown(
        """
        <h1 style="text-align:center;">
            🛡️ Reputation OS
        </h1>

        <p style="text-align:center; color:gray;">
            Review. Respond. Resolve.
        </p>
        """,
        unsafe_allow_html=True
    )

    left, center, right = st.columns([1, 1.3, 1])

    with center:

        with st.container(border=True):

            login_tab, register_tab = st.tabs(
                ["Login", "Register"]
            )

            with login_tab:
                login_page()

            with register_tab:
                register_page()


def dashboard():

    user = st.session_state.user
    if not user or not isinstance(user[0], dict):
        st.session_state.clear()
        st.rerun()
    is_client = user[0].get("role") == "client"

    with st.sidebar:

        st.title("Reputation OS")

        st.write(user[0]["full_name"])
        st.caption(user[0]["company_name"] or "Platform Team")

        st.divider()

        menu = st.radio(
            "Navigation",
            ["Dashboard"] if is_client else [
                "Dashboard", "Outlets", "Reviews", "Complaints", "Reports"
            ]
        )

        st.divider()

        if st.button(
            "Logout",
            width="stretch"
        ):

            st.session_state.clear()
            st.rerun()

    if is_client:
        business_dashboard(user[0])
        return

    st.title(menu)

    if menu == "Dashboard":

        st.write(
            f"Welcome, {user[0]['full_name']}!"
        )

        st.info(
            f"Workspace: "
            f"{user[0]['company_name'] or 'Platform'}"
        )

        col1, col2, col3, col4 = st.columns(4)

        col1.metric("Total Outlets", "—")
        col2.metric("Total Reviews", "—")
        col3.metric("Pending Complaints", "—")
        col4.metric("Average Rating", "—")

        st.caption(
            "Dashboard metrics will be connected "
            "in the next module."
        )

    elif menu == "Reviews":
        reviews_page(user[0])

    else:

        st.info(f"{menu} module is under development.")

# Application entry point

if st.session_state.authenticated:
    dashboard()

else:
    authentication_page()
