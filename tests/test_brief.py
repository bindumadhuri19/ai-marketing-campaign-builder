"""Tests for the production-style brief, demo generation, QA, and export."""

import json
from unittest.mock import patch

from services.ai_service import CampaignAIService
from services.qa_engine import QAEngine
from utils.brief import (
    add_comment, hubspot_draft_payload, normalize_brief,
    parse_personalization_tokens, render_preview, snapshot_version,
)
from utils.constants import SEVERITY_ERROR, SEVERITY_WARNING
from utils.export import format_hubspot_payload

BRIEF = {
    "goal": "Book onboarding calls",
    "audience_segment": "new RevOps managers",
    "pain_point": "handoff notes are scattered across tools",
    "offer": "a 20-minute workflow review",
    "proof_point": "every draft is checked before a human approves it",
    "tone": "Warm and practical",
    "sender_name": "Bindu Madhuri Chalasani",
    "sender_role": "Marketing Operations",
    "cta": "Book my review",
    "landing_page": "https://example.com/review?utm_source=email&utm_medium=newsletter&utm_campaign=onboarding",
    "send_date": "2027-01-06",
    "exclusions": "current customers",
    "brand_do": "be clear and helpful",
    "brand_dont": "hype, guaranteed results",
    "personalization_tokens": "first_name|there, company|your team",
}


def demo_campaign():
    with patch.dict("os.environ", {"DEMO_MODE": "true"}):
        return CampaignAIService().generate_campaign(channel="Email", brief=BRIEF)


class TestBrief:
    def test_normalize_brief_aliases(self):
        brief = normalize_brief(audience="ops leads",
                                destination_url="https://example.com")
        assert brief["audience_segment"] == "ops leads"
        assert brief["landing_page"] == "https://example.com"

    def test_parse_tokens_with_fallbacks(self):
        tokens = parse_personalization_tokens("first_name|there, company|your team")
        assert tokens == [{"name": "first_name", "fallback": "there"},
                          {"name": "company", "fallback": "your team"}]

    def test_render_preview_uses_sample_then_fallback(self):
        assert render_preview("Hi {{first_name|there}}") == "Hi Alex"
        assert render_preview("Hi {{nickname|there}}") == "Hi there"


class TestDemoGeneration:
    def test_demo_email_comes_from_brief_not_fixed_sample(self):
        campaign = demo_campaign()
        assert campaign["demo_mode"] is True
        assert len(campaign["subject_options"]) == 3
        assert all(len(s) <= 78 for s in campaign["subject_options"])
        assert campaign["preview_text"]
        body = campaign["body"]
        for expected in ["scattered across tools", "20-minute workflow review",
                         "Book my review", BRIEF["landing_page"],
                         "{{first_name|there}}", "{{unsubscribe_url}}",
                         "{{company_address}}", "Bindu Madhuri Chalasani"]:
            assert expected in body
        assert "Transform Your Marketing Operations" not in body
        assert campaign["versions"][0]["note"] == "Generated from campaign brief"

    def test_different_brief_gives_different_email(self):
        other = dict(BRIEF, pain_point="reports are rebuilt by hand every Monday",
                     offer="a reporting cleanup session")
        with patch.dict("os.environ", {"DEMO_MODE": "true"}):
            campaign = CampaignAIService().generate_campaign(
                channel="Email", brief=other)
        assert "reports are rebuilt by hand" in campaign["body"]
        assert "reporting cleanup session" in campaign["body"]

    def test_regenerate_subjects_and_body_separately(self):
        with patch.dict("os.environ", {"DEMO_MODE": "true"}):
            service = CampaignAIService()
            campaign = service.generate_campaign(channel="Email", brief=BRIEF)
            old_body, old_subjects = campaign["body"], list(campaign["subject_options"])
            service.regenerate_subjects(campaign)
            assert campaign["body"] == old_body
            assert campaign["subject_options"] != old_subjects
            chosen = campaign["subject"]
            service.regenerate_body(campaign)
            assert campaign["subject"] == chosen
            assert campaign["body"] != old_body
            assert len(campaign["versions"]) == 3


class TestProductionQA:
    def test_generated_email_has_no_qa_errors(self):
        results = QAEngine().run_qa_checks(demo_campaign())
        assert [r for r in results if r["status"] == SEVERITY_ERROR] == []
        names = {r["check_name"] for r in results}
        assert {"Preview Text", "Compliance Footer",
                "Personalization Token Fallback", "Spammy Words",
                "Brand Voice Don'ts"} <= names

    def test_token_without_fallback_is_error(self):
        campaign = demo_campaign()
        campaign["body"] = campaign["body"].replace("{{first_name|there}}",
                                                    "{{first_name}}")
        results = {r["check_name"]: r for r in QAEngine().run_qa_checks(campaign)}
        assert results["Personalization Token Fallback"]["status"] == SEVERITY_ERROR
        assert results["Placeholder Detection"]["status"] == SEVERITY_ERROR

    def test_missing_compliance_and_spammy_words_warn(self):
        campaign = demo_campaign()
        campaign["body"] = "Act now for guaranteed results. Book my review: " + \
            BRIEF["landing_page"]
        results = {r["check_name"]: r for r in QAEngine().run_qa_checks(campaign)}
        assert results["Compliance Footer"]["status"] == SEVERITY_WARNING
        assert results["Spammy Words"]["status"] == SEVERITY_WARNING
        assert results["Brand Voice Don'ts"]["status"] == SEVERITY_WARNING


class TestReviewAndExport:
    def test_comments_and_versions(self):
        campaign = demo_campaign()
        assert add_comment(campaign, "Jami", "Tighten the opening")["status"] == "open"
        assert add_comment(campaign, "Jami", "  ") is None
        snapshot_version(campaign, "Marked approved")
        assert campaign["comments"][0]["text"] == "Tighten the opening"
        assert campaign["versions"][-1]["version"] == 2

    def test_hubspot_payload_is_draft_simulation(self):
        payload = hubspot_draft_payload(demo_campaign())
        assert payload["simulation"] is True
        assert payload["state"] == "DRAFT"
        assert "never sends" in payload["note"]
        assert payload["exclusions"] == "current customers"
        assert payload["plannedSendDate"] == "2027-01-06"
        assert json.loads(format_hubspot_payload(demo_campaign()))["state"] == "DRAFT"
