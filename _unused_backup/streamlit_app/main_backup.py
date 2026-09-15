"""
EAIP Streamlit Main Application

Entry point for the Streamlit web interface.
This is an API CONSUMER ONLY — no pipeline logic lives here.

Run with: streamlit run streamlit_app/main.py
"""

import sys
from pathlib import Path

# Add project root to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio
from datetime import datetime

import streamlit as st

from adapters.web.streamlit_client import (
    EAIPClient,
    render_download_button,
    render_followup_chips,
    render_sources,
)
from components.chat import (
    render_message as render_chat_message,
    render_user_message,
    render_ai_message,
    render_typing_indicator,
    render_stream_message,
    render_stream_with_indicator,
    render_thinking_state,
    render_error_in_chat,
)
from components.buttons import (
    faq_chip,
    followup_chip,
    button,
    inject_ripple_js,
    render_hint_chips,
)
from components.topbar import render_topbar, inject_topbar_js
from components.faq_panel import (
    render_morning_briefing,
    render_faq_chips,
    inject_faq_js,
    get_sample_briefing_items,
)
from components.history_sidebar import render_sidebar as render_custom_sidebar
from utils.skeletons import (
    skeleton_chat_message,
    skeleton_briefing,
    skeleton_faq_chips,
)
from utils.toast import (
    init_toast_system,
    toast_success,
    toast_error,
    toast_info,
    toast_warning,
    toast_feedback_saved,
    toast_feedback_flagged,
    toast_conversation_pinned,
    toast_download_complete,
    toast_cache_hit,
    toast_fallback_warning,
)

from utils.error_states import api_error, empty_state

# ═══════════════════════════════════════════════════════════════════════════════
# PAGE CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

st.set_page_config(
    page_title="EAIP - Enterprise AI Intelligence Platform",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ═══════════════════════════════════════════════════════════════════════════════
# CSS LOADER — DESIGN SYSTEM
# ═══════════════════════════════════════════════════════════════════════════════


def inject_chat_input_js() -> str:
    """
    Inject JavaScript for chat input persistence and hint chip functionality.
    
    Features:
    - localStorage persistence for draft messages
    - Draft autosave indicator
    - Hint chip click-to-fill functionality
    """
    return """
    <script>
    const STORAGE_KEY = 'eaip_state_v1';
    
    function saveState(key, val) {
        try {
            const s = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
            s[key] = val;
            localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
        } catch(e) {}
    }
    
    function loadState(key, def = null) {
        try {
            return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}')?.[key] ?? def;
        } catch(e) {
            return def;
        }
    }
    
    function showDraftSaved() {
        const el = document.getElementById('draftIndicator');
        if (!el) return;
        el.style.opacity = '1';
        clearTimeout(el._timer);
        el._timer = setTimeout(() => el.style.opacity = '0', 2000);
    }
    
    function fillInput(text) {
        const chatInput = document.querySelector('[data-testid="stChatInput"] textarea');
        if (chatInput) {
            chatInput.value = text;
            chatInput.dispatchEvent(new Event('input', { bubbles: true }));
            chatInput.focus();
            saveState('draftMessage', text);
            showDraftSaved();
        }
    }
    
    // Initialize on DOM ready
    document.addEventListener('DOMContentLoaded', () => {
        const draftMsg = loadState('draftMessage', '');
        const chatInput = document.querySelector('[data-testid="stChatInput"] textarea');
        
        if (chatInput && draftMsg) {
            chatInput.value = draftMsg;
        }
        
        // Save draft on every keystroke
        if (chatInput) {
            chatInput.addEventListener('input', () => {
                saveState('draftMessage', chatInput.value);
                showDraftSaved();
            });
        }
    });
    
    // Re-attach after Streamlit rerenders (MutationObserver)
    const observer = new MutationObserver(() => {
        const chatInput = document.querySelector('[data-testid="stChatInput"] textarea');
        if (chatInput && !chatInput._eaipAttached) {
            chatInput._eaipAttached = true;
            
            // Restore draft
            const draftMsg = loadState('draftMessage', '');
            if (draftMsg && !chatInput.value) {
                chatInput.value = draftMsg;
            }
            
            // Attach listener
            chatInput.addEventListener('input', () => {
                saveState('draftMessage', chatInput.value);
                showDraftSaved();
            });
        }
    });
    
    observer.observe(document.body, { childList: true, subtree: true });
    </script>
    """


def inject_progress_bar() -> str:
    """
    Inject top progress bar HTML and JavaScript.
    
    The progress bar shows at the top of the viewport during API calls.
    Uses gradient from accent to purple, auto-advances while waiting.
    """
    return """
    <div class="eaip-progress-bar" id="eaipProgressBar"></div>
    <script>
    const ProgressBar = {
        el: null,
        progress: 0,
        timer: null,
        init() {
            this.el = document.getElementById('eaipProgressBar');
        },
        start() {
            if (!this.el) this.init();
            if (!this.el) return;
            this.progress = 0;
            this.el.style.opacity = '1';
            this.el.style.width = '0%';
            this.el.style.background = 'linear-gradient(90deg, var(--accent), var(--purple))';
            this.tick();
        },
        tick() {
            const inc = this.progress < 30 ? 15
                      : this.progress < 60 ? 8
                      : this.progress < 80 ? 3 : 0.5;
            this.progress = Math.min(80, this.progress + inc);
            this.el.style.width = this.progress + '%';
            if (this.progress < 80) {
                this.timer = setTimeout(() => this.tick(), 200);
            }
        },
        complete() {
            clearTimeout(this.timer);
            if (!this.el) return;
            this.el.style.width = '100%';
            setTimeout(() => {
                this.el.style.opacity = '0';
                this.progress = 0;
            }, 300);
        },
        error() {
            clearTimeout(this.timer);
            if (!this.el) return;
            this.el.style.background = 'var(--red)';
            this.el.style.width = '100%';
            setTimeout(() => {
                this.el.style.opacity = '0';
                this.el.style.background = 'linear-gradient(90deg, var(--accent), var(--purple))';
            }, 600);
        }
    };
    window.ProgressBar = ProgressBar;
    ProgressBar.init();

    // Hook into Streamlit's script running indicator
    const progressObserver = new MutationObserver(() => {
        const running = document.querySelector('[data-testid="stStatusWidget"]');
        if (running && running.style.visibility !== 'hidden') {
            ProgressBar.start();
        } else {
            ProgressBar.complete();
        }
    });
    progressObserver.observe(document.body, { childList: true, subtree: true });
    </script>
    """


def load_css():
    """
    Load EAIP design system CSS and Google Fonts.
    
    Call this at the top of every Streamlit page to ensure
    consistent styling across the application.
    """
    # Load the design system CSS
    css_path = Path(__file__).parent / "static" / "css" / "eaip_design_system.css"
    if css_path.exists():
        with open(css_path, encoding="utf-8") as f:
            st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)
    
    # Inject Google Fonts (backup if CSS @import fails)
    st.markdown(
        '''<link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;500;600;700;800
            &family=DM+Sans:ital,opsz,wght@0,9..40,300;0,9..40,400;0,9..40,500;1,9..40,300
            &family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">''',
        unsafe_allow_html=True
    )
    
    # Inject ripple effect JavaScript
    st.markdown(inject_ripple_js(), unsafe_allow_html=True)
    
    # Inject topbar button JavaScript
    st.markdown(inject_topbar_js(), unsafe_allow_html=True)
    
    # Inject chat input persistence JavaScript
    st.markdown(inject_chat_input_js(), unsafe_allow_html=True)
    
    # Inject FAQ chip JavaScript
    st.markdown(inject_faq_js(), unsafe_allow_html=True)
    
    # Initialize toast notification system
    init_toast_system()
    
    # Inject progress bar
    st.markdown(inject_progress_bar(), unsafe_allow_html=True)


def load_minimal_css():
    """Load only essential CSS for login page - no JS injection."""
    css_path = Path(__file__).parent / "static" / "css" / "eaip_design_system.css"
    if css_path.exists():
        with open(css_path, encoding="utf-8") as f:
            st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# SESSION STATE INITIALIZATION
# ═══════════════════════════════════════════════════════════════════════════════


def init_session_state():
    """Initialize session state variables."""
    defaults = {
        "client": EAIPClient(),
        "conversation_id": None,
        "messages": [],
        "user_context": None,
        "current_turn_id": None,
        "pending_followups": [],
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()

# ═══════════════════════════════════════════════════════════════════════════════
# ASYNC BRIDGE
# ═══════════════════════════════════════════════════════════════════════════════


def run_async(coro):
    """Run async coroutine in Streamlit context."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    
    return loop.run_until_complete(coro)


# ═══════════════════════════════════════════════════════════════════════════════
# AUTHENTICATION
# ═══════════════════════════════════════════════════════════════════════════════


def login_form():
    """Render login form with demo mode option using native Streamlit components."""
    # Use Streamlit native components for reliability
    st.markdown("---")
    
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.markdown("## ⚡ EAIP")
        st.markdown("**Enterprise AI Intelligence Platform**")
        st.markdown("")
        
        with st.form("login_form"):
            email = st.text_input("📧 Email", placeholder="you@company.com")
            password = st.text_input("🔒 Password", type="password", placeholder="••••••••")
            submitted = st.form_submit_button("🔐 Login", use_container_width=True, type="primary")

            if submitted:
                if email and password:
                    try:
                        result = run_async(st.session_state.client.login(email, password))
                        st.session_state.user_context = result
                        st.success("✅ Logged in successfully!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Login failed: {str(e)}")
                else:
                    st.warning("⚠️ Please enter email and password")
        
        st.divider()
        
        st.markdown("**🧪 Demo Mode**")
        st.caption("Test the UI without API backend")
        
        # Demo mode button for testing
        if st.button("Enter Demo Mode", use_container_width=True, type="secondary"):
            st.session_state.user_context = {
                "user_id": "demo-user-001",
                "name": "Demo User",
                "email": "demo@eaip.local",
                "department": "FIN",
                "role_title": "Manager",
                "role_level": 4,
                "access_level": "L3",
                "is_super_admin": False,
                "is_dept_admin": True,
            }
            # Set a fake token for demo mode
            st.session_state["access_token"] = "demo-token"
            st.session_state.client._access_token = "demo-token"
            st.info("🧪 Entered demo mode")
            st.rerun()


def logout():
    """Handle logout."""
    st.session_state.client.logout()
    st.session_state.user_context = None
    st.session_state.conversation_id = None
    st.session_state.messages = []
    st.rerun()


# ═══════════════════════════════════════════════════════════════════════════════
# SIDEBAR
# ═══════════════════════════════════════════════════════════════════════════════


def handle_conversation_select(conv_id: str):
    """Handle conversation selection from sidebar."""
    st.session_state.conversation_id = conv_id
    # Load conversation messages
    try:
        full_conv = run_async(
            st.session_state.client.get_conversation(conv_id)
        )
        st.session_state.messages = full_conv.get("turns", [])
    except Exception:
        st.session_state.messages = []
    st.rerun()


def handle_new_conversation():
    """Handle new conversation button click."""
    st.session_state.conversation_id = None
    st.session_state.messages = []
    st.session_state.pending_followups = []
    st.rerun()


def render_sidebar():
    """Render the custom EAIP sidebar with proper styling."""
    # Get current user context
    user_context = st.session_state.user_context or {}
    current_user = {
        "name": user_context.get("name", "User"),
        "role": user_context.get("role_title", "Member"),
        "role_level": user_context.get("role_level", 2),
        "access_level": user_context.get("access_level", "L2"),
        "is_super_admin": user_context.get("is_super_admin", False),
        "is_dept_admin": user_context.get("is_dept_admin", False),
    }
    current_dept = user_context.get("department", "FIN")
    
    # Render the custom sidebar
    render_custom_sidebar(
        client=st.session_state.client,
        run_async=run_async,
        current_user=current_user,
        current_dept=current_dept,
        current_conversation_id=st.session_state.conversation_id,
        on_conversation_select=handle_conversation_select,
        on_new_conversation=handle_new_conversation,
        active_page="chat",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CHAT INTERFACE
# ═══════════════════════════════════════════════════════════════════════════════


def render_message(msg: dict):
    """
    Render a single message using custom HTML bubbles.
    
    Uses components/chat.py for exact styling from DESIGN_INSTRUCTIONS.md.
    """
    role = msg.get("role", "user")
    content = msg.get("content", "")
    
    # Build metadata dict for the renderer
    metadata = {
        "department": st.session_state.user_context.get("department", "USER") if st.session_state.user_context else "USER",
        "timestamp": msg.get("created_at") or msg.get("timestamp"),
        "turn_id": msg.get("turn_id", ""),
        "engine": msg.get("engine_used") or msg.get("engine"),
        "model": msg.get("model"),
        "intent": msg.get("intent"),
        "cost_usd": msg.get("response_cost") or msg.get("cost_usd"),
        "sources": msg.get("sources"),
        "followups": msg.get("followups"),
        "file_url": msg.get("file_url") or msg.get("file_path"),
        "output_format": msg.get("output_format", "xlsx"),
        "anomaly_text": msg.get("anomaly_text"),
        "table_data": msg.get("table_data"),
    }
    
    # Use the custom chat renderer
    render_chat_message(role=role, content=content, metadata=metadata)


def is_demo_mode() -> bool:
    """Check if running in demo mode (no real API)."""
    return st.session_state.get("access_token") == "demo-token"


def send_message_demo(content: str):
    """Handle demo mode messages without API."""
    import time
    import uuid
    
    # Add user message
    st.session_state.messages.append({"role": "user", "content": content})
    
    # Generate demo conversation ID if needed
    if not st.session_state.conversation_id:
        st.session_state.conversation_id = f"demo-conv-{uuid.uuid4().hex[:8]}"
    
    # Show typing indicator briefly
    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        message_placeholder.markdown("⚡ *Thinking...*")
        time.sleep(0.5)
        
        # Demo response based on query
        demo_responses = {
            "invoice": "📊 **Demo Mode Response**\n\nI found 12 invoices pending:\n- ABC Corp: ₹4.5L (57 days)\n- XYZ Ltd: ₹2.8L (40 days)\n- DEF Inc: ₹1.25L (21 days)\n\n*Note: This is demo data. Connect the FastAPI backend for real results.*",
            "revenue": "📈 **Demo Mode Response**\n\nTotal revenue for May 2026: **₹42.8L**\n\nThis is **+23%** above the 6-month average.\n\n*Note: This is demo data. Connect the FastAPI backend for real results.*",
            "document": "📚 **Demo Mode Response**\n\nI found 5 documents matching your query:\n1. HR Leave Policy v4 (Pulse: 88)\n2. Q1 Audit Report 2026 (Pulse: 82)\n3. Dev SRS v2.1 (Pulse: 75)\n\n*Note: This is demo data. Connect the FastAPI backend for real results.*",
            "default": f"🧪 **Demo Mode**\n\nYou asked: *{content}*\n\nThe EAIP AI would normally analyze your documents and data to answer this. Since we're in demo mode without the API backend running, here's a placeholder response.\n\n**To get real responses:**\n1. Start the FastAPI backend: `py -m uvicorn api.main:app --port 8000`\n2. Ensure Qdrant is running: `docker-compose up qdrant -d`\n3. Login with real credentials\n\n*This demo shows the UI layout and navigation.*"
        }
        
        # Match response
        q_lower = content.lower()
        if "invoice" in q_lower or "pending" in q_lower or "overdue" in q_lower:
            response = demo_responses["invoice"]
        elif "revenue" in q_lower or "income" in q_lower or "profit" in q_lower:
            response = demo_responses["revenue"]
        elif "document" in q_lower or "policy" in q_lower or "doc" in q_lower:
            response = demo_responses["document"]
        else:
            response = demo_responses["default"]
        
        message_placeholder.markdown(response)
    
    # Save to messages
    st.session_state.messages.append({
        "role": "assistant",
        "content": response,
        "sources": [],
    })
    
    # Demo follow-ups
    st.session_state.pending_followups = [
        "Show me pending invoices",
        "What's the revenue trend?",
        "List recent documents"
    ]


def send_message(content: str):
    """Send a message and handle streaming response."""
    # Check if demo mode - use mock responses
    if is_demo_mode():
        send_message_demo(content)
        return
    
    # Start progress bar
    st.markdown("""
    <script>
    if (window.ProgressBar) window.ProgressBar.start();
    </script>
    """, unsafe_allow_html=True)
    
    # Create conversation if needed
    if not st.session_state.conversation_id:
        dept = st.session_state.user_context.get("department", "MGMT")
        conv = run_async(st.session_state.client.create_conversation(dept))
        st.session_state.conversation_id = conv["id"]

    # Add user message
    st.session_state.messages.append({"role": "user", "content": content})

    # Get streaming response
    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        
        # Show skeleton while waiting for first token
        message_placeholder.markdown(skeleton_chat_message(), unsafe_allow_html=True)
        
        full_response = ""
        sources = []
        followups = []
        file_url = None

        async def stream_response():
            nonlocal full_response, sources, followups, file_url

            async for event in st.session_state.client.send_message_stream(
                st.session_state.conversation_id,
                content,
            ):
                event_type = event.get("event")
                data = event.get("data", {})

                if event_type == "turn_start":
                    # Check for cache hit
                    if data.get("cache_hit"):
                        latency = data.get("latency_ms", 0)
                        toast_cache_hit(latency)
                    # Check for fallback model
                    if data.get("fallback_model"):
                        toast_fallback_warning()

                elif event_type == "token":
                    full_response += data.get("text", "")
                    # Show streaming indicator with animated dots
                    stream_html = f'''
                    <div class="msg">
                        <div class="msg-avatar ma-ai">⚡</div>
                        <div class="msg-body">
                            <div class="bubble bubble-ai">
                                {full_response}<span class="stream-cursor" style="opacity:0.7;">▌</span>
                            </div>
                            <div class="stream-indicator">
                                <span class="stream-dot"></span>
                                <span class="stream-dot"></span>
                                <span class="stream-dot"></span>
                                <span style="margin-left:4px;">Generating response…</span>
                            </div>
                        </div>
                    </div>
                    '''
                    message_placeholder.markdown(stream_html, unsafe_allow_html=True)

                elif event_type == "sources":
                    sources = data.get("sources", [])

                elif event_type == "followups":
                    followups = data.get("suggestions", [])

                elif event_type == "file_ready":
                    file_url = data.get("file_url")
                    # Toast for file ready
                    format_type = data.get("format", "file")
                    toast_download_complete(f"eaip_export.{format_type}")

                elif event_type == "turn_end":
                    st.session_state.current_turn_id = data.get("turn_id")

        try:
            run_async(stream_response())
        except Exception as e:
            message_placeholder.empty()
            render_error_in_chat(str(e))
            # Show error progress bar state
            st.markdown("""
            <script>
            if (window.ProgressBar) window.ProgressBar.error();
            </script>
            """, unsafe_allow_html=True)
            return

        # Final render
        message_placeholder.markdown(full_response)

        # Show sources
        if sources:
            render_sources(sources)

        # Show file download
        if file_url:
            st.download_button(
                "📥 Download File",
                data=file_url,
                file_name="eaip_export",
            )

    # Complete progress bar
    st.markdown("""
    <script>
    if (window.ProgressBar) window.ProgressBar.complete();
    </script>
    """, unsafe_allow_html=True)

    # Save assistant message
    st.session_state.messages.append({
        "role": "assistant",
        "content": full_response,
        "sources": sources,
        "file_url": file_url,
    })

    # Show follow-up suggestions
    st.session_state.pending_followups = followups


def render_chat():
    """Render the main chat interface."""
    # Topbar (FIRST st.markdown call)
    render_topbar(page="chat")
    
    # Get user department and role level
    current_dept = st.session_state.user_context.get("department", "FIN") if st.session_state.user_context else "FIN"
    current_role_level = st.session_state.user_context.get("role_level", 2) if st.session_state.user_context else 2
    
    # Morning briefing banner (only shown for new conversations)
    if not st.session_state.messages:
        # Get today's date string
        today = datetime.now()
        date_str = today.strftime("%A, %B %d")
        
        # Get briefing items (in production, from API/Celery task)
        briefing_items = get_sample_briefing_items(current_dept)
        render_morning_briefing(briefing_items, date_str)
        
        # FAQ chips below briefing
        render_faq_chips(current_dept, current_role_level)

    # Display messages
    for msg in st.session_state.messages:
        render_message(msg)

    # Follow-up suggestions with styled chips
    if st.session_state.pending_followups:
        st.markdown("**Suggested questions:**")
        for i, suggestion in enumerate(st.session_state.pending_followups[:3]):
            col1, col2 = st.columns([0.9, 0.1])
            with col1:
                st.markdown(followup_chip(suggestion), unsafe_allow_html=True)
            with col2:
                if st.button("→", key=f"sugg_{i}", help="Ask this"):
                    st.session_state.pending_followups = []
                    send_message(suggestion)
                    st.rerun()

    # Hint chips above chat input (department-specific)
    st.markdown(render_hint_chips(current_dept), unsafe_allow_html=True)
    
    # Draft autosave indicator
    st.markdown('<div id="draftIndicator" class="draft-indicator">✓ Draft saved</div>', unsafe_allow_html=True)

    # Chat input
    if prompt := st.chat_input("Ask anything about your documents, data, or generate reports..."):
        send_message(prompt)
        st.rerun()


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════


def render_login_sidebar():
    """Render minimal sidebar for login page using native Streamlit."""
    with st.sidebar:
        st.markdown("## ⚡ EAIP")
        st.caption("v2.0 · Enterprise AI Platform")
        st.divider()
        st.markdown("### 🔐 Login")
        st.caption("Enter credentials or use Demo Mode")


def main():
    """Main application entry point."""
    # Check authentication
    if not st.session_state.client.is_authenticated:
        # Load ONLY CSS for login page (no complex JS)
        load_minimal_css()
        render_login_sidebar()
        login_form()
        return

    # Load full CSS + JS for authenticated users
    load_css()
    
    # Render sidebar
    render_sidebar()

    # Render main chat
    render_chat()


if __name__ == "__main__":
    main()
