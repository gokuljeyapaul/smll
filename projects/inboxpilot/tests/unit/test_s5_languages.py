"""S5/A17 language specs (D5): script detection for every D5 candidate language,
the config/languages.yaml policy surface, the engines' per-language behaviour
(triage reasons in-language; drafts reply in the sender's language when
enabled, else English with the VISIBLE notice + UNSUPPORTED_LANGUAGE), and the
SLM's D5 gate (a disabled language is never attempted by the model).

RED on the S4 tree: detection only knows hi/ta; Telugu/Bengali/Marathi/Kannada/
Malayalam/Gujarati read as English (no notice at all - a silent wrong-language
reply); unknown scripts read as English; the engines are English-only; there is
no config schema."""
from __future__ import annotations

import dataclasses
import pathlib

from conftest import DEMO_MBOX, OWNER_ADDR

HI_ASK = ("हैलो प्रिया,\n\nहम ग्राहक समीक्षा के लिए तैयारी कर रहे हैं। क्या आप इस सप्ताह के अंत तक "
          "वर्तमान मॉकअप साझा कर सकते हैं? टीम को अलाइन करना ज़रूरी है।\n\nधन्यवाद,\nअर्जुन")
TA_ASK = ("வணக்கம் ப்ரியா,\n\nவாடிக்கையாளர் மதிப்பாய்வுக்கான தயாரிப்பு நடக்கிறது. இந்த வார "
          "இறுதிக்குள் தற்போதைய வடிவமைப்புகளைப் பகிரக்கூடியதா? குழுவை ஒருங்கிணைக்க வேண்டும்.\n\n"
          "நன்றி,\nஅருண்")
TE_ASK = ("నమస్కారం ప్రియ,\n\nకస్టమర్ సమీక్ష కోసం సిద్ధమవుతున్నాము. ఈ వారం ముగిశేలోపు ప్రస్తుత "
          "నమూనాలను పంపగలరా అని తెలియజేయం. బృందాన్ని సమలుప్తు చేయాలి.\n\nధన్యవాదాలు, అర్జున్")
MR_ASK = ("प्रिया नमस्कार,\n\nग्राहक समीक्षेसाठी आम्ही तयारी करत आहोत. या आठवड्याच्या अंतापर्यंत "
          "सद्याचे मॉकअप्स पाठवू शकता का? संघाला संरेखित करायचे आहे.\n\nधन्यवाद, अर्जुन")


def _row(body: str, subject: str = "current mockups",
         sender: str = "Arjun Mehta <arjun@sunrisetextiles.example>"):
    from inboxpilot.mailparse import ParsedMessage

    return ParsedMessage(message_id="<x@sunrisetextiles.example>", in_reply_to=None,
                         subject=subject, sender=sender, sender_addr=sender,
                         date="Mon, 07 Dec 2026 09:00:00 +0530", body=body)


def _draft_store(tmp_path):
    """A demo store with triage run, plus its needs-reply threads."""
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "d.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    return store


def _needs_reply(store):
    return [t for t in store.threads() if t.bucket == "needs_reply"]


def test_detects_every_d5_candidate_language_by_script():
    """D5's candidate list is detectable from the message bodies: Devanagari
    disambiguates Hindi vs Marathi by function words, and Telugu, Bengali,
    Kannada, Malayalam and Gujarati each map to their own script."""
    from inboxpilot.langs import sender_language

    cases = [
        (HI_ASK, "hi"),
        (MR_ASK, "mr"),
        (TA_ASK, "ta"),
        (TE_ASK, "te"),
        ("অনুগ্রহ করে খরচের প্রতিবেদন পাঠান। আমরা ডিসেম্বর ১৫ পর্যন্ত অপেক্ষা করছি।", "bn"),
        ("ದಯವಿಟ್ಟು ವೆಚ್ಚದ ವರದಿಯನ್ನು ಕಳುಹಿಸಿ. ನಾವು ಡಿಸೆಂಬರ್ ೧೫ರವರೆಗೆ ಕಾಯುತ್ತಿದ್ದೇವೆ.", "kn"),
        ("ദയവായി ചെലവ് റിപ്പോർട്ട് അയക്കുക. ഞങ്ങൾ ഡിസംബർ 15 വരെ കാത്തിരിക്കുന്നു.", "ml"),
        ("કૃપા કરીને ખર્ચનો અહેવાલ મોકલો. અમે ડિસેમ્બર 15 સુધી રાહ જોઈએ છીએ.", "gu"),
    ]
    for text, code in cases:
        assert sender_language([_row(text)]) == code, (code, text[:40])


def test_unknown_script_fails_closed_not_english():
    """A body in a script none of the D5 candidates use is NOT silently treated
    as English: it is 'und' (undetermined) - not in any enabled set, so the
    reply is English WITH the visible notice, never a silent misread."""
    from inboxpilot.langs import sender_language

    cyrillic = _row("Здравствуйте, пожалуйста, отправьте мне текущие макеты. Спасибо.")
    greek = _row("Γεια σας, μπορείτε να στείλετε τα τρέχοντα σχέδια; Ευχαριστώ.")
    assert sender_language([cyrillic]) == "und"
    assert sender_language([greek]) == "und"
    assert sender_language([_row("Hi Priya, could you share the current mockups?")]) == "en"


def test_languages_config_is_schema_validated():
    """config/languages.yaml is data validated by a schema (the plan's hard
    rule): every D5 candidate carries an eval-backed status ('enabled' or
    'unsupported'), and the enabled list agrees with the statuses."""
    from inboxpilot.config import LANGUAGES_CONFIG
    from inboxpilot.langs import load_languages_config

    cfg = load_languages_config(LANGUAGES_CONFIG)
    codes = {c["code"] for c in cfg["candidates"]}
    assert {"hi", "ta", "te", "bn", "mr", "kn", "ml", "gu"} <= codes, "every D5 candidate is configured"
    for c in cfg["candidates"]:
        assert c["status"] in ("enabled", "unsupported"), c
    assert cfg["enabled"] == {c["code"] for c in cfg["candidates"] if c["status"] == "enabled"}
    assert "en" in cfg["enabled"], "English ships (D5)"


def test_hindi_thread_is_triaged_with_a_native_reason():
    """UC11: mail in an enabled language is TRIAGED in that language - the
    rules engine reads the Hindi bucket-defining ask and answers with a Hindi
    reason line, not an English one."""
    from inboxpilot.triage.rules import classify_thread

    bucket, reason = classify_thread([_row(HI_ASK)], OWNER_ADDR)
    assert bucket == "needs_reply", (bucket, reason)
    assert any("\u0900" <= ch <= "\u097F" for ch in reason), f"the reason is in Hindi: {reason!r}"


def test_tamil_action_thread_is_triaged_action_with_native_reason():
    """The Tamil task pattern (a request with a deadline, no ASCII '?') must
    read as 'action' with a Tamil reason - the English keyword tables cannot."""
    from inboxpilot.triage.rules import classify_thread

    body = ("வணக்கம் ப்ரியா,\n\nதயவுசெய்து டிசம்பர் 15 ஆம் தேதிக்குள் செலவுக் கணக்கை அனுப்புங்கள். "
            "நிதித்துறை காலக்கெடு இதுவே.\n\nநன்றி,\nஅருண்")
    bucket, reason = classify_thread([_row(body, subject="expense report")], OWNER_ADDR)
    assert bucket == "action", (bucket, reason)
    assert any("\u0B80" <= ch <= "\u0BFF" for ch in reason), f"the reason is in Tamil: {reason!r}"


def test_unsupported_language_triage_stays_english_and_honest():
    """A below-bar language is triaged with the English rules (honest: the
    engine cannot read it) - the pipeline's language flag (the integration
    tests) is what makes the refusal visible, never a silent misread."""
    from inboxpilot.triage.rules import classify_thread

    bucket, reason = classify_thread([_row(TE_ASK)], OWNER_ADDR)
    assert bucket == "fyi", "the English keyword tables genuinely cannot read Telugu"
    assert reason.isascii()


def test_enabled_language_drafts_in_the_senders_language(tmp_path):
    """D5: drafts reply in the sender's language when enabled - a Hindi thread
    with hi enabled drafts IN HINDI with no notice and no language flag."""
    from inboxpilot.drafts.engine import draft_thread

    store = _draft_store(tmp_path)
    t = _needs_reply(store)[0]
    msgs = store.thread_messages(t.id)
    hindi = [dataclasses.replace(m, body=HI_ASK, subject="मॉकअप के बारे में") for m in msgs]
    row = draft_thread(store, t, hindi, engine="templates", owner_addr=OWNER_ADDR,
                       languages={"en", "hi"})
    assert row["engine"] == "templates"
    assert any("\u0900" <= ch <= "\u097F" for ch in str(row["draft"])), \
        f"the reply is in Hindi: {row['draft']!r}"
    assert not row["notice"], "an enabled language needs no fallback notice"
    assert "language" not in (str(row["flag"]) or "").lower(), row


def test_refused_language_drafts_english_with_unsupported_language(tmp_path):
    """A17: a configured language below its bar is UNSUPPORTED - the reply is
    English with the VISIBLE notice naming UNSUPPORTED_LANGUAGE. On the S4
    tree Telugu reads as English and drafts WITHOUT any notice (the silent
    wrong-language reply this slice must fix)."""
    from inboxpilot.drafts.engine import draft_thread

    store = _draft_store(tmp_path)
    t = _needs_reply(store)[0]
    msgs = store.thread_messages(t.id)
    telugu = [dataclasses.replace(m, body=TE_ASK, subject="ప్రస్తుత నమూనాలు") for m in msgs]
    row = draft_thread(store, t, telugu, engine="templates", owner_addr=OWNER_ADDR,
                       languages={"en"})
    assert str(row["draft"]).isascii(), "an unsupported language falls back to English"
    assert "UNSUPPORTED_LANGUAGE" in str(row["notice"]), \
        f"the refusal is visible and named: {row['notice']!r}"
    assert "language" in (str(row["flag"]) or "").lower(), "the fallback flag is attached"


def test_slm_engine_never_attempts_a_disabled_language(tmp_path):
    """D5 is fail-closed for the SLM path too: with hi not enabled the model is
    never asked to draft the Hindi thread - the English scaffold + notice ships
    instead (a stub model proves the ask never happened)."""
    from inboxpilot.drafts.engine import draft_thread

    calls: list[object] = []

    class _Stub:
        def ask(self, msgs, owner_addr):  # pragma: no cover - must not run
            calls.append(msgs)
            return '{"draft": "उत्तर हिंदी में"}'

    store = _draft_store(tmp_path)
    t = _needs_reply(store)[0]
    msgs = store.thread_messages(t.id)
    hindi = [dataclasses.replace(m, body=HI_ASK, subject="मॉकअप") for m in msgs]
    row = draft_thread(store, t, hindi, engine="slm", model=_Stub(), owner_addr=OWNER_ADDR,
                       languages={"en"})
    assert not calls, "the model was never asked in a disabled language"
    assert str(row["draft"]).isascii(), row
    assert row["notice"], row
