"""
EAIP — Enterprise AI Intelligence Platform
Main Chat Interface with Login Screen
"""

import streamlit as st
from datetime import datetime

# ═══════════════════════════════════════════════════════════════════════════════
# PAGE CONFIG — Must be first Streamlit call
# ═══════════════════════════════════════════════════════════════════════════════

st.set_page_config(
    page_title="EAIP — Enterprise AI Intelligence Platform",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═══════════════════════════════════════════════════════════════════════════════
# CONSTANTS
# ═══════════════════════════════════════════════════════════════════════════════

DEPARTMENTS = {
    "FIN": {"name": "Finance", "color": "#2dd98a", "role": "Manager", "level": "L3"},
    "HR": {"name": "Human Resources", "color": "#f5a623", "role": "Senior", "level": "L3"},
    "MGMT": {"name": "Management", "color": "#f75555", "role": "CEO / Head", "level": "L4"},
    "BA": {"name": "Business Analysis", "color": "#a78bfa", "role": "Member", "level": "L2"},
    "DEV": {"name": "Development", "color": "#2dd9c8", "role": "Senior", "level": "L3"},
    "QA": {"name": "QA / Support", "color": "#4f8ef7", "role": "Member", "level": "L2"},
}

FAQ_CHIPS = {
    "FIN": [
        ("📋 Current month invoices", "Current month invoiced details"),
        ("⏰ Pending collections", "Show pending collections with ageing"),
        ("📈 P&L this month", "P&L summary this month"),
        ("🔮 Revenue forecast", "Next month revenue prediction"),
        ("📊 YoY comparison", "Year on year revenue comparison"),
        ("⚠️ Overdue ageing", "Collection pending with ageing buckets"),
    ],
    "HR": [
        ("📋 Leave policy", "What is the current leave policy?"),
        ("⚖️ Policy comparison", "Compare leave policy old vs new version"),
        ("📝 Offer letter", "Generate offer letter for senior developer"),
        ("👥 Headcount", "Headcount by department this year"),
    ],
    "MGMT": [
        ("📊 YoY revenue", "Year on year revenue comparison"),
        ("📈 Revenue trend", "Revenue trend last 6 months as chart"),
        ("👥 Headcount", "Headcount by department this year"),
        ("📋 P&L", "P&L summary this month"),
    ],
}

DEMO_CONVERSATIONS = [
    {"id": "c1", "title": "May P&L and pending invoices", "dept": "FIN", "time": "2h ago", "section": "Today"},
    {"id": "c2", "title": "Generate test cases Auth BRD", "dept": "QA", "time": "5h ago", "section": "Today"},
    {"id": "c3", "title": "Compare Project A vs B specs", "dept": "BA", "time": "Yesterday", "section": "Yesterday"},
    {"id": "c4", "title": "YoY revenue analysis Q1", "dept": "MGMT", "time": "Yesterday", "section": "Yesterday"},
    {"id": "c5", "title": "Leave policy comparison v1/v2", "dept": "HR", "time": "Yesterday", "section": "Yesterday"},
]

DEMO_USERS = {
    "admin": {"password": "admin123", "dept": "MGMT", "name": "Administrator"},
    "finance": {"password": "fin123", "dept": "FIN", "name": "Finance Manager"},
    "hr": {"password": "hr123", "dept": "HR", "name": "HR Manager"},
}

# ═══════════════════════════════════════════════════════════════════════════════
# CSS STYLES
# ═══════════════════════════════════════════════════════════════════════════════

CSS = """
<style>
/* ─── FONTS ─── */
@import url('https://fonts.googleapis.com/css2?family=Syne:wght@400;500;600;700;800&family=DM+Sans:wght@300;400;500&family=DM+Mono:wght@400;500&display=swap');

/* ─── CSS VARIABLES ─── */
:root {
    --bg: #0c0e14;
    --bg2: #12151e;
    --bg3: #181c28;
    --surface: #20263a;
    --surface2: #262d42;
    --border: rgba(255,255,255,0.07);
    --border2: rgba(255,255,255,0.04);
    --text: #e8eaf0;
    --text2: #a0a8c0;
    --text3: #606880;
    --accent: #4f8ef7;
    --green: #2dd98a;
    --green-g: rgba(45,217,138,0.12);
    --amber: #f5a623;
    --amber-g: rgba(245,166,35,0.12);
    --red: #f75555;
    --purple: #a78bfa;
}

/* ─── GLOBAL RESET ─── */
.stApp {
    background: var(--bg) !important;
}

.stApp > header {
    display: none !important;
}

#MainMenu, footer, .stDeployButton {
    display: none !important;
}

.main .block-container {
    padding: 0 !important;
    max-width: 100% !important;
}

/* ─── SIDEBAR ─── */
section[data-testid="stSidebar"] {
    background: var(--bg2) !important;
    border-right: 1px solid var(--border) !important;
    width: 260px !important;
}

section[data-testid="stSidebar"] > div:first-child {
    background: var(--bg2) !important;
    padding-top: 0 !important;
}

button[kind="header"] {
    display: none !important;
}

/* ─── LOGIN STYLES ─── */
.login-container {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    background: var(--bg);
    padding: 20px;
}

.login-box {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 40px;
    width: 100%;
    max-width: 400px;
    text-align: center;
}

.login-logo {
    width: 60px;
    height: 60px;
    background: linear-gradient(135deg, var(--accent), #7c5df9);
    border-radius: 16px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 28px;
    margin: 0 auto 20px;
}

.login-title {
    font-family: 'Syne', sans-serif;
    font-size: 24px;
    font-weight: 700;
    color: white;
    margin-bottom: 8px;
}

.login-subtitle {
    font-size: 13px;
    color: var(--text2);
    margin-bottom: 30px;
}

.login-input {
    width: 100%;
    padding: 12px 16px;
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 10px;
    color: var(--text);
    font-size: 14px;
    margin-bottom: 12px;
    outline: none;
}

.login-input:focus {
    border-color: var(--accent);
}

.login-btn {
    width: 100%;
    padding: 12px;
    background: var(--accent);
    border: none;
    border-radius: 10px;
    color: white;
    font-size: 14px;
    font-weight: 500;
    cursor: pointer;
    margin-top: 8px;
}

.login-error {
    color: var(--red);
    font-size: 12px;
    margin-top: 12px;
}

.demo-hint {
    font-size: 11px;
    color: var(--text3);
    margin-top: 20px;
    padding: 12px;
    background: var(--bg3);
    border-radius: 8px;
}

/* ─── TOPBAR ─── */
.topbar {
    padding: 12px 20px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    gap: 12px;
    background: var(--bg2);
}

.topbar-title {
    font-family: 'Syne', sans-serif;
    font-size: 14px;
    font-weight: 600;
    color: white;
    flex: 1;
}

.status-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--green);
    background: var(--green-g);
    border: 1px solid rgba(45,217,138,0.2);
    border-radius: 100px;
    padding: 3px 10px;
}

.status-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--green);
    animation: pulse 2s infinite;
}

@keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.4; }
}

.tb-btn {
    padding: 5px 12px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text2);
    font-size: 11px;
    cursor: pointer;
}

/* ─── SIDEBAR COMPONENTS ─── */
.sb-logo {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 16px;
    border-bottom: 1px solid var(--border);
}

.sb-logo-icon {
    width: 34px;
    height: 34px;
    background: linear-gradient(135deg, var(--accent), #7c5df9);
    border-radius: 10px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 16px;
}

.sb-logo-text {
    font-family: 'Syne', sans-serif;
    font-size: 17px;
    font-weight: 700;
    color: white;
}

.sb-logo-ver {
    font-size: 10px;
    color: var(--text3);
    font-family: 'DM Mono', monospace;
}

.dept-selector {
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    margin: 12px 16px;
}

.dept-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
    margin-right: 8px;
}

.dept-name {
    font-size: 12px;
    font-weight: 500;
    color: var(--text);
}

.dept-role {
    font-size: 10px;
    color: var(--text3);
}

.sb-section {
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--text3);
    padding: 12px 16px 5px;
}

.hist-item {
    padding: 8px 16px;
    cursor: pointer;
    border-left: 2px solid transparent;
    margin-bottom: 2px;
}

.hist-item:hover {
    background: var(--surface);
    border-left-color: var(--accent);
}

.hi-title {
    font-size: 11px;
    font-weight: 500;
    color: var(--text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.hi-meta {
    font-size: 10px;
    color: var(--text3);
}

/* ─── MORNING BRIEFING ─── */
.briefing-banner {
    background: linear-gradient(135deg, rgba(79,142,247,0.12), rgba(167,139,250,0.08));
    border: 1px solid rgba(79,142,247,0.2);
    border-radius: 14px;
    padding: 14px 16px;
    margin: 16px;
    margin-bottom: 8px;
}

.bb-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--accent);
    margin-bottom: 8px;
}

.bb-content {
    font-size: 12px;
    color: var(--text2);
    line-height: 1.7;
}

/* ─── FAQ CHIPS ─── */
.faq-section {
    padding: 0 16px;
    margin-bottom: 16px;
}

.faq-label {
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: var(--text3);
    margin-bottom: 8px;
}

.faq-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
}

.faq-chip {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 100px;
    padding: 6px 12px;
    font-size: 11px;
    color: var(--text2);
    cursor: pointer;
    white-space: nowrap;
}

.faq-chip:hover {
    background: var(--surface2);
    border-color: rgba(79,142,247,0.3);
    color: var(--text);
}

/* ─── CHAT MESSAGES ─── */
.chat-container {
    padding: 16px;
    min-height: calc(100vh - 200px);
}

.msg {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    margin-bottom: 16px;
}

.msg.user {
    flex-direction: row-reverse;
}

.msg-avatar {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    flex-shrink: 0;
}

.ma-user {
    background: linear-gradient(135deg, var(--accent), #7c5df9);
    color: white;
}

.ma-ai {
    background: linear-gradient(135deg, #1a2540, var(--surface2));
    border: 1px solid var(--border);
}

.msg-body {
    max-width: 75%;
}

.msg.user .msg-body {
    text-align: right;
}

.bubble {
    padding: 12px 16px;
    border-radius: 14px;
    font-size: 13px;
    line-height: 1.6;
    display: inline-block;
}

.bubble-user {
    background: linear-gradient(135deg, var(--accent), #6d5de8);
    color: white;
    border-radius: 14px 14px 4px 14px;
}

.bubble-ai {
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--text);
    border-radius: 14px 14px 14px 4px;
    text-align: left;
}

.msg-meta {
    font-size: 10px;
    color: var(--text3);
    margin-top: 4px;
}

/* Engine badge */
.eng-badge {
    display: inline-block;
    font-size: 10px;
    font-family: 'DM Mono', monospace;
    border-radius: 5px;
    padding: 2px 8px;
    margin-bottom: 8px;
}

.eb-doc {
    background: rgba(79,142,247,0.15);
    color: var(--accent);
    border: 1px solid rgba(79,142,247,0.2);
}

.eb-analytics {
    background: var(--green-g);
    color: var(--green);
    border: 1px solid rgba(45,217,138,0.2);
}

/* Sources */
.sources {
    margin-top: 8px;
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
}

.source-tag {
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 3px 9px;
    font-size: 10px;
    color: var(--text3);
}

.source-tag span {
    color: var(--accent);
}

/* File download */
.dl-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-top: 10px;
    padding: 8px 14px;
    background: linear-gradient(135deg, rgba(45,217,138,0.15), rgba(45,217,138,0.08));
    border: 1px solid rgba(45,217,138,0.25);
    border-radius: 9px;
    font-size: 12px;
    color: var(--green);
    cursor: pointer;
}

/* Follow-ups */
.followups {
    margin-top: 10px;
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
}

.fu-chip {
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 11px;
    color: var(--text2);
    cursor: pointer;
}

/* Turn footer */
.turn-footer {
    display: flex;
    gap: 8px;
    margin-top: 8px;
    flex-wrap: wrap;
}

.tf-item {
    font-size: 10px;
    color: var(--text3);
    background: var(--bg3);
    border: 1px solid var(--border2);
    border-radius: 6px;
    padding: 2px 8px;
    font-family: 'DM Mono', monospace;
}

/* Input hints */
.input-hints {
    display: flex;
    gap: 6px;
    padding: 0 16px;
    flex-wrap: wrap;
}

.hint-chip {
    font-size: 10px;
    color: var(--text3);
    border: 1px solid var(--border2);
    border-radius: 100px;
    padding: 3px 10px;
    cursor: pointer;
    background: transparent;
}

/* Table in chat */
.chat-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    margin-top: 10px;
}

.chat-table th {
    text-align: left;
    padding: 8px 10px;
    background: var(--bg3);
    color: var(--text3);
    font-size: 10px;
    font-weight: 600;
    text-transform: uppercase;
}

.chat-table td {
    padding: 8px 10px;
    border-bottom: 1px solid var(--border2);
    color: var(--text2);
}

.status-badge {
    font-size: 10px;
    border-radius: 5px;
    padding: 2px 7px;
    font-weight: 500;
}

.s-paid { background: var(--green-g); color: var(--green); }
.s-pending { background: var(--amber-g); color: var(--amber); }
.s-overdue { background: rgba(247,85,85,0.12); color: var(--red); }

/* Streamlit overrides */
.stTextInput > div > div > input {
    background: var(--bg3) !important;
    border: 1px solid var(--border) !important;
    color: var(--text) !important;
    border-radius: 10px !important;
}

.stButton > button {
    background: var(--surface) !important;
    border: 1px solid var(--border) !important;
    color: var(--text2) !important;
    border-radius: 8px !important;
}

.stButton > button:hover {
    background: var(--surface2) !important;
    color: var(--text) !important;
}

[data-testid="stBaseButton-primary"] > button,
.stButton > button[kind="primary"] {
    background: var(--accent) !important;
    border-color: var(--accent) !important;
    color: white !important;
}

.stSelectbox > div > div {
    background: var(--bg3) !important;
    border-color: var(--border) !important;
}

.stSelectbox label {
    color: var(--text3) !important;
}

.stChatInput {
    background: var(--bg2) !important;
    border-top: 1px solid var(--border) !important;
}

.stChatInput > div {
    background: var(--surface) !important;
    border: 1px solid var(--border) !important;
    border-radius: 14px !important;
}

.stChatInput textarea {
    color: var(--text) !important;
}

[data-testid="stPageLink"] {
    background: transparent !important;
    border-radius: 9px !important;
    margin: 2px 8px !important;
}

[data-testid="stPageLink"]:hover {
    background: var(--surface) !important;
}

[data-testid="stPageLink"] span {
    color: var(--text2) !important;
    font-size: 12px !important;
}

/* Demo badge */
.demo-badge {
    background: var(--amber-g);
    color: var(--amber);
    border: 1px solid rgba(245,166,35,0.2);
    border-radius: 100px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 500;
}
</style>
"""

# ═══════════════════════════════════════════════════════════════════════════════
# SESSION STATE
# ═══════════════════════════════════════════════════════════════════════════════

def init_session():
    """Initialize session state."""
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "user" not in st.session_state:
        st.session_state.user = None
    if "dept" not in st.session_state:
        st.session_state.dept = "FIN"
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "show_briefing" not in st.session_state:
        st.session_state.show_briefing = True

# ═══════════════════════════════════════════════════════════════════════════════
# LOGIN SCREEN
# ═══════════════════════════════════════════════════════════════════════════════

def render_login():
    """Render the login screen."""
    st.markdown(CSS, unsafe_allow_html=True)
    
    # Center the login box
    col1, col2, col3 = st.columns([1, 2, 1])
    
    with col2:
        st.markdown("""
        <div style="text-align: center; padding-top: 80px;">
            <div class="login-logo">⚡</div>
            <div class="login-title">EAIP</div>
            <div class="login-subtitle">Enterprise AI Intelligence Platform</div>
        </div>
        """, unsafe_allow_html=True)
        
        # Login form
        with st.form("login_form"):
            username = st.text_input("Username", placeholder="Enter username")
            password = st.text_input("Password", type="password", placeholder="Enter password")
            
            col_a, col_b, col_c = st.columns([1, 2, 1])
            with col_b:
                submitted = st.form_submit_button("Sign In", use_container_width=True, type="primary")
            
            if submitted:
                if username in DEMO_USERS and DEMO_USERS[username]["password"] == password:
                    st.session_state.authenticated = True
                    st.session_state.user = DEMO_USERS[username]["name"]
                    st.session_state.dept = DEMO_USERS[username]["dept"]
                    st.rerun()
                else:
                    st.error("Invalid username or password")
        
        # Demo credentials hint
        st.markdown("""
        <div class="demo-hint">
            <strong>Demo Credentials:</strong><br>
            admin / admin123 (Management)<br>
            finance / fin123 (Finance)<br>
            hr / hr123 (HR)
        </div>
        """, unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════════════════════════════
# SIDEBAR
# ═══════════════════════════════════════════════════════════════════════════════

def render_sidebar():
    """Render the sidebar."""
    dept = st.session_state.dept
    dept_info = DEPARTMENTS.get(dept, DEPARTMENTS["FIN"])
    
    with st.sidebar:
        # Logo
        st.markdown(f"""
        <div class="sb-logo">
            <div class="sb-logo-icon">⚡</div>
            <div>
                <div class="sb-logo-text">EAIP</div>
                <div class="sb-logo-ver">v2.0 · claude-sonnet-4</div>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        # Department info
        st.markdown(f"""
        <div class="dept-selector">
            <span class="dept-dot" style="background: {dept_info['color']}"></span>
            <span class="dept-name">{dept_info['name']}</span>
            <span class="dept-role"> · {dept_info['role']} · {dept_info['level']}</span>
        </div>
        """, unsafe_allow_html=True)
        
        # Department selector
        new_dept = st.selectbox(
            "Department",
            options=list(DEPARTMENTS.keys()),
            index=list(DEPARTMENTS.keys()).index(dept),
            format_func=lambda x: f"{DEPARTMENTS[x]['name']} ({DEPARTMENTS[x]['level']})",
            label_visibility="collapsed"
        )
        if new_dept != dept:
            st.session_state.dept = new_dept
            st.rerun()
        
        # Navigation
        st.markdown('<div class="sb-section">Navigation</div>', unsafe_allow_html=True)
        st.page_link("main.py", label="💬 Chat")
        st.page_link("pages/2_Dashboard.py", label="📊 Dashboard")
        st.page_link("pages/1_Documents.py", label="📚 Documents")
        st.page_link("pages/3_Compare.py", label="⚖️ Compare")
        st.page_link("pages/4_Admin.py", label="🛠 Admin")
        st.page_link("pages/5_Settings.py", label="⚙️ Settings")
        
        # History
        current_section = None
        for conv in DEMO_CONVERSATIONS:
            if conv["section"] != current_section:
                current_section = conv["section"]
                st.markdown(f'<div class="sb-section">{current_section}</div>', unsafe_allow_html=True)
            st.markdown(f"""
            <div class="hist-item">
                <div class="hi-title">{conv['title']}</div>
                <div class="hi-meta">{conv['dept']} · {conv['time']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        st.markdown("---")
        
        # User info & logout
        st.markdown(f"👤 **{st.session_state.user}** ({dept})")
        if st.button("🚪 Logout", use_container_width=True):
            st.session_state.authenticated = False
            st.session_state.user = None
            st.rerun()
        
        st.markdown('<div style="text-align: center;"><span class="demo-badge">🎭 Demo Mode</span></div>', unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════════════════════════════
# CHAT INTERFACE
# ═══════════════════════════════════════════════════════════════════════════════

def render_topbar():
    """Render the top bar."""
    st.markdown("""
    <div class="topbar">
        <div class="topbar-title">💬 EAIP Chat</div>
        <div class="status-pill">
            <div class="status-dot"></div>
            All engines online
        </div>
        <button class="tb-btn">+ New</button>
        <button class="tb-btn">⬇ Export</button>
    </div>
    """, unsafe_allow_html=True)

def render_briefing():
    """Render morning briefing."""
    if not st.session_state.show_briefing:
        return
    
    today = datetime.now().strftime("%A, %d %B %Y")
    st.markdown(f"""
    <div class="briefing-banner">
        <div class="bb-title">📋 Morning Briefing · {today}</div>
        <div class="bb-content">
            • <b>3 new documents</b> uploaded overnight — HR Policy v4, Q1 Audit Report, Dev SRS v2.1<br>
            • <b>⚠ Anomaly:</b> May revenue ₹42.8L is 23% above 6-month average<br>
            • <b>7 invoices overdue</b> totalling ₹8.55L — collection action required<br>
            • <b>2 documents expiring</b> in 7 days<br>
            • Training queue: <b>4 unanswered queries</b>
        </div>
    </div>
    """, unsafe_allow_html=True)
    
    if st.button("✕ Dismiss briefing", key="dismiss_brief"):
        st.session_state.show_briefing = False
        st.rerun()

def render_faq_chips():
    """Render FAQ chips."""
    dept = st.session_state.dept
    chips = FAQ_CHIPS.get(dept, FAQ_CHIPS["FIN"])
    
    labels = {"FIN": "📊 Finance", "HR": "👥 HR", "MGMT": "🏢 Management"}
    
    st.markdown(f"""
    <div class="faq-section">
        <div class="faq-label">{labels.get(dept, "📊 Finance")} — frequently asked</div>
    </div>
    """, unsafe_allow_html=True)
    
    # Create clickable buttons
    cols = st.columns(min(len(chips), 6))
    for i, (label, query) in enumerate(chips):
        with cols[i % len(cols)]:
            if st.button(label, key=f"faq_{i}", use_container_width=True):
                return query
    return None

def render_message(msg):
    """Render a single message."""
    if msg["role"] == "user":
        dept = st.session_state.dept
        st.markdown(f"""
        <div class="msg user">
            <div class="msg-body">
                <div class="bubble bubble-user">{msg['content']}</div>
                <div class="msg-meta">{dept} · {msg.get('time', 'now')}</div>
            </div>
            <div class="msg-avatar ma-user">{dept[0]}</div>
        </div>
        """, unsafe_allow_html=True)
    else:
        engine = msg.get("engine", "Document intelligence")
        engine_class = "eb-analytics" if "analytics" in engine.lower() else "eb-doc"
        
        html = f"""
        <div class="msg">
            <div class="msg-avatar ma-ai">⚡</div>
            <div class="msg-body">
                <div class="bubble bubble-ai">
                    <span class="eng-badge {engine_class}">{engine}</span><br>
                    {msg['content']}
        """
        
        # Table
        if msg.get("table"):
            html += '<table class="chat-table"><thead><tr><th>Client</th><th>Amount</th><th>Date</th><th>Status</th></tr></thead><tbody>'
            for row in msg["table"]:
                html += f'<tr><td>{row["client"]}</td><td>{row["amount"]}</td><td>{row["date"]}</td><td><span class="status-badge s-{row["status"]}">{row["status"]}</span></td></tr>'
            html += '</tbody></table>'
        
        # File
        if msg.get("file"):
            html += f'<div class="dl-btn">📊 {msg["file"]}</div>'
        
        # Sources
        if msg.get("sources"):
            html += '<div class="sources">'
            for src in msg["sources"]:
                html += f'<div class="source-tag">📄 <span>{src["name"]}</span> · {src.get("conf", 95)}%</div>'
            html += '</div>'
        
        html += '</div>'  # close bubble
        
        # Turn footer
        html += f"""
                <div class="turn-footer">
                    <span class="tf-item">model: {msg.get('model', 'Haiku 4.5')}</span>
                    <span class="tf-item">cost: ${msg.get('cost', '0.0002')}</span>
                    <span class="tf-item">👍</span>
                    <span class="tf-item">👎</span>
                </div>
        """
        
        # Follow-ups
        if msg.get("followups"):
            html += '<div class="followups">'
            for fu in msg["followups"]:
                html += f'<span class="fu-chip">{fu}</span>'
            html += '</div>'
        
        html += '</div></div>'  # close msg-body, msg
        st.markdown(html, unsafe_allow_html=True)

def get_demo_response(query):
    """Generate demo response."""
    q = query.lower()
    
    if "invoice" in q or "current month" in q:
        return {
            "role": "assistant",
            "content": "<b>May 2026 — Invoice Summary</b><br>4 invoices · ₹12,35,000 total",
            "engine": "Analytics engine",
            "model": "Haiku 4.5",
            "cost": "0.00021",
            "table": [
                {"client": "ABC Corp", "amount": "₹4,50,000", "date": "May 3", "status": "overdue"},
                {"client": "XYZ Ltd", "amount": "₹2,80,000", "date": "May 7", "status": "overdue"},
                {"client": "Bright Tech", "amount": "₹3,20,000", "date": "May 12", "status": "paid"},
                {"client": "Nova Systems", "amount": "₹1,85,000", "date": "May 19", "status": "pending"},
            ],
            "file": "invoices-may-2026.xlsx",
            "followups": ["Year-to-date totals?", "Who owes most?", "Export PDF"],
        }
    
    if "p&l" in q or "profit" in q:
        return {
            "role": "assistant",
            "content": """<b>P&L — May 2026</b><br><br>
            📈 Income: ₹42,80,000<br>
            📉 Expenses: ₹28,40,000<br>
            ✅ Net profit: ₹14,40,000<br>
            📊 Margin: 33.6%""",
            "engine": "Analytics engine",
            "model": "Sonnet 4",
            "cost": "0.00052",
            "file": "pl-may-2026.xlsx",
            "followups": ["Compare to April?", "Expense breakdown?", "Forecast?"],
        }
    
    if "leave" in q or "policy" in q:
        return {
            "role": "assistant",
            "content": """<b>Leave Policy — HR Policy v4</b><br><br>
            • Annual leave: 18 days/year<br>
            • Sick leave: 10 days/year<br>
            • Maternity: 180 days paid<br>
            • Paternity: 15 days (new in v4)<br>
            • WFH: 3 days/week""",
            "engine": "Document intelligence",
            "model": "Haiku 4.5",
            "cost": "0.00024",
            "sources": [{"name": "HR Leave Policy v4", "section": "§4", "conf": 97}],
            "followups": ["Changes from v3?", "How to apply?"],
        }
    
    if "collection" in q or "ageing" in q or "overdue" in q:
        return {
            "role": "assistant",
            "content": "<b>Collection Pending — Ageing Analysis</b><br>7 invoices overdue · Total ₹8,55,000",
            "engine": "Analytics engine",
            "model": "Haiku 4.5",
            "cost": "0.00018",
            "table": [
                {"client": "ABC Corp", "amount": "₹4,50,000", "date": "57 days", "status": "overdue"},
                {"client": "XYZ Ltd", "amount": "₹2,80,000", "date": "40 days", "status": "overdue"},
                {"client": "DEF Inc", "amount": "₹1,25,000", "date": "21 days", "status": "pending"},
            ],
            "file": "ageing-report.xlsx",
            "followups": ["Send reminders?", "Average collection period?"],
        }
    
    return {
        "role": "assistant",
        "content": """I can help you with:<br><br>
        • <b>Invoices</b> — "Show current month invoices"<br>
        • <b>P&L</b> — "P&L summary this month"<br>
        • <b>Collections</b> — "Pending collections with ageing"<br>
        • <b>Policies</b> — "What is the leave policy?"<br>
        • <b>Forecasts</b> — "Next month revenue prediction" """,
        "engine": "Document intelligence",
        "model": "Haiku 4.5",
        "cost": "0.00012",
        "followups": ["Show invoices", "Leave policy?"],
    }

def render_chat():
    """Render the full chat interface."""
    st.markdown(CSS, unsafe_allow_html=True)
    
    render_sidebar()
    render_topbar()
    render_briefing()
    
    # FAQ chips
    faq_query = render_faq_chips()
    
    st.markdown("<hr style='border-color: rgba(255,255,255,0.07); margin: 16px 0;'>", unsafe_allow_html=True)
    
    # Messages
    st.markdown('<div class="chat-container">', unsafe_allow_html=True)
    for msg in st.session_state.messages:
        render_message(msg)
    st.markdown('</div>', unsafe_allow_html=True)
    
    # Chat input
    user_input = st.chat_input("Ask anything — invoices, documents, test cases, comparisons…")
    
    query = faq_query or user_input
    if query:
        user_msg = {"role": "user", "content": query, "time": datetime.now().strftime("%H:%M")}
        st.session_state.messages.append(user_msg)
        
        response = get_demo_response(query)
        response["time"] = datetime.now().strftime("%H:%M")
        st.session_state.messages.append(response)
        
        st.rerun()
    
    # Hint chips
    st.markdown("""
    <div class="input-hints">
        <span class="hint-chip">📈 Revenue trend</span>
        <span class="hint-chip">✅ Test cases</span>
        <span class="hint-chip">⚖️ Compare docs</span>
        <span class="hint-chip">📝 Offer letter</span>
        <span class="hint-chip">📋 Policy lookup</span>
    </div>
    """, unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    init_session()
    
    if not st.session_state.authenticated:
        render_login()
    else:
        render_chat()

if __name__ == "__main__":
    main()
