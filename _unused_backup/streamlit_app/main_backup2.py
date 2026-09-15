"""
EAIP — Enterprise AI Intelligence Platform
Main Chat Interface (Fresh Implementation)

This is the main entry point for the Streamlit app.
It renders the chat panel with full prototype styling.
"""

import streamlit as st
from datetime import datetime
from pathlib import Path

# ═══════════════════════════════════════════════════════════════════════════════
# PAGE CONFIG — Must be first
# ═══════════════════════════════════════════════════════════════════════════════

st.set_page_config(
    page_title="EAIP — Enterprise AI Intelligence Platform",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═══════════════════════════════════════════════════════════════════════════════
# DEMO DATA
# ═══════════════════════════════════════════════════════════════════════════════

DEMO_CONVERSATIONS = [
    {"id": "c1", "title": "May P&L and pending invoices", "dept": "FIN", "time": "2h ago", "section": "Today"},
    {"id": "c2", "title": "Generate test cases Auth BRD", "dept": "QA", "time": "5h ago", "section": "Today"},
    {"id": "c3", "title": "Compare Project A vs B specs", "dept": "BA", "time": "Yesterday", "section": "Yesterday"},
    {"id": "c4", "title": "YoY revenue analysis Q1", "dept": "MGMT", "time": "Yesterday", "section": "Yesterday"},
    {"id": "c5", "title": "Leave policy comparison v1/v2", "dept": "HR", "time": "Yesterday", "section": "Yesterday"},
    {"id": "c6", "title": "Overdue collections report", "dept": "FIN", "time": "3d ago", "section": "Last 7 days"},
    {"id": "c7", "title": "SRS summary for stakeholders", "dept": "DEV", "time": "4d ago", "section": "Last 7 days"},
]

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

DEPARTMENTS = {
    "FIN": {"name": "Finance", "color": "#2dd98a", "role": "Manager", "level": "L3"},
    "HR": {"name": "Human Resources", "color": "#f5a623", "role": "Senior", "level": "L3"},
    "MGMT": {"name": "Management", "color": "#f75555", "role": "CEO / Head", "level": "L4"},
    "BA": {"name": "Business Analysis", "color": "#a78bfa", "role": "Member", "level": "L2"},
    "DEV": {"name": "Development", "color": "#2dd9c8", "role": "Senior", "level": "L3"},
    "QA": {"name": "QA / Support", "color": "#4f8ef7", "role": "Member", "level": "L2"},
}

# ═══════════════════════════════════════════════════════════════════════════════
# CSS INJECTION — Full Prototype Design System  
# ═══════════════════════════════════════════════════════════════════════════════

def load_css():
    """Load complete design system CSS."""
    css = """
    <link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;500;600;700;800&family=DM+Sans:ital,opsz,wght@0,9..40,300;0,9..40,400;0,9..40,500;1,9..40,300&family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">
    <style>
    /* ─── DESIGN TOKENS ─── */
    :root {
      --bg: #0c0e14;
      --bg2: #12151e;
      --bg3: #181c28;
      --surface: #20263a;
      --surface2: #262d42;
      --surface3: #2d3550;
      --border: rgba(255,255,255,0.07);
      --border2: rgba(255,255,255,0.04);
      --text: #e8eaf0;
      --text2: #a0a8c0;
      --text3: #606880;
      --accent: #4f8ef7;
      --accent2: #3d7ef5;
      --green: #2dd98a;
      --green-g: rgba(45,217,138,0.12);
      --amber: #f5a623;
      --amber-g: rgba(245,166,35,0.12);
      --red: #f75555;
      --purple: #a78bfa;
      --r: 10px;
      --r2: 14px;
    }

    /* ─── GLOBAL ─── */
    .stApp { background: var(--bg) !important; }
    .stApp > header { display: none !important; }
    
    /* Main block container */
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

    section[data-testid="stSidebar"] .stMarkdown p {
      color: var(--text2);
      font-size: 12px;
    }
    
    /* Hide sidebar collapse button */
    button[kind="header"] { display: none !important; }

    /* ─── TOPBAR ─── */
    .topbar {
      padding: 12px 20px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      gap: 12px;
      background: var(--bg2);
      margin: -1rem -1rem 0 -1rem;
      position: sticky;
      top: 0;
      z-index: 100;
    }
    
    .topbar-title {
      font-family: 'Syne', sans-serif;
      font-size: 14px;
      font-weight: 600;
      color: #fff;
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
      font-family: 'DM Sans', sans-serif;
      transition: all 0.15s;
    }
    
    .tb-btn:hover {
      background: var(--surface2);
      color: var(--text);
    }

    /* ─── MORNING BRIEFING ─── */
    .briefing-banner {
      background: linear-gradient(135deg, rgba(79,142,247,0.12), rgba(167,139,250,0.08));
      border: 1px solid rgba(79,142,247,0.2);
      border-radius: var(--r2);
      padding: 14px 16px;
      display: flex;
      gap: 12px;
      align-items: flex-start;
      margin-bottom: 12px;
    }
    
    .bb-icon { font-size: 20px; flex-shrink: 0; }
    
    .bb-title {
      font-size: 12px;
      font-weight: 600;
      color: var(--accent);
      margin-bottom: 4px;
    }
    
    .bb-content {
      font-size: 12px;
      color: var(--text2);
      line-height: 1.7;
    }
    
    .bb-close {
      margin-left: auto;
      background: none;
      border: none;
      color: var(--text3);
      cursor: pointer;
      font-size: 14px;
    }

    /* ─── FAQ CHIPS ─── */
    .faq-section { margin-bottom: 16px; }
    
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
      padding: 5px 12px;
      font-size: 11px;
      color: var(--text2);
      cursor: pointer;
      transition: all 0.15s;
      white-space: nowrap;
    }
    
    .faq-chip:hover {
      background: var(--surface2);
      border-color: rgba(79,142,247,0.3);
      color: var(--text);
    }

    /* ─── CHAT MESSAGES ─── */
    .chat-container {
      padding: 20px;
      min-height: calc(100vh - 200px);
    }
    
    .msg {
      display: flex;
      gap: 10px;
      align-items: flex-start;
      margin-bottom: 14px;
      animation: msgIn 0.2s ease;
    }
    
    @keyframes msgIn {
      from { opacity: 0; transform: translateY(8px); }
      to { opacity: 1; transform: none; }
    }
    
    .msg.user { flex-direction: row-reverse; }
    
    .msg-avatar {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 12px;
      flex-shrink: 0;
    }
    
    .ma-user {
      background: linear-gradient(135deg, var(--accent), #7c5df9);
      color: #fff;
    }
    
    .ma-ai {
      background: linear-gradient(135deg, #1a2540, var(--surface2));
      border: 1px solid var(--border);
    }
    
    .msg-body { max-width: 78%; }
    
    .msg.user .msg-body {
      display: flex;
      flex-direction: column;
      align-items: flex-end;
    }
    
    .bubble {
      padding: 10px 14px;
      border-radius: 14px;
      font-size: 13px;
      line-height: 1.65;
    }
    
    .bubble-user {
      background: linear-gradient(135deg, var(--accent), #6d5de8);
      color: #fff;
      border-radius: 14px 14px 4px 14px;
    }
    
    .bubble-ai {
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text);
      border-radius: 14px 14px 14px 4px;
    }
    
    .msg-meta {
      font-size: 10px;
      color: var(--text3);
      margin-top: 4px;
    }

    /* Engine badge */
    .eng-badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      font-family: 'DM Mono', monospace;
      border-radius: 5px;
      padding: 2px 7px;
      font-weight: 500;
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
    
    .source-tag span { color: var(--accent); }

    /* File download */
    .dl-btn {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      margin-top: 9px;
      padding: 7px 14px;
      background: linear-gradient(135deg, rgba(45,217,138,0.15), rgba(45,217,138,0.08));
      border: 1px solid rgba(45,217,138,0.25);
      border-radius: 9px;
      font-size: 12px;
      color: var(--green);
      cursor: pointer;
      transition: all 0.15s;
    }
    
    .dl-btn:hover {
      background: linear-gradient(135deg, rgba(45,217,138,0.25), rgba(45,217,138,0.12));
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
      transition: all 0.15s;
    }
    
    .fu-chip:hover {
      background: var(--surface);
      color: var(--text);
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

    /* Typing indicator */
    .typing {
      display: flex;
      align-items: center;
      gap: 5px;
      padding: 10px 14px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px 14px 14px 4px;
      width: fit-content;
    }
    
    .typing-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--text3);
      animation: tdot 1.2s infinite;
    }
    
    .typing-dot:nth-child(2) { animation-delay: 0.2s; }
    .typing-dot:nth-child(3) { animation-delay: 0.4s; }
    
    @keyframes tdot {
      0%, 60%, 100% { transform: translateY(0); }
      30% { transform: translateY(-5px); }
    }

    /* ─── CHAT INPUT HINTS ─── */
    .input-hints {
      display: flex;
      gap: 6px;
      margin-top: 8px;
      flex-wrap: wrap;
    }
    
    .hint-chip {
      font-size: 10px;
      color: var(--text3);
      border: 1px solid var(--border2);
      border-radius: 100px;
      padding: 2px 8px;
      cursor: pointer;
      background: transparent;
    }
    
    .hint-chip:hover {
      border-color: var(--border);
      color: var(--text2);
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
      color: #fff;
    }
    
    .sb-logo-ver {
      font-size: 10px;
      color: var(--text3);
      font-family: 'DM Mono', monospace;
    }

    /* Dept selector */
    .dept-selector {
      background: var(--bg3);
      border: 1px solid var(--border);
      border-radius: var(--r);
      padding: 8px 10px;
      margin: 12px 16px;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    
    .dept-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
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

    /* Nav section */
    .sb-section {
      font-size: 9px;
      font-weight: 600;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--text3);
      padding: 12px 16px 5px;
    }

    /* History item */
    .hist-item {
      padding: 7px 16px;
      cursor: pointer;
      border-left: 2px solid transparent;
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

    /* User footer */
    .sb-footer {
      padding: 12px 16px;
      border-top: 1px solid var(--border);
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: auto;
    }
    
    .sb-user-avatar {
      width: 30px;
      height: 30px;
      border-radius: 50%;
      background: linear-gradient(135deg, var(--accent), #7c5df9);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 12px;
      font-weight: 600;
      color: #fff;
    }
    
    .sb-user-name {
      font-size: 12px;
      font-weight: 500;
      color: var(--text);
    }
    
    .sb-user-dept {
      font-size: 10px;
      color: var(--text3);
    }

    /* ─── STREAMLIT OVERRIDES ─── */
    .stChatMessage {
      background: transparent !important;
      padding: 0 !important;
    }
    
    .stChatInput {
      background: var(--bg2) !important;
      border-top: 1px solid var(--border) !important;
    }
    
    .stChatInput > div {
      background: var(--surface) !important;
      border: 1px solid var(--border) !important;
      border-radius: var(--r2) !important;
    }
    
    .stChatInput textarea {
      color: var(--text) !important;
    }
    
    .stChatInput textarea::placeholder {
      color: var(--text3) !important;
    }
    
    /* Streamlit buttons */
    .stButton > button {
      background: var(--surface) !important;
      border: 1px solid var(--border) !important;
      color: var(--text2) !important;
      border-radius: 8px !important;
      font-size: 12px !important;
      padding: 6px 12px !important;
    }
    
    .stButton > button:hover {
      background: var(--surface2) !important;
      color: var(--text) !important;
    }
    
    /* Primary button */
    [data-testid="stBaseButton-primary"] {
      background: var(--accent) !important;
      border-color: var(--accent) !important;
      color: #fff !important;
    }
    
    /* Selectbox */
    .stSelectbox > div > div {
      background: var(--bg3) !important;
      border-color: var(--border) !important;
    }
    
    .stSelectbox label {
      color: var(--text3) !important;
    }

    /* Page links */
    [data-testid="stPageLink"] {
      background: transparent !important;
      border-radius: 9px !important;
      margin: 2px 8px !important;
      padding: 8px 10px !important;
    }
    
    [data-testid="stPageLink"]:hover {
      background: var(--surface) !important;
    }
    
    [data-testid="stPageLink"] span {
      color: var(--text2) !important;
      font-size: 12px !important;
    }

    /* Hide default elements */
    #MainMenu, footer, .stDeployButton { display: none !important; }
    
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

    /* Table styles */
    .chat-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12px;
      margin-top: 8px;
    }
    
    .chat-table th {
      text-align: left;
      padding: 7px 10px;
      background: var(--bg3);
      color: var(--text3);
      font-size: 10px;
      font-weight: 600;
      text-transform: uppercase;
    }
    
    .chat-table td {
      padding: 7px 10px;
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
    </style>
    """
    st.markdown(css, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# SESSION STATE
# ═══════════════════════════════════════════════════════════════════════════════

def init_session_state():
    """Initialize all session state variables."""
    defaults = {
        "authenticated": False,
        "demo_mode": True,  # Start in demo mode
        "user_dept": "FIN",
        "messages": [],
        "current_conversation": None,
        "show_briefing": True,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


# ═══════════════════════════════════════════════════════════════════════════════
# SIDEBAR RENDERING
# ═══════════════════════════════════════════════════════════════════════════════

def render_sidebar():
    """Render the complete sidebar matching prototype."""
    dept = st.session_state.user_dept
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
        
        # Department selector  
        st.markdown(f"""
        <div class="dept-selector">
            <div class="dept-dot" style="background: {dept_info['color']}"></div>
            <div style="flex: 1">
                <div class="dept-name">{dept_info['name']}</div>
                <div class="dept-role">{dept_info['role']} · {dept_info['level']} Access</div>
            </div>
            <span style="color: var(--text3)">⌄</span>
        </div>
        """, unsafe_allow_html=True)
        
        # Department selector dropdown
        new_dept = st.selectbox(
            "Switch department",
            options=list(DEPARTMENTS.keys()),
            index=list(DEPARTMENTS.keys()).index(dept),
            format_func=lambda x: f"{DEPARTMENTS[x]['name']} ({DEPARTMENTS[x]['level']})",
            label_visibility="collapsed"
        )
        if new_dept != dept:
            st.session_state.user_dept = new_dept
            st.rerun()
        
        # Navigation section
        st.markdown('<div class="sb-section">Navigation</div>', unsafe_allow_html=True)
        
        # Chat is the current page (main.py)
        st.page_link("main.py", label="💬 Chat", icon=None)
        st.page_link("pages/2_Dashboard.py", label="📊 Dashboard")
        st.page_link("pages/1_Documents.py", label="📚 Document library")
        st.page_link("pages/3_Compare.py", label="⚖️ Compare docs")
        st.page_link("pages/4_Admin.py", label="🛠 Admin panel")
        st.page_link("pages/5_Settings.py", label="⚙️ Settings")
        
        # History sections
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
        
        # User footer
        st.markdown("---")
        st.markdown(f"""
        <div class="sb-footer">
            <div class="sb-user-avatar">{dept[0]}</div>
            <div>
                <div class="sb-user-name">{dept_info['name']} {dept_info['role']}</div>
                <div class="sb-user-dept">{dept} · {dept_info['level']} · role_level 4</div>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        # Demo mode indicator
        if st.session_state.demo_mode:
            st.markdown('<div style="text-align: center; margin-top: 8px;"><span class="demo-badge">🎭 Demo Mode</span></div>', unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# TOPBAR
# ═══════════════════════════════════════════════════════════════════════════════

def render_topbar():
    """Render the topbar with title, status, and action buttons."""
    st.markdown("""
    <div class="topbar">
        <div class="topbar-title">💬 EAIP Chat</div>
        <div class="status-pill">
            <div class="status-dot"></div>
            All engines online
        </div>
        <button class="tb-btn">+ New chat</button>
        <button class="tb-btn">⬇ Export PDF</button>
        <button class="tb-btn">🔗 Share</button>
    </div>
    """, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# MORNING BRIEFING
# ═══════════════════════════════════════════════════════════════════════════════

def render_morning_briefing():
    """Render the morning briefing banner."""
    if not st.session_state.show_briefing:
        return
    
    today = datetime.now().strftime("%A, %d %B %Y")
    
    st.markdown(f"""
    <div class="briefing-banner">
        <div class="bb-icon">📋</div>
        <div style="flex: 1">
            <div class="bb-title">Morning Briefing · {today}</div>
            <div class="bb-content">
                • <strong>3 new documents</strong> uploaded overnight — HR Policy v4, Q1 Audit Report, Dev SRS v2.1<br>
                • <strong>⚠ Anomaly detected:</strong> May revenue ₹42.8L is 23% above 6-month average<br>
                • <strong>7 invoices overdue</strong> totalling ₹8.55L — collection action required<br>
                • <strong>2 documents expiring</strong> in the next 7 days — Financial Projections 2025, Leave Policy v3<br>
                • Training queue: <strong>4 unanswered queries</strong> this week need document updates
            </div>
        </div>
        <button class="bb-close" onclick="this.parentElement.style.display='none'">✕</button>
    </div>
    """, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# FAQ CHIPS
# ═══════════════════════════════════════════════════════════════════════════════

def render_faq_chips():
    """Render FAQ chips based on current department."""
    dept = st.session_state.user_dept
    dept_info = DEPARTMENTS.get(dept, DEPARTMENTS["FIN"])
    chips = FAQ_CHIPS.get(dept, FAQ_CHIPS["FIN"])
    
    dept_labels = {
        "FIN": "📊 Finance",
        "HR": "👥 Human Resources", 
        "MGMT": "🏢 Management",
        "BA": "📐 Business Analysis",
        "DEV": "💻 Development",
        "QA": "🧪 QA / Support",
    }
    
    st.markdown(f"""
    <div class="faq-section">
        <div class="faq-label">{dept_labels.get(dept, "📊 Finance")} — frequently asked</div>
        <div class="faq-chips">
            {''.join(f'<span class="faq-chip">{label}</span>' for label, query in chips)}
        </div>
    </div>
    """, unsafe_allow_html=True)
    
    # Render actual clickable buttons
    cols = st.columns(len(chips))
    for i, (label, query) in enumerate(chips):
        with cols[i]:
            if st.button(label, key=f"faq_{i}", use_container_width=True):
                return query
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# CHAT MESSAGES  
# ═══════════════════════════════════════════════════════════════════════════════

def render_message(msg: dict):
    """Render a single chat message matching prototype design."""
    if msg["role"] == "user":
        dept = st.session_state.user_dept
        st.markdown(f"""
        <div class="msg user">
            <div class="msg-body">
                <div class="bubble bubble-user">{msg['content']}</div>
                <div class="msg-meta">{dept} · {msg.get('time', 'just now')}</div>
            </div>
            <div class="msg-avatar ma-user">{dept[0]}</div>
        </div>
        """, unsafe_allow_html=True)
    else:
        # AI message with engine badge, sources, etc.
        engine = msg.get("engine", "Document intelligence")
        engine_class = "eb-doc" if "doc" in engine.lower() else "eb-analytics"
        
        content = msg['content']
        
        # Build HTML for AI message
        html = f"""
        <div class="msg">
            <div class="msg-avatar ma-ai">⚡</div>
            <div class="msg-body" style="max-width: 85%">
                <div class="bubble bubble-ai">
                    <span class="eng-badge {engine_class}">{engine}</span>
                    <div>{content}</div>
        """
        
        # Add table if present
        if "table" in msg and msg["table"]:
            html += """
                    <table class="chat-table">
                        <thead><tr><th>Client</th><th>Amount</th><th>Date</th><th>Status</th></tr></thead>
                        <tbody>
            """
            for row in msg["table"]:
                status_class = f"s-{row['status']}"
                html += f"""
                            <tr>
                                <td>{row['client']}</td>
                                <td>{row['amount']}</td>
                                <td>{row['date']}</td>
                                <td><span class="status-badge {status_class}">{row['status']}</span></td>
                            </tr>
                """
            html += """
                        </tbody>
                    </table>
            """
        
        # Add file download if present
        if "file" in msg and msg["file"]:
            file_icon = "📊" if "xlsx" in msg["file"] else "📄"
            html += f"""
                    <div class="dl-btn">{file_icon} Download — {msg['file']}</div>
            """
        
        # Add sources if present
        if "sources" in msg and msg["sources"]:
            html += '<div class="sources">'
            for source in msg["sources"]:
                html += f'<div class="source-tag">📄 <span>{source["name"]}</span> · {source.get("section", "")} · {source.get("conf", 95)}%</div>'
            html += '</div>'
        
        html += """
                </div>
        """
        
        # Turn footer
        model = msg.get("model", "Haiku 4.5")
        cost = msg.get("cost", "0.00021")
        html += f"""
                <div class="turn-footer">
                    <span class="tf-item">model: {model}</span>
                    <span class="tf-item">cost: ${cost}</span>
                    <span class="tf-item">👍</span>
                    <span class="tf-item">👎</span>
                    <span class="tf-item">🔁 Re-run</span>
                </div>
        """
        
        # Follow-ups
        if "followups" in msg and msg["followups"]:
            html += '<div class="followups">'
            for fu in msg["followups"]:
                html += f'<span class="fu-chip">{fu}</span>'
            html += '</div>'
        
        html += """
            </div>
        </div>
        """
        
        st.markdown(html, unsafe_allow_html=True)


def render_typing_indicator():
    """Show typing indicator while AI is responding."""
    st.markdown("""
    <div class="msg">
        <div class="msg-avatar ma-ai">⚡</div>
        <div class="msg-body">
            <div class="typing">
                <div class="typing-dot"></div>
                <div class="typing-dot"></div>
                <div class="typing-dot"></div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# DEMO RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════

def get_demo_response(query: str) -> dict:
    """Generate a demo response based on input query."""
    query_lower = query.lower()
    
    # Invoice queries
    if "invoice" in query_lower or "current month" in query_lower:
        return {
            "role": "assistant",
            "content": "<strong>May 2026 — Invoice summary</strong>",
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
            "followups": ["Show year-to-date totals", "Which client owes the most?", "Export as PDF"],
        }
    
    # P&L queries
    if "p&l" in query_lower or "profit" in query_lower:
        return {
            "role": "assistant", 
            "content": """<strong>P&L — May 2026</strong><br><br>
            📈 <strong>Income:</strong> ₹42,80,000<br>
            📉 <strong>Expenses:</strong> ₹28,40,000<br>
            ✅ <strong>Net profit:</strong> ₹14,40,000<br>
            📊 <strong>Margin:</strong> 33.6%<br><br>
            Top expense categories: Salaries ₹18.2L · Operations ₹5.8L · Marketing ₹2.9L""",
            "engine": "Analytics engine",
            "model": "Sonnet 4",
            "cost": "0.00052",
            "file": "pl-may-2026.xlsx",
            "followups": ["Compare to April P&L", "Which expense grew most?", "Revenue forecast"],
        }
    
    # Leave policy  
    if "leave" in query_lower or "policy" in query_lower:
        return {
            "role": "assistant",
            "content": """<strong>Current leave policy — HR Leave Policy v4</strong><br><br>
            • <strong>Annual leave:</strong> 18 days per year (increased from 15 in v3)<br>
            • <strong>Sick leave:</strong> 10 days per year<br>
            • <strong>Maternity:</strong> 180 days paid<br>
            • <strong>Paternity:</strong> 15 days (new in v4)<br>
            • <strong>WFH:</strong> 3 days/week allowed<br>
            • <strong>Carry forward:</strong> Max 15 days""",
            "engine": "Document intelligence",
            "model": "Haiku 4.5",
            "cost": "0.00024",
            "sources": [{"name": "HR Leave Policy v4", "section": "§4 Leave Entitlements", "conf": 97}],
            "followups": ["What changed from v3 to v4?", "How do I apply for leave?"],
        }
    
    # Collections/ageing
    if "collection" in query_lower or "ageing" in query_lower or "overdue" in query_lower:
        return {
            "role": "assistant",
            "content": "<strong>Collection pending — ageing analysis</strong><br>7 invoices overdue · Total ₹8,55,000",
            "engine": "Analytics engine",
            "model": "Haiku 4.5",
            "cost": "0.00018",
            "table": [
                {"client": "ABC Corp", "amount": "₹4,50,000", "date": "57 days", "status": "overdue"},
                {"client": "XYZ Ltd", "amount": "₹2,80,000", "date": "40 days", "status": "overdue"},
                {"client": "DEF Inc", "amount": "₹1,25,000", "date": "21 days", "status": "pending"},
            ],
            "file": "ageing-report-may-2026.xlsx",
            "followups": ["Send reminder to ABC Corp?", "Average collection period?"],
        }
    
    # Forecast
    if "forecast" in query_lower or "prediction" in query_lower:
        return {
            "role": "assistant",
            "content": """<strong>Revenue forecast — June 2026</strong><br><br>
            📊 <strong>Predicted:</strong> ₹38,50,000 – ₹46,20,000<br>
            📍 <strong>Central estimate:</strong> ₹42,35,000<br>
            📈 <strong>Trend:</strong> Upward (+4.2% MoM base case)<br>
            ⚠ <strong>Note:</strong> Forecast based on 17 months of historical data""",
            "engine": "Analytics engine (Prophet)",
            "model": "Sonnet 4",
            "cost": "0.00089",
            "followups": ["Show 3-month forecast", "What factors drive variance?"],
        }
    
    # Default response
    return {
        "role": "assistant",
        "content": """I've searched the knowledge base for your query. Here's what I found:<br><br>
        Please try asking about:<br>
        • <strong>Invoices</strong> — "Show current month invoices"<br>
        • <strong>P&L</strong> — "P&L summary this month"<br>
        • <strong>Collections</strong> — "Show pending collections with ageing"<br>
        • <strong>Policies</strong> — "What is the current leave policy?"<br>
        • <strong>Forecasts</strong> — "Next month revenue prediction" """,
        "engine": "Document intelligence",
        "model": "Haiku 4.5",
        "cost": "0.00012",
        "followups": ["Show current month invoices", "What is the leave policy?"],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN APP
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    """Main application entry point."""
    # Initialize
    init_session_state()
    load_css()
    
    # Render sidebar
    render_sidebar()
    
    # Main content area
    render_topbar()
    
    # Chat container
    st.markdown('<div class="chat-container">', unsafe_allow_html=True)
    
    # Morning briefing
    render_morning_briefing()
    
    # FAQ chips (returns selected query if clicked)
    selected_faq = render_faq_chips()
    
    # Render existing messages
    for msg in st.session_state.messages:
        render_message(msg)
    
    st.markdown('</div>', unsafe_allow_html=True)
    
    # Chat input
    user_input = st.chat_input("Ask anything — invoices, documents, generate test cases, compare specs…")
    
    # Handle FAQ selection or user input
    query = selected_faq or user_input
    
    if query:
        # Add user message
        user_msg = {"role": "user", "content": query, "time": datetime.now().strftime("%H:%M")}
        st.session_state.messages.append(user_msg)
        
        # Get demo response
        ai_response = get_demo_response(query)
        ai_response["time"] = datetime.now().strftime("%H:%M")
        st.session_state.messages.append(ai_response)
        
        st.rerun()
    
    # Hint chips at bottom
    st.markdown("""
    <div class="input-hints">
        <span class="hint-chip">📈 Revenue trend</span>
        <span class="hint-chip">✅ Test cases</span>
        <span class="hint-chip">⚖️ Compare docs</span>
        <span class="hint-chip">📝 Offer letter</span>
        <span class="hint-chip">📋 Policy lookup</span>
        <span class="hint-chip">👥 Headcount</span>
    </div>
    """, unsafe_allow_html=True)


if __name__ == "__main__":
    main()
