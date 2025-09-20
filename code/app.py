import streamlit as st
from auth import send_SMS_verification_code
from essay import submit_essay, get_user_essays
from accounting import get_balance, charge_user, ensure_initial_trial_credits
from db import create_or_update_user, get_user_by_phone
from datetime import datetime
import os
import html
import plotly.express as px
import pandas as pd
import base64

st.set_page_config(page_title="Writing Analyzer", layout="wide", initial_sidebar_state="expanded")


def display_analysis_results(analysis, essay_text):
    """Display analysis results in a structured format"""
    score_cols = st.columns(4)

    criteria = ['grammar', 'lexical', 'coherence', 'task_response']
    criteria_names = ['Grammar', 'Lexical Resource', 'Coherence & Cohesion', 'Task Response']

    for i, (criterion, name) in enumerate(zip(criteria, criteria_names)):
        with score_cols[i]:
            if criterion in analysis and isinstance(analysis[criterion], dict):
                score = analysis[criterion].get('band_score', 'N/A')
                st.metric(name, f"{score}" if score != 'N/A' else 'N/A')
            else:
                st.metric(name, 'N/A')

    # Detailed analysis for each criterion
    tabs = st.tabs(["📝 Grammar", "📚 Lexical Resource", "🔗 Coherence & Cohesion", "🎯 Task Response"])

    for i, (tab, criterion, name) in enumerate(zip(tabs, criteria, criteria_names)):
        with tab:
            if criterion in analysis and isinstance(analysis[criterion], dict):
                criterion_data = analysis[criterion]
                display_criterion_analysis(criterion_data, name, essay_text)
            else:
                st.warning(f"No {name.lower()} analysis available.")


def display_criterion_analysis(data, criterion_name, essay_text):
    """Render a minimal, focused view for the new analysis schema only."""

    # Optional criterion label (from payload) shown as caption if differs from tab name
    payload_criterion = data.get('criterion')
    if payload_criterion and str(payload_criterion).lower() not in str(criterion_name).lower():
        st.caption(str(payload_criterion))

    # Top row: Band + Justification
    col1, col2 = st.columns([1, 3])
    with col1:
        score = data.get('band_score', 'N/A')
        st.metric("Band", f"{score}" if score != 'N/A' else 'N/A')
    with col2:
        justification = data.get('justification')
        if justification:
            st.markdown("**Justification**")
            st.write(justification)

    # Strengths
    strengths = data.get('strengths') or []
    if strengths:
        st.markdown("**Strengths**")
        for s in strengths:
            if isinstance(s, dict) and s:
                st.write(f"• {list(s.values())[0]}")
            else:
                st.write(f"• {s}")

    # Errors & Corrections displayed on the essay
    items = data.get('errors_and_corrections') or []
    if items:
        st.markdown("**Reviewed Essay**")

        # Create a list of replacements to apply to the essay text
        replacements = []
        for it in items:
            if not isinstance(it, dict):
                continue

            error_text = it.get('error')
            issue = it.get('issue')
            correction = it.get('correction')

            if error_text:
                # Prepare the tooltip content
                tooltip_title = f"Issue: {html.escape(str(issue))}\nCorrection: {html.escape(str(correction))}"

                # Create the highlighted HTML span
                highlighted_error = f'<span class="highlighted-error" title="{tooltip_title}">{html.escape(error_text)}</span>'

                # Add to replacements list
                replacements.append((error_text, highlighted_error))

        # Apply the replacements to the essay text
        # To avoid nested replacements, we do this sequentially. A more robust solution might be needed for overlapping errors.
        annotated_essay = html.escape(essay_text)
        for error, highlighted in replacements:
            annotated_essay = annotated_essay.replace(html.escape(error), highlighted, 1)

        # Display the annotated essay
        st.markdown(f'<div class="annotated-essay">{annotated_essay}</div>', unsafe_allow_html=True)

def display_dashboard(essays):
    """Display dashboard with task score and error trend plots for all essays"""

    if not essays:
        st.info("No essays found. Submit your first essay to see your progress!")
        return

    # Prepare data for plotting
    essay_data = []
    error_data = []
    criteria = ['grammar', 'lexical', 'coherence', 'task_response']
    criteria_names = ['Grammar', 'Lexical Resource', 'Coherence & Cohesion', 'Task Response']

    for i, essay in enumerate(essays):
        analysis = essay.get('analysis', {})
        essay_num = i + 1

        for criterion, name in zip(criteria, criteria_names):
            if criterion in analysis and isinstance(analysis[criterion], dict):
                # Data for scores
                score = analysis[criterion].get('band_score')
                if score and score != 'N/A':
                    try:
                        score_float = float(score)
                        essay_data.append({
                            'Essay': f'Essay {essay_num}',
                            'Criterion': name,
                            'Score': score_float,
                            'Date': essay.get('created_at', datetime.now()).strftime('%Y-%m-%d') if isinstance(essay.get('created_at'), datetime) else "Unknown"
                        })
                    except (ValueError, TypeError):
                        pass

                # Data for errors
                errors = analysis[criterion].get('errors_and_corrections', [])
                num_errors = len(errors) if errors else 0
                error_data.append({
                    'Essay': f'Essay {essay_num}',
                    'Criterion': name,
                    'Error Count': num_errors,
                })


    if essay_data:
        df_scores = pd.DataFrame(essay_data)
        df_errors = pd.DataFrame(error_data)

        # Create two columns for charts
        col1, col2 = st.columns(2)

        with col1:
            # Line chart showing progress over time
            st.subheader("📈 Score Progression")
            fig_line = px.line(df_scores, x='Essay', y='Score', color='Criterion',
                               title='Score Progression by Criterion',
                               markers=True, height=400)
            fig_line.update_layout(yaxis_range=[0, 9])
            st.plotly_chart(fig_line, use_container_width=True)

        with col2:
            # Line chart showing error trends over time
            st.subheader("📉 Error Trends")
            fig_errors = px.line(df_errors, x='Essay', y='Error Count', color='Criterion',
                                 title='Number of Issues by Criterion',
                                 markers=True, height=400)
            st.plotly_chart(fig_errors, use_container_width=True)

    else:
        st.info("No scoring data available for visualization. Complete essay analyses will appear here.")


def get_image_as_base64(path):
    """Convert image to base64 string for embedding in HTML"""
    if not os.path.exists(path):
        return None
    with open(path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode()


def embed_enamad_badge():
    """Embed Enamad trust seal at the bottom of the page if available."""
    enamad_path = os.path.join(os.path.dirname(__file__), 'Enamad')
    try:
        with open(enamad_path, 'r', encoding='utf-8') as f:
            html = f.read()
        st.markdown("""
        <div style="margin-top: 40px; display: flex; justify-content: center;">
            {html}
        </div>
        """.format(html=html), unsafe_allow_html=True)
    except Exception:
        # Silently ignore if the file is missing
        pass


# ----------------------
# Session state initialization
# ----------------------
if 'authenticated' not in st.session_state:
    st.session_state.authenticated = False
if 'phone' not in st.session_state:
    st.session_state.phone = None
if 'sms_code' not in st.session_state:
    st.session_state.sms_code = None
if 'pending_phone' not in st.session_state:
    st.session_state.pending_phone = None
if 'current_page' not in st.session_state:
    st.session_state.current_page = 'dashboard'
if 'analyzing' not in st.session_state:
    st.session_state.analyzing = False
if 'analysis_complete' not in st.session_state:
    st.session_state.analysis_complete = False

# ----------------------
# Persistent auth via URL token
# ----------------------
params = st.query_params
if not st.session_state.authenticated:
    token = params.get("auth")
    if isinstance(token, list):
        token = token[0]
    if token:
        user = get_user_by_phone(token)
        if user:
            st.session_state.authenticated = True
            st.session_state.phone = token


# ----------------------
# Authentication flow via SMS
# ----------------------
if not st.session_state.authenticated:
    st.title("🔐 Login / ثبت نام")

    phone_input = st.text_input("Mobile Number (e.g., 09xxxxxxxxx)")
    send_code = st.button("Send Verification Code")

    if send_code and phone_input:
        code = send_SMS_verification_code(phone_input)
        if code:
            st.session_state.sms_code = str(code)
            st.session_state.pending_phone = phone_input
            st.success("Verification code sent via SMS.")
        else:
            st.error("Failed to send verification code. Please try again.")

    if st.session_state.sms_code:
        code_input = st.text_input("Enter the code you received")
        if st.button("Verify"):
            if code_input.strip() == st.session_state.sms_code:
                st.session_state.authenticated = True
                st.session_state.phone = st.session_state.pending_phone
                # Persist auth via URL token
                if st.session_state.phone is not None:
                    st.query_params["auth"] = st.session_state.phone
                st.success("Authenticated successfully.")
            else:
                st.error("Invalid verification code.")

# If not authenticated yet, show only auth UI and footer
if not st.session_state.authenticated:
    embed_enamad_badge()
    st.stop()

# ----------------------
# Post-auth: ensure user exists and has names
# ----------------------
phone = st.session_state.phone
user_doc = get_user_by_phone(str(phone)) if phone else None

if not user_doc:
    # Create a minimal user document
    if phone:
        create_or_update_user(str(phone), {'phone': str(phone)})
    user_doc = get_user_by_phone(str(phone)) if phone else None

first_name = (user_doc or {}).get('first_name') or ''
last_name = (user_doc or {}).get('last_name') or ''

if not first_name.strip() or not last_name.strip():
    st.header("👤 Complete Your Profile")
    fn = st.text_input("First Name", value=first_name)
    ln = st.text_input("Last Name", value=last_name)
    if st.button("Save Profile"):
        if fn.strip() and ln.strip():
            create_or_update_user(str(phone), {
                'first_name': fn.strip(),
                'last_name': ln.strip(),
            })
            st.success("Profile updated.")
        else:
            st.warning("Please provide both first and last names.")
    # Show footer and stop until names are set
    embed_enamad_badge()
    st.stop()

# Ensure initial trial credits exist for this phone
ensure_initial_trial_credits(phone, initial_credits=2)

# Get user data and essays
user_doc = get_user_by_phone(str(phone)) if phone else {}
first = user_doc.get('first_name', 'User')
essays = get_user_essays(phone)
balance = get_balance(phone)

# ----------------------
# AVATAR-BASED SIDEBAR NAVIGATION
# ----------------------

# Define navigation sections with their corresponding avatars
NAVIGATION_SECTIONS = {
    'Dashboard': 'dashboard',
    'Submit Essay': 'submit',
    'Essay History': 'history',
    'Account': 'wallet',
    'Support': 'support'
}

# Add CSS for avatar navigation
st.markdown("""
<style>
    section[data-testid="stSidebar"] div[data-testid="stVerticalBlock"] { padding-top: 1.5rem; }
    .sidebar-header { font-size: 1.3rem; font-weight: 700; margin-bottom: 1rem; color: #4b4b4b; text-align: center; }
    .sidebar-welcome { font-size: 0.9rem; margin-bottom: 0.7rem; color: #5a5a5a; font-weight: 500; text-align: center;}
    .sidebar-divider { margin: 1rem 0; border-top: 1px solid #e0e0e0; }

    /* Icon-only Clickable Navigation Link */
    .nav-link {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 0.5rem;
        border-radius: 1rem;
        margin: 0.5rem auto;
        width: 75px;
        height: 75px;
        text-decoration: none;
        transition: background-color 0.2s ease-in-out;
        cursor: pointer;
    }
    .nav-link:hover {
        background-color: #F0F2F6;
    }
    .nav-link.selected {
        background-color: #e0e0e0;
    }
    .nav-link img {
        width: 50px;
        height: 50px;
        object-fit: contain;
    }

    /* Account info styling */
    .account-info {
        background: #f8f9fa;
        border-radius: 8px;
        padding: 0.8rem;
        margin: 1rem 0;
        text-align: center;
    }
    .credits-display {
        font-size: 1.1rem;
        font-weight: 600;
        color: #2e7d32;
    }
</style>
""", unsafe_allow_html=True)

# Handle URL-based navigation
params = st.query_params
if params.get("page"):
    page_param = params.get("page")
    if isinstance(page_param, list):
        page_param = page_param[0]

    # Map page parameter to internal page names
    page_mapping = {
        'Dashboard': 'dashboard',
        'Submit Essay': 'submit',
        'Essay History': 'history',
        'Account': 'wallet',
        'Support': 'support'
    }

    if page_param in page_mapping:
        # Only reset states if we're actually changing pages
        if st.session_state.current_page != page_mapping[page_param]:
            st.session_state.current_page = page_mapping[page_param]
            st.session_state.analyzing = False
            st.session_state.analysis_complete = False

# --- SIDEBAR RENDERING ---
with st.sidebar:
    st.markdown('<div class="sidebar-header">Writing Analyzer</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="sidebar-welcome">Welcome, {first}!</div>', unsafe_allow_html=True)

    # Account info display
    st.markdown(f'''
    <div class="account-info">
        <div class="credits-display">Credits: {balance}</div>
    </div>
    ''', unsafe_allow_html=True)

    st.markdown('<div class="sidebar-divider"></div>', unsafe_allow_html=True)

    # --- CLICKABLE AVATAR-ONLY NAVIGATION MENU ---
    nav_html = ""
    auth_token = st.session_state.get('phone', '')

    for page_title, avatar_key in NAVIGATION_SECTIONS.items():
        # Determine current page for selection highlighting
        current_page_map = {
            'dashboard': 'Dashboard',
            'submit': 'Submit Essay',
            'history': 'Essay History',
            'wallet': 'Account',
            'support': 'Support'
        }

        is_selected = (current_page_map.get(st.session_state.current_page) == page_title)
        selected_class = "selected" if is_selected else ""

        # Get avatar image
        avatar_path = os.path.join(os.path.dirname(__file__), '..', 'avatars', f'{avatar_key}.png')
        base64_image = get_image_as_base64(avatar_path) if os.path.exists(avatar_path) else None

        img_tag = f'<img src="data:image/png;base64,{base64_image}">' if base64_image else "❓"

        href = f"?auth={auth_token}&page={page_title}"

        # The 'title' attribute creates the tooltip on hover
        nav_html += f"""
            <a href="{href}" class="nav-link {selected_class}" target="_self" title="{page_title}">
                {img_tag}
            </a>
        """

    st.markdown(nav_html, unsafe_allow_html=True)

    st.markdown('<div class="sidebar-divider"></div>', unsafe_allow_html=True)

    # Logout button
    if st.button("🚪 Sign Out", key="logout_button", use_container_width=True, type="secondary"):
        for k in ['authenticated', 'phone', 'sms_code', 'pending_phone', 'current_page', 'analyzing', 'analysis_complete']:
            if k in st.session_state:
                del st.session_state[k]
        st.query_params.clear()
        st.success("Signed out successfully!")
        st.rerun()

# Handle essay selection for history page
selected_essay = None
if st.session_state.current_page == 'history' and essays:
    essay_options = []
    for i, essay in enumerate(reversed(essays)):
        preview = essay['essay_text'][:50] + "..." if len(essay['essay_text']) > 50 else essay['essay_text']
        created_date = essay.get('created_at', datetime.now()).strftime('%Y-%m-%d %H:%M') if isinstance(essay.get('created_at'), datetime) else "Unknown date"
        essay_options.append(f"Essay {len(essays)-i}: {preview} ({created_date})")

    if essay_options:
        selected_option = st.selectbox(
            "Select an essay to view:",
            essay_options,
            key="selected_essay_option"
        )

        if selected_option:
            selected_index = essay_options.index(selected_option)
            selected_essay = list(reversed(essays))[selected_index]
            st.session_state.current_page = 'view_essay'

# ----------------------
# MAIN CONTENT AREA
# ----------------------
st.caption(f"Welcome, {first}")

# Dashboard Page
if st.session_state.current_page == 'dashboard':
    display_dashboard(essays)

# Submit New Essay Page
elif st.session_state.current_page == 'submit':
    st.header("✍️ Submit a New Essay")

    essay_text = st.text_area(
        "Paste the question and your essay here:",
        height=300,
        placeholder="Enter your essay text here...",
        key="essay_input"
    )

    # Create columns for button layout
    col1, col2, col3 = st.columns([1, 2, 1])

    with col2:
        # Analyze button with state management
        button_disabled = st.session_state.analyzing or not essay_text.strip() or balance < 1
        button_text = "🔄 Analyzing..." if st.session_state.analyzing else "🔍 Analyze Essay"

        if st.button(button_text, type="primary", use_container_width=True):
            if balance < 1:
                st.warning("⚠️ Not enough credits. Please charge your account.")
            elif essay_text.strip():
                st.info("Analyzing your essay. This usually takes about 2 minutes. Be patient please...")
                st.session_state.analyzing = True
                st.rerun()
            else:
                st.warning("⚠️ Please enter some essay text to analyze.")

    # Handle analysis process
    if st.session_state.analyzing and not st.session_state.analysis_complete:
        # Charge user first
        charge_success = charge_user(phone, 1)
        if charge_success:
            try:
                with st.spinner("🔄 Analyzing your essay... This takes about 2 minutes. Please be patient."):
                    analysis = submit_essay(phone, essay_text)

                st.session_state.analyzing = False
                st.session_state.analysis_complete = True
                st.success("✅ Analysis complete!")

                # Display the analysis results
                display_analysis_results(analysis, essay_text)

                # Update balance display
                st.sidebar.metric("Credits", get_balance(phone))

            except Exception as e:
                st.session_state.analyzing = False
                st.error(f"❌ An error occurred during analysis: {str(e)}")
                st.error("Please try again or contact support.")
        else:
            st.session_state.analyzing = False
            st.warning("⚠️ Charging failed. Please try again.")

    # Show analysis results if completed
    elif st.session_state.analysis_complete:
        # Get the latest essay (just submitted)
        updated_essays = get_user_essays(phone)
        if updated_essays:
            latest_essay = updated_essays[-1]
            analysis = latest_essay.get('analysis', {})
            essay_text = latest_essay.get('essay_text', '')
            if analysis:
                display_analysis_results(analysis, essay_text)

# Essay History Page
elif st.session_state.current_page == 'history':
    st.header("📚 Essay History")

    if essays:
        st.write(f"You have submitted {len(essays)} essays.")

        # Display essays in a more organized way
        for i, essay in enumerate(reversed(essays)):
            with st.expander(f"Essay {len(essays)-i} - {essay.get('created_at', datetime.now()).strftime('%Y-%m-%d %H:%M') if isinstance(essay.get('created_at'), datetime) else 'Unknown date'}"):
                preview = essay['essay_text'][:200] + "..." if len(essay['essay_text']) > 200 else essay['essay_text']
                st.write("**Preview:**")
                st.write(preview)

                analysis = essay.get('analysis', {})
                if analysis:
                    # Show quick scores
                    score_cols = st.columns(4)
                    criteria = ['grammar', 'lexical', 'coherence', 'task_response']
                    criteria_names = ['Grammar', 'Lexical', 'Coherence', 'Task Response']

                    for j, (criterion, name) in enumerate(zip(criteria, criteria_names)):
                        with score_cols[j]:
                            if criterion in analysis and isinstance(analysis[criterion], dict):
                                score = analysis[criterion].get('band_score', 'N/A')
                                st.metric(name, f"{score}" if score != 'N/A' else 'N/A')

                    if st.button(f"View Full Analysis", key=f"view_essay_{i}"):
                        st.session_state.current_page = 'view_essay'
                        st.session_state.selected_essay_index = len(essays) - 1 - i
                        st.rerun()
                else:
                    st.info("Analysis not available for this essay.")
    else:
        st.info("No essays found. Submit your first essay to get started!")
        if st.button("Submit New Essay"):
            st.session_state.current_page = 'submit'
            st.rerun()

# Account/Wallet Page
elif st.session_state.current_page == 'wallet':
    st.header("💳 Account & Credits")

    col1, col2 = st.columns([1, 2])

    with col1:
        st.metric("Current Credits", balance)
        st.info("Each essay analysis costs 1 credit.")

    with col2:
        st.subheader("Charge Credits")
        st.info("💰 Payment integration coming soon!")
        st.write("Contact support for manual credit top-up.")

        # Placeholder for future payment integration
        credit_amounts = [5, 10, 20, 50]
        selected_amount = st.selectbox("Select credit amount:", credit_amounts)

        if st.button(f"Buy {selected_amount} Credits", disabled=True):
            st.warning("Payment system is under development.")

# Support Page
elif st.session_state.current_page == 'support':
    st.header("🆘 Support & Help")

    st.subheader("How to Use the IELTS Writing Analyzer")

    with st.expander("📝 Submitting Essays"):
        st.write("""
        1. Click on the 'Submit Essay' avatar in the sidebar
        2. Paste your essay question and response in the text area
        3. Click 'Analyze Essay' (costs 1 credit)
        4. Wait approximately 2 minutes for analysis
        5. Review your detailed feedback and scores
        """)

    with st.expander("📊 Understanding Your Scores"):
        st.write("""
        Your essay is evaluated on four IELTS criteria:
        - **Grammar**: Grammatical range and accuracy
        - **Lexical Resource**: Vocabulary usage and variety
        - **Coherence & Cohesion**: Organization and flow
        - **Task Response**: How well you address the prompt

        Each criterion is scored on a band scale from 1-9.
        """)

    with st.expander("💳 Credits & Billing"):
        st.write("""
        - New users receive 2 free trial credits
        - Each essay analysis costs 1 credit
        - Additional credits can be purchased (coming soon)
        - Contact support for manual credit top-up
        """)

    st.subheader("Contact Support")
    st.write("Need help? Contact us:")
    st.write("📧 Email: support@ieltsanalyzer.com")
    st.write("📱 Phone: +1-XXX-XXX-XXXX")

# View Selected Essay Page
elif st.session_state.current_page == 'view_essay':
    # Handle essay selection from history page
    if hasattr(st.session_state, 'selected_essay_index') and essays:
        selected_essay = essays[st.session_state.selected_essay_index]
    elif selected_essay:
        pass  # Use the selected_essay from the selectbox
    else:
        st.error("No essay selected.")
        st.session_state.current_page = 'history'
        st.rerun()

    if 'selected_essay' in locals() and selected_essay:
        st.header("📄 Essay Analysis")

        essay_text = selected_essay['essay_text']

        # Analysis results
        analysis = selected_essay.get('analysis', {})
        if analysis:
            display_analysis_results(analysis, essay_text)
        else:
            st.warning("No analysis found for this essay.")

        # Back button
        if st.button("← Back to History"):
            st.session_state.current_page = 'history'
            if hasattr(st.session_state, 'selected_essay_index'):
                delattr(st.session_state, 'selected_essay_index')
            st.rerun()

# Default to dashboard if no valid page
else:
    st.session_state.current_page = 'dashboard'
    st.rerun()

# Add compact, minimal CSS for cleaner UI
st.markdown("""
<style>
    /* Compact layout */
    .block-container { padding-top: 1rem; padding-bottom: 2rem; }
    h1, h2, h3 { margin-bottom: 0.5rem; }

    /* Metrics compact */
    .stMetric > label { font-size: 12px !important; font-weight: 600 !important; }
    .stMetric > div { font-size: 22px !important; font-weight: 700 !important; }
    [data-testid="stMetricLabel"] { font-size: 12px !important; }
    [data-testid="stMetricValue"] { font-size: 22px !important; }

    /* Tabs spacing */
    .stTabs [data-baseweb="tab-list"] { gap: 6px; }
    .stTabs [data-baseweb="tab"] { height: 42px; padding-left: 14px; padding-right: 14px; }

    /* Expander compact */
    .streamlit-expanderHeader { font-size: 0.95rem; }

    /* Paragraph spacing */
    .stMarkdown p { margin-bottom: 0.4rem; }

    /* Annotated essay styling */
    .annotated-essay {
        border: 1px solid #e6e6e6;
        border-radius: 8px;
        padding: 1rem;
        background: #fafafa;
        margin-top: 1rem;
        white-space: pre-wrap;
        line-height: 1.6;
    }
    .highlighted-error {
        background-color: #fdd;
        border-bottom: 2px solid #f99;
        padding: 2px 0;
        cursor: help;
    }
</style>
""", unsafe_allow_html=True)

# Embed Enamad trust seal at bottom
embed_enamad_badge()
