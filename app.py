"""
AI Marketing Campaign Builder & QA System

Turns a real campaign brief into ONE email (3 subject options, preview text,
body, CTA) with deterministic QA checks and human approval.

Scope note: this project creates and reviews campaign *messages*. It does not
check contact lists, duplicates, suppression, or UTM dashboards -- that is a
separate data-integrity project. The HubSpot export is a draft payload for
review/import only; this app never sends email and never connects to HubSpot.
"""

import html
import os
from datetime import date

import streamlit as st
from dotenv import load_dotenv

from services.ai_service import get_ai_service
from services.qa_engine import get_qa_engine
from services.storage import get_storage
from utils.brief import DEFAULT_BRIEF, add_comment, render_preview, snapshot_version
from utils.constants import CHANNELS, SEVERITY_ERROR, SEVERITY_OK, SEVERITY_WARNING, TONES
from utils.export import (
    format_campaign_json_pretty, format_campaign_text, format_hubspot_payload,
    format_qa_report,
)

load_dotenv()

st.set_page_config(page_title="AI Campaign Builder", page_icon="📧",
                   layout="wide", initial_sidebar_state="expanded")

# White / baby-pink theme, black text.
st.markdown(
    """
    <style>
      .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
        background: #ffffff !important; color: #111111 !important; }
      section[data-testid="stSidebar"] { background: #fff0f5 !important; }
      section[data-testid="stSidebar"] * { color: #111111 !important; }
      h1, h2, h3, p, label, .stMarkdown, span, div { color: #111111; }
      input, textarea, select,
      [data-baseweb="input"], [data-baseweb="textarea"],
      [data-baseweb="select"] > div {
        background: #ffffff !important; color: #111111 !important;
        border: 1px solid #d8a7b8 !important; }
      input::placeholder, textarea::placeholder { color: #555555 !important; }
      [data-testid="stAlert"], [data-testid="stAlert"] * {
        background: #fff0f5 !important; color: #111111 !important; }
      [data-testid="stSidebar"] [data-testid="stAlert"] {
        background: #ffffff !important; }
      .stButton > button[kind="primary"] {
        background: #f8bbd0; color: #111111; border: 1px solid #111111; }
      .email-preview {
        background: #ffffff; border: 1px solid #f3a8c0; border-radius: 12px;
        padding: 18px; color: #111111; white-space: pre-wrap;
        font-family: Arial, sans-serif; line-height: 1.5; }
      .email-preview .subject { font-weight: bold; font-size: 1.05rem; }
      .email-preview .preview { color: #444444; font-size: 0.9rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

for key, default in [("current_campaign", None), ("qa_results", None),
                     ("campaign_inputs", None)]:
    if key not in st.session_state:
        st.session_state[key] = default
if "demo_mode" not in st.session_state:
    st.session_state.demo_mode = os.getenv("DEMO_MODE", "false").lower() == "true"


def rerun_qa():
    campaign = st.session_state.current_campaign
    if campaign:
        st.session_state.qa_results = get_qa_engine().run_qa_checks(campaign)


def sidebar():
    with st.sidebar:
        st.header("📁 Saved Campaigns")
        saved = get_storage().load_all_campaigns()
        if not saved:
            st.info("No saved campaigns yet")
            return
        st.write(f"Total: {len(saved)} campaigns")
        status_filter = st.selectbox("Filter by status",
                                     ["All", "approved", "draft", "rejected"])
        shown = [c for c in saved
                 if status_filter == "All" or c.get("status") == status_filter]
        st.divider()
        for camp in shown[:10]:
            label = f"{camp.get('channel', 'Unknown')} - {camp.get('campaign_id', 'N/A')}"
            with st.expander(label):
                st.write(f"**Status:** {camp.get('status', 'unknown')}")
                st.write(f"**Goal:** {camp.get('goal', 'N/A')}")
                st.write(f"**Created:** {str(camp.get('created_at', 'N/A'))[:10]}")
                if st.button("Load Campaign", key=f"load_{camp.get('campaign_id')}"):
                    st.session_state.current_campaign = camp
                    rerun_qa()
                    st.rerun()


def brief_form():
    st.header("1 · Campaign Brief")
    st.caption("One brief in, one email out. In demo mode the email is "
               "generated from what you enter here — not a fixed sample.")
    d = DEFAULT_BRIEF
    with st.form("campaign_form"):
        channel = st.radio("Channel", list(CHANNELS.keys()), horizontal=True)
        col1, col2 = st.columns(2)
        with col1:
            goal = st.text_input("Campaign goal *", value=d["goal"])
            audience_segment = st.text_input("Audience segment *",
                                             value=d["audience_segment"])
            pain_point = st.text_area("Pain point *", value=d["pain_point"], height=70)
            offer = st.text_area("Offer *", value=d["offer"], height=70)
            proof_point = st.text_area("Proof point", value=d["proof_point"], height=70)
            exclusions = st.text_input("Exclusions (who should NOT get this)",
                                       value=d["exclusions"])
        with col2:
            tone = st.selectbox("Tone", TONES, index=0)
            sender_name = st.text_input("Sender name", value=d["sender_name"])
            sender_role = st.text_input("Sender role", value=d["sender_role"])
            cta = st.text_input("Call-to-action (CTA) *", value=d["cta"])
            landing_page = st.text_input("Landing page URL *", value=d["landing_page"])
            send_date = st.date_input("Planned send date", value=date.today())
        col3, col4 = st.columns(2)
        with col3:
            brand_do = st.text_input("Brand voice — do", value=d["brand_do"])
            personalization_tokens = st.text_input(
                "Personalization tokens (name|fallback)",
                value=d["personalization_tokens"],
                help="Example: first_name|there, company|your team")
        with col4:
            brand_dont = st.text_input("Brand voice — don't", value=d["brand_dont"])
            custom_message = st.text_input("Additional context (optional)", value="")
        submitted = st.form_submit_button("Generate Campaign", type="primary")

    if not submitted:
        return
    required = [goal, audience_segment, pain_point, offer, cta, landing_page]
    if not all(v.strip() for v in required):
        st.error("Please fill in goal, audience segment, pain point, offer, "
                 "CTA, and landing page URL.")
        return
    brief = {
        "goal": goal, "audience_segment": audience_segment,
        "pain_point": pain_point, "offer": offer, "proof_point": proof_point,
        "tone": tone, "sender_name": sender_name, "sender_role": sender_role,
        "cta": cta, "landing_page": landing_page,
        "send_date": send_date.isoformat(), "exclusions": exclusions,
        "brand_do": brand_do, "brand_dont": brand_dont,
        "personalization_tokens": personalization_tokens,
        "custom_message": custom_message,
    }
    st.session_state.campaign_inputs = {"channel": channel, "brief": brief}
    with st.spinner("Strategist → Content Creator → QA Reviewer…"):
        st.session_state.current_campaign = get_ai_service().generate_campaign(
            channel=channel, brief=brief)
    rerun_qa()


def email_preview(campaign, width_px):
    subject = render_preview(campaign.get("subject") or "")
    preview = render_preview(campaign.get("preview_text") or "")
    body = render_preview(campaign.get("body") or "")
    sender = (campaign.get("brief") or {}).get("sender_name", "")
    st.markdown(
        f'<div class="email-preview" style="max-width:{width_px}px">'
        f'<div>From: {html.escape(sender)}</div>'
        f'<div class="subject">{html.escape(subject)}</div>'
        f'<div class="preview">{html.escape(preview)}</div><hr>'
        f'{html.escape(body)}</div>',
        unsafe_allow_html=True)


def show_campaign():
    campaign = st.session_state.current_campaign
    if not campaign:
        return
    st.success("✓ Campaign generated from your brief")
    if campaign.get("demo_mode"):
        st.warning("Demo mode: generated from your brief with deterministic "
                   "templates. Add ANTHROPIC_API_KEY for Claude generation.")
    if campaign.get("error"):
        st.error(f"API error (brief-driven demo fallback used): {campaign['error']}")

    st.header("2 · AI Stages")
    stages = campaign.get("ai_stages", {})
    with st.expander("Stage 1: Strategist — audience/message fit"):
        st.write(stages.get("strategy", {}).get("full_strategy", "N/A"))
    with st.expander("Stage 3: QA Reviewer (AI feedback)"):
        st.info(stages.get("qa_review", {}).get("feedback", "No feedback available"))

    st.header("3 · Your Email")
    if campaign.get("channel") == "Email":
        options = campaign.get("subject_options") or [campaign.get("subject", "")]
        chosen = st.radio(
            "Subject line — pick one of 3",
            options,
            index=options.index(campaign["subject"]) if campaign.get("subject") in options else 0,
            key=f"subject_choice_{campaign.get('variant', 0)}_{len(campaign.get('versions', []))}",
        )
        if chosen != campaign.get("subject"):
            campaign["subject"] = chosen
            rerun_qa()
        st.caption(f"Subject: {len(chosen)}/78 characters · "
                   f"Preview text: {campaign.get('preview_text', '')}")
        tab_desktop, tab_mobile = st.tabs(["Desktop preview", "Mobile preview"])
        with tab_desktop:
            email_preview(campaign, 720)
        with tab_mobile:
            email_preview(campaign, 360)
        st.caption("Preview renders personalization tokens with sample values "
                   "(Alex / Acme) and shows compliance placeholders as a "
                   "recipient would see them.")
    else:
        st.text_area("SMS body", value=campaign.get("body", ""), height=120,
                     disabled=True)
        st.caption(f"{len(campaign.get('body', ''))}/160 characters")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔁 Regenerate subject options"):
            get_ai_service().regenerate_subjects(campaign)
            rerun_qa()
            st.rerun()
    with col2:
        if st.button("🔁 Regenerate body only"):
            get_ai_service().regenerate_body(campaign)
            rerun_qa()
            st.rerun()


def show_qa():
    if not st.session_state.current_campaign:
        return
    st.header("4 · Automated QA Checks")
    results = st.session_state.qa_results or []
    ok = sum(r["status"] == SEVERITY_OK for r in results)
    warn = sum(r["status"] == SEVERITY_WARNING for r in results)
    err = sum(r["status"] == SEVERITY_ERROR for r in results)
    col1, col2, col3 = st.columns(3)
    col1.metric("Passed", ok)
    col2.metric("Warnings", warn)
    col3.metric("Errors", err)
    for result in results:
        line = f"**{result['check_name']}**: {result['message']}"
        if result["status"] == SEVERITY_OK:
            st.success(f"[OK] {line}")
        elif result["status"] == SEVERITY_WARNING:
            st.warning(f"[WARN] {line}")
        else:
            st.error(f"[ERROR] {line}")


def review_and_export():
    campaign = st.session_state.current_campaign
    if not campaign:
        return
    st.header("5 · Review, Approve & Export")

    st.subheader("Edit before approval")
    if campaign.get("channel") == "Email":
        edited_subject = st.text_input("Subject line", value=campaign.get("subject") or "",
                                       key="edit_subject")
        edited_preview = st.text_input("Preview text",
                                       value=campaign.get("preview_text", ""),
                                       key="edit_preview")
        campaign["subject"] = edited_subject
        campaign["preview_text"] = edited_preview
    edited_body = st.text_area("Message body", value=campaign.get("body", ""),
                               height=260, key="edit_body")
    if edited_body != campaign.get("body"):
        campaign["body"] = edited_body
        rerun_qa()

    st.subheader("Reviewer comments")
    for comment in campaign.get("comments", []):
        st.write(f"- **{comment['author']}** ({comment['status']}): {comment['text']}")
    with st.form("comment_form", clear_on_submit=True):
        author = st.text_input("Your name", value="Reviewer")
        text = st.text_input("Add a comment")
        if st.form_submit_button("Add comment"):
            if add_comment(campaign, author, text):
                st.rerun()

    with st.expander(f"Version history ({len(campaign.get('versions', []))})"):
        for version in reversed(campaign.get("versions", [])):
            st.write(f"**v{version['version']}** — {version['note']} "
                     f"({version['created_at'][:19]})")
            if version.get("subject"):
                st.caption(f"Subject: {version['subject']}")

    has_errors = any(r["status"] == SEVERITY_ERROR
                     for r in (st.session_state.qa_results or []))
    if has_errors:
        st.warning("QA errors detected — fix them before approving.")
    col1, col2, col3 = st.columns(3)
    for col, label, status in [(col1, "✓ Approve & Save", "approved"),
                               (col2, "📝 Save as Draft", "draft"),
                               (col3, "✗ Reject", "rejected")]:
        with col:
            if st.button(label, type="primary" if status == "approved" else "secondary",
                         disabled=has_errors and status == "approved"):
                snapshot_version(campaign, f"Marked {status}")
                campaign_id = get_storage().save_campaign(campaign, status=status)
                st.success(f"Campaign {status} and saved. ID: {campaign_id}")

    st.subheader("Export")
    st.caption("HubSpot export is a draft payload for review/import only — "
               "this app never sends email and never connects to HubSpot.")
    channel = campaign.get("channel", "unknown")
    col1, col2, col3, col4 = st.columns(4)
    col1.download_button("📥 Campaign JSON", format_campaign_json_pretty(campaign),
                         f"campaign_{channel}.json", "application/json")
    col2.download_button("📄 Campaign Text", format_campaign_text(campaign),
                         f"campaign_{channel}.txt", "text/plain")
    if st.session_state.qa_results:
        col3.download_button("📋 QA Report",
                             format_qa_report(campaign, st.session_state.qa_results),
                             f"qa_report_{channel}.txt", "text/plain")
    col4.download_button("🧩 HubSpot Draft Payload (simulation)",
                         format_hubspot_payload(campaign),
                         f"hubspot_draft_{channel}.json", "application/json")


def main():
    sidebar()
    st.title("📧 AI Marketing Campaign Builder & QA")
    st.markdown(
        "Turn a campaign brief into **one email** — 3 subject options, preview "
        "text, body, and CTA — with brand-voice/compliance QA and human approval.")
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or api_key == "your_api_key_here":
        st.session_state.demo_mode = True
    if st.session_state.demo_mode:
        st.info("Demo mode: no API key needed. Content is generated from your "
                "brief below; add ANTHROPIC_API_KEY in .env for Claude generation.")
    brief_form()
    show_campaign()
    show_qa()
    review_and_export()


if __name__ == "__main__":
    main()
