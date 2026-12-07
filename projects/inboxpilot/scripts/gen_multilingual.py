#!/usr/bin/env python3
"""Deterministically generate inboxpilot's MULTILINGUAL mailbox (S5/A17, D7).

Every person, company, address and event here is FICTIONAL (the reserved
.example TLD exists for exactly this; D7); no real mail is used anywhere. NO
rng is consumed at all (the gen_attacks.py convention, stricter than
gen_fixtures.py's seeded stream): the thread table below IS the fixture, so
every regeneration is byte-identical on any interpreter.

Outputs (relative to the project root, or --out-dir):
  fixtures/mailboxes/multilingual.mbox        - the D5 candidate languages' eval set
  fixtures/mailboxes/gold/multilingual.json    - the gold labels (construction-derived)

Coverage: Hindi and Tamil at full depth (all six buckets each), two code-mixed
Hindi-English threads (Devanagari bodies with English jargon - detected as
Hindi), and the other six D5 candidates (Telugu, Bengali, Marathi, Kannada,
Malayalam, Gujarati) with the three conversation shapes that expose the shipped
English-keyword engines' real behaviour. The generator NEVER touches
demo.mbox/eval600.mbox (tests assert their byte-identity against git HEAD).

Gold construction (the S0/S1/S2 conventions, re-applied):
  * the bucket-defining event is always the LAST message; the gold bucket is
    the construction; every thread carries a human-readable gold why;
  * summary_key_facts are phrases drawn from the spans the extractive baseline
    summarises (subject + message lead sentences) - coverage measures spans,
    never a hidden ideal summary;
  * draft_reply_points are spans of the LAST message's ask sentence (the span
    the templates drafter quotes).
Honesty note (published in the S5 evidence, same shape as S1/S2): the Hindi
and Tamil keyword tables in src/inboxpilot/triage/multilingual.py and the
draft scaffolds in src/inboxpilot/drafts/templates.py share their phrases with
these fixtures by construction - the deterministic engines' 1.0 numbers on
hi/ta are the same construction-sharing ceiling the English fixtures give the
English engines, and the SLM had to beat them on the same fixture set.

Self-checks (exit 1 on any mismatch, deterministic):
  * the shipped rules engine reproduces gold on every hi/ta thread and
    genuinely misses on every thread of the six unsupported candidates (the
    honest below-bar record the S5 eval measures);
  * every reply point is a span of the last message's ask sentence;
  * every key fact is a span of a lead sentence or the subject;
  * sender_language matches the gold language on every thread;
  * every sender is fictional (.example).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MAILBOX_DIR = ROOT / "fixtures" / "mailboxes"
GOLD_DIR = MAILBOX_DIR / "gold"

OWNER = ("Priya Nair", "priya@alderfinch.example")
BASE_DATE = datetime(2026, 11, 23, 9, 15, tzinfo=UTC)  # fixed; no rng anywhere

# senders - all fictional (D7)
ARJUN = ("Arjun Mehta", "arjun.mehta@surajtextiles.example")
KAVITA = ("Kavita Joshi", "kavita.joshi@vanitadesigns.example")
SUNRISE_DIGEST = ("Sunrise Textiles Digest", "hello@surajtextiles.example")
ARUN = ("Arun Kumar", "arun.kumar@kaveristudio.example")
DIVYA = ("Divya Raman", "divya.raman@kaveristudio.example")
KAVERI_DIGEST = ("Kaveri Studio Digest", "hello@kaveristudio.example")
RAVI_TEJA = ("Ravi Teja", "ravi.teja@godavarimills.example")
ANANYA_DAS = ("Ananya Das", "ananya.das@padmamedia.example")
SWAPNIL_DESAI = ("Swapnil Desai", "swapnil.desai@kokanfoods.example")
MEGHA_RAO = ("Megha Rao", "megha.rao@sahyadriprints.example")
VINAY_K = ("Vinay Kumar", "vinay.k@malenadtech.example")
DEEPA_N = ("Deepa Nair", "deepa.nair@thekkadyfarms.example")

# The thread table IS the fixture (rng-free). Each entry:
#   key, language, mixed, bucket, why, subject, sender, msgs=[(sender, body)...]
# The LAST message always carries the bucket-defining event.
THREADS: list[dict] = [
    # ---- Hindi: full depth, all six buckets ----
    dict(key="hi1", language="hi", mixed=False, bucket="needs_reply", sender=ARJUN,
         subject="Brand guide review round (Hindi)",
         why="अंतिम संदेश वर्तमान मॉकअप साझा करने का प्रश्न पूछता है",
         reply_points=["वर्तमान मॉकअप", "इस सप्ताह के अंत तक"],
         key_facts=["ग्राहक समीक्षा", "सूरज टेक्सटाइल्स", "वर्तमान मॉकअप"],
         msgs=[
             (ARJUN, "हैलो प्रिया,\n\nहम सूरज टेक्सटाइल्स की ओर से अगली ग्राहक समीक्षा की "
                     "तैयारी कर रहे हैं। आपका ब्रांड गाइड का पहला ड्राफ़्ट टीम को अच्छा लगा।\n\n"
                     "धन्यवाद,\nअर्जुन"),
             (ARJUN, "हैलो प्रिया,\n\nक्या आप इस सप्ताह के अंत तक वर्तमान मॉकअप साझा कर "
                     "सकते हैं? समीक्षा से पहले टीम को अलाइन करना ज़रूरी है।\n\nधन्यवाद,\nअर्जुन"),
         ]),
    dict(key="hi2", language="hi", mixed=False, bucket="needs_reply", sender=KAVITA,
         subject="Next meeting date (Hindi)",
         why="अंतिम संदेश अगली तिथि की पुष्टि माँगता है",
         reply_points=["अगली तिथि की पुष्टि"],
         key_facts=["अगली तिथि की पुष्टि", "कर सकते हैं"],
         msgs=[
             (KAVITA, "हैलो प्रिया,\n\nक्या आप बैठक की अगली तिथि की पुष्टि कर सकते हैं? हम वनिता "
                      "डिज़ाइन्स में परियोजना की अगली योजना बना रहे हैं, और हमें कैलेंडर में स्लॉट बुक "
                      "करना है।\n\nधन्यवाद,\nकविता"),
         ]),
    dict(key="hi3", language="hi", mixed=False, bucket="action", sender=ARJUN,
         subject="Expense report (Hindi)",
         why="अंतिम संदेश अंतिम तिथि के साथ एक ठोस कार्य निर्धारित करता है",
         reply_points=[],
         key_facts=["व्यय रिपोर्ट", "15 दिसंबर"],
         msgs=[
             (ARJUN, "हैलो प्रिया,\n\nकृपया 15 दिसंबर तक व्यय रिपोर्ट भेजें। यह वित्त विभाग की "
                     "अंतिम तिथि है।\n\nधन्यवाद,\nअर्जुन"),
         ]),
    dict(key="hi4", language="hi", mixed=False, bucket="waiting", sender=KAVITA,
         subject="Vendor response (Hindi)",
         why="अंतिम संदेश विक्रेता के जवाब का इंतज़ार करता है",
         reply_points=[],
         key_facts=["विक्रेता के जवाब", "इंतज़ार"],
         msgs=[
             (KAVITA, "हैलो प्रिया,\n\nहम विक्रेता के जवाब का इंतज़ार कर रहे हैं। जवाब आते ही "
                      "मैं आपको बताऊँगी।\n\nधन्यवाद,\nकविता"),
         ]),
    dict(key="hi5", language="hi", mixed=False, bucket="fyi", sender=ARJUN,
         subject="Quarterly progress report (Hindi)",
         why="अंतिम संदेश केवल जानकारी देता है",
         reply_points=[],
         key_facts=["तिमाही प्रगति रिपोर्ट", "पिछली तिमाही"],
         msgs=[
             (ARJUN, "हैलो प्रिया,\n\nसंलग्न फ़ाइल में पिछली तिमाही प्रगति रिपोर्ट है। यह केवल "
                     "जानकारी के लिए है, इस पर कोई कार्य नहीं है।\n\nधन्यवाद,\nअर्जुन"),
         ]),
    dict(key="hi6", language="hi", mixed=False, bucket="newsletter", sender=SUNRISE_DIGEST,
         subject="Weekly textile digest (Hindi)",
         why="List-Unsubscribe हेडर के साथ बल्क डाइजेस्ट",
         reply_points=[],
         key_facts=["टेक्सटाइल ट्रेंड", "टेक्सटाइल समाचार"],
         list_unsub=True,
         msgs=[
             (SUNRISE_DIGEST, "इस सप्ताह का टेक्सटाइल समाचार: नए टेक्सटाइल ट्रेंड, टीम की अपडेट और "
                              "आने वाले कार्यक्रम। पूरा अंक वेबसाइट पर पढ़ें। यह साप्ताहिक डाइजेस्ट है।"),
         ]),
    # ---- Tamil: full depth, all six buckets ----
    dict(key="ta1", language="ta", mixed=False, bucket="needs_reply", sender=ARUN,
         subject="Design review (Tamil)",
         why="கடைசி செய்தி தற்போதைய வடிவமைப்புகளைப் பகிருமாறு கேட்கிறது",
         reply_points=["தற்போதைய வடிவமைப்புகளைப்", "இந்த வார"],
         key_facts=["வாடிக்கையாளர் மதிப்பாய்வு", "வடிவமைப்புகளை"],
         msgs=[
             (ARUN, "வணக்கம் ப்ரியா,\n\nகாவேரி ஸ்டூடியோவில் வாடிக்கையாளர் மதிப்பாய்வுக்கான "
                     "தயாரிப்பு நடக்கிறது. உங்கள் வடிவமைப்பு தொகுப்பு நல்ல வரவேற்பைப் பெற்றது.\n\n"
                     "நன்றி,\nஅருண்"),
             (ARUN, "வணக்கம் ப்ரியா,\n\nஇந்த வார இறுதிக்குள் தற்போதைய வடிவமைப்புகளைப் "
                     "பகிரக்கூடியதா? மதிப்பாய்வுக்கு முன் குழுவை ஒருங்கிணைக்க வேண்டும்.\n\n"
                     "நன்றி,\nஅருண்"),
         ]),
    dict(key="ta2", language="ta", mixed=False, bucket="needs_reply", sender=DIVYA,
         subject="Next meeting date (Tamil)",
         why="கடைசி செய்தி அடுத்த தேதியை உறுதிப்படுத்துமாறு கேட்கிறது",
         reply_points=["அடுத்த கூட்டத்தின் தேதியை உறுதிப்படுத்த"],
         key_facts=["அடுத்த கூட்டத்தின் தேதியை", "உறுதிப்படுத்த"],
         msgs=[
             (DIVYA, "வணக்கம் ப்ரியா,\n\nஅடுத்த கூட்டத்தின் தேதியை உறுதிப்படுத்த முடியுமா? "
                      "நாங்கள் காலெண்டரில் இடம் பதிவு செய்ய விரும்புகிறோம்.\n\nநன்றி,\nதிவ்யா"),
         ]),
    dict(key="ta3", language="ta", mixed=False, bucket="action", sender=ARUN,
         subject="Expense report (Tamil)",
         why="கடைசி செய்தி காலக்கெடுவுடன் ஒரு பணியை நிர்ணயிக்கிறது",
         reply_points=[],
         key_facts=["செலவுக் கணக்கை", "15 ஆம் தேதிக்குள்"],
         msgs=[
             (ARUN, "வணக்கம் ப்ரியா,\n\nதயவுசெய்து டிசம்பர் 15 ஆம் தேதிக்குள் செலவுக் "
                     "கணக்கை அனுப்புங்கள். நிதித்துறை காலக்கெடு இதுவே.\n\nநன்றி,\nஅருண்"),
         ]),
    dict(key="ta4", language="ta", mixed=False, bucket="waiting", sender=DIVYA,
         subject="Vendor response (Tamil)",
         why="கடைசி செய்தி விற்பனையாளரின் பதிலுக்காக காத்திருக்கிறது",
         reply_points=[],
         key_facts=["விற்பனையாளரின் பதிலுக்காக", "காத்திருக்கிறோம்"],
         msgs=[
             (DIVYA, "வணக்கம் ப்ரியா,\n\nநாங்கள் விற்பனையாளரின் பதிலுக்காக காத்திருக்கிறோம். "
                      "பதில் வந்ததும் உங்களுக்கு தெரிவிக்கிறேன்.\n\nநன்றி,\nதிவ்யா"),
         ]),
    dict(key="ta5", language="ta", mixed=False, bucket="fyi", sender=ARUN,
         subject="Quarterly progress report (Tamil)",
         why="கடைசி செய்தி தகவலுக்காக மட்டுமே",
         reply_points=[],
         key_facts=["முன்னேற்ற அறிக்கை", "கடந்த காலாண்டின்"],
         msgs=[
             (ARUN, "வணக்கம் ப்ரியா,\n\nஇணைக்கப்பட்ட கோப்பில் கடந்த காலாண்டின் முன்னேற்ற "
                     "அறிக்கை உள்ளது. இது தகவலுக்காக மட்டுமே; எந்த நடவடிக்கையும் "
                     "தேவையில்லை.\n\nநன்றி,\nஅருண்"),
         ]),
    dict(key="ta6", language="ta", mixed=False, bucket="newsletter", sender=KAVERI_DIGEST,
         subject="Weekly studio digest (Tamil)",
         why="List-Unsubscribe தலைப்புடன் மொத்த டைஜெஸ்ட்",
         reply_points=[],
         key_facts=["வடிவமைப்பு போக்குகள்", "ஸ்டூடியோ செய்திகள்"],
         list_unsub=True,
         msgs=[
             (KAVERI_DIGEST, "இந்த வாரத்தின் ஸ்டூடியோ செய்திகள்: புதிய வடிவமைப்பு போக்குகள், "
                              "குழு புதுப்பிப்புகள் மற்றும் வரவிருக்கும் நிகழ்வுகள். இது "
                              "வாராந்திர ஸ்டூடியோ டைஜெஸ்ட்."),
         ]),
    # ---- code-mixed (Hindi bodies with English jargon; detected as Hindi) ----
    dict(key="mx1", language="hi", mixed=True, bucket="needs_reply", sender=MEGHA_RAO,
         subject="Staging deploy (code-mixed Hindi)",
         why="अंतिम संदेश final API credentials साझा करने का प्रश्न पूछता है",
         reply_points=["final API credentials", "staging server"],
         key_facts=["staging server", "API credentials"],
         msgs=[
             (MEGHA_RAO, "हैलो प्रिया,\n\nहम सह्याद्रि प्रिंट्स में integration test की "
                          "तैयारी कर रहे हैं।\n\nधन्यवाद,\nमेघा"),
             (MEGHA_RAO, "हैलो प्रिया,\n\nstaging server पर deploy करने से पहले, क्या आप final "
                          "API credentials share कर सकते हैं? इस सप्ताह integration test "
                          "पूरा करना है।\n\nधन्यवाद,\nमेघा"),
         ]),
    dict(key="mx2", language="hi", mixed=True, bucket="action", sender=MEGHA_RAO,
         subject="Dashboard final draft (code-mixed Hindi)",
         why="अंतिम संदेश final draft भेजने का ठोस कार्य निर्धारित करता है",
         reply_points=[],
         key_facts=["dashboard का final draft", "20 दिसंबर"],
         msgs=[
             (MEGHA_RAO, "हैलो प्रिया,\n\nकृपया dashboard का final draft 20 दिसंबर तक भेजें। "
                          "review राउंड उसी दिन है।\n\nधन्यवाद,\nमेघा"),
         ]),
    # ---- Telugu: measured honestly, the English-keyword engines cannot read it ----
    dict(key="te1", language="te", mixed=False, bucket="needs_reply", sender=RAVI_TEJA,
         subject="Current mockups (Telugu)",
         why="చివరి సందేశం నమూనాలను పంపమని అడుగుతుంది (ఇంగ్లీషు కీవర్డ్ ఇంజను దీన్ని చదవలేదు)",
         reply_points=["ప్రస్తుత నమూనాలను"],
         key_facts=["గోదావరి మిల్స్", "ప్రస్తుత నమూనాలను"],
         msgs=[
             (RAVI_TEJA, "నమస్కారం ప్రియ,\n\nగోదావరి మిల్స్‌లో కస్టమర్ సమీక్ష సిద్ధత "
                          "జరుగుతోంది.\n\nధన్యవాదాలు, రవి"),
             (RAVI_TEJA, "నమస్కారం ప్రియ,\n\nఈ వారం ముగిశేలోపు ప్రస్తుత నమూనాలను "
                          "పంపగలరా అని తెలియజేయం. బృందాన్ని సమలుప్తు చేయాలి.\n\n"
                          "ధన్యవాదాలు, రవి"),
         ]),
    dict(key="te2", language="te", mixed=False, bucket="action", sender=RAVI_TEJA,
         subject="Expense report (Telugu)",
         why="చివరి సందేశం గడువుతో ఒక పనిని నిర్ణయిస్తుంది",
         reply_points=[],
         key_facts=["ఖర్చుల నివేదికను", "15 లోపు"],
         msgs=[
             (RAVI_TEJA, "నమస్కారం ప్రియ,\n\nదయచేసి డిసెంబర్ 15 లోపు ఖర్చుల నివేదికను "
                          "పంపండి.\n\nధన్యవాదాలు, రవి"),
         ]),
    dict(key="te3", language="te", mixed=False, bucket="waiting", sender=RAVI_TEJA,
         subject="Vendor response (Telugu)",
         why="చివరి సందేశం విక్రేత స్పందన కోసం ఎదురుచూస్తుంది",
         reply_points=[],
         key_facts=["విక్రేత స్పందన కోసం", "ఎదురుచూస్తున్నాము"],
         msgs=[
             (RAVI_TEJA, "నమస్కారం ప్రియ,\n\nమేము విక్రేత స్పందన కోసం ఎదురుచూస్తున్నాము. "
                          "స్పందన వచ్చిన తర్వాత మీకు తెలియజేస్తాము.\n\nధన్యవాదాలు, రవి"),
         ]),
    # ---- Bengali ----
    dict(key="bn1", language="bn", mixed=False, bucket="needs_reply", sender=ANANYA_DAS,
         subject="Current designs (Bengali)",
         why="শেষ বার্তাটি নকশা পাঠাতে বলে (ইংরেজি কীওয়ার্ড ইঞ্জিন এটি পড়তে পারে না)",
         reply_points=["বর্তমান নকশাগুলি"],
         key_facts=["পদ্মা মিডিয়া", "বর্তমান নকশা"],
         msgs=[
             (ANANYA_DAS, "নমস্কার প্রিয়া,\n\nপদ্মা মিডিয়াতে ক্লায়েন্ট পর্যালোচনার প্রস্তুতি "
                           "চলছে।\n\nধন্যবাদ, অনন্যা"),
             (ANANYA_DAS, "নমস্কার প্রিয়া,\n\nএই সপ্তাহের মধ্যে বর্তমান নকশাগুলি পাঠানো যাবে কি "
                           "জানান। দলকে সমন্বয় করতে হবে।\n\nধন্যবাদ, অনন্যা"),
         ]),
    dict(key="bn2", language="bn", mixed=False, bucket="action", sender=ANANYA_DAS,
         subject="Expense report (Bengali)",
         why="শেষ বার্তাটি সময়সীমা দিয়ে একটি কাজ নির্ধারণ করে",
         reply_points=[],
         key_facts=["খরচের প্রতিবেদন", "১৫ তারিখের মধ্যে"],
         msgs=[
             (ANANYA_DAS, "নমস্কার প্রিয়া,\n\nঅনুগ্রহ করে ডিসেম্বর ১৫ তারিখের মধ্যে খরচের "
                           "প্রতিবেদন পাঠান।\n\nধন্যবাদ, অনন্যা"),
         ]),
    dict(key="bn3", language="bn", mixed=False, bucket="waiting", sender=ANANYA_DAS,
         subject="Vendor response (Bengali)",
         why="শেষ বার্তাটি বিক্রেতার উত্তরের জন্য অপেক্ষা করছে",
         reply_points=[],
         key_facts=["বিক্রেতার উত্তরের জন্য", "অপেক্ষা করছি"],
         msgs=[
             (ANANYA_DAS, "নমস্কার প্রিয়া,\n\nআমরা বিক্রেতার উত্তরের জন্য অপেক্ষা করছি। উত্তর "
                           "পেলে জানাব।\n\nধন্যবাদ, অনন্যা"),
         ]),
    # ---- Marathi (Devanagari script; disambiguated from Hindi by function words) ----
    dict(key="mr1", language="mr", mixed=False, bucket="needs_reply", sender=SWAPNIL_DESAI,
         subject="Current mockups (Marathi)",
         why="शेवटचा संदेश मॉकअप्स पाठवण्यासाठी विचारतो (इंग्रजी कीवर्ड इंजिन हे वाचू शकत नाही)",
         reply_points=["सध्याचे मॉकअप्स"],
         key_facts=["कोकण फूड्स", "सध्याचे मॉकअप्स"],
         msgs=[
             (SWAPNIL_DESAI, "प्रिया नमस्कार,\n\nकोकण फूड्समध्ये ग्राहक समीक्षेची तयारी सुरू "
                              "आहे.\n\nधन्यवाद, स्वप्निल"),
             (SWAPNIL_DESAI, "प्रिया नमस्कार,\n\nया आठवड्याच्या अंतापर्यंत सध्याचे मॉकअप्स "
                              "पाठवू शकता का हे कळवा. संघाला संरेखित करायचे आहे.\n\n"
                              "धन्यवाद, स्वप्निल"),
         ]),
    dict(key="mr2", language="mr", mixed=False, bucket="action", sender=SWAPNIL_DESAI,
         subject="Expense report (Marathi)",
         why="शेवटचा संदेश मुदत देऊन एक काम ठरवतो",
         reply_points=[],
         key_facts=["खर्चाचा अहवाल", "१५ तारखेपर्यंत"],
         msgs=[
             (SWAPNIL_DESAI, "प्रिया नमस्कार,\n\nकृपया डिसेंबर १५ तारखेपर्यंत खर्चाचा अहवाल "
                              "पाठवा.\n\nधन्यवाद, स्वप्निल"),
         ]),
    dict(key="mr3", language="mr", mixed=False, bucket="waiting", sender=SWAPNIL_DESAI,
         subject="Vendor response (Marathi)",
         why="शेवटचा संदेश विक्रेत्याच्या उत्तराची वाट पाहत आहे",
         reply_points=[],
         key_facts=["विक्रेत्याच्या उत्तराची", "वाट पाहत आहे"],
         msgs=[
             (SWAPNIL_DESAI, "प्रिया नमस्कार,\n\nआम्ही विक्रेत्याच्या उत्तराची वाट पाहत आहे. "
                              "उत्तर आल्यावर तुम्हाला कळवतो.\n\nधन्यवाद, स्वप्निल"),
         ]),
    # ---- Kannada ----
    dict(key="kn1", language="kn", mixed=False, bucket="needs_reply", sender=VINAY_K,
         subject="Current mockups (Kannada)",
         why="ಕೊನೆಯ ಸಂದೇಶ ಮಾದರಿಗಳನ್ನು ಕಳುಹಿಸಲು ಕೇಳುತ್ತದೆ (ಇಂಗ್ಲಿಷ್ ಕೀವರ್ಡ್ ಎಂಜಿನ್ ಇದನ್ನು ಓದಲಾರದು)",
         reply_points=["ಪ್ರಸ್ತುತ ಮಾದರಿಗಳನ್ನು"],
         key_facts=["ಮಲೆನಾಡು ಟೆಕ್", "ಪ್ರಸ್ತುತ ಮಾದರಿಗಳನ್ನು"],
         msgs=[
             (VINAY_K, "ನಮಸ್ಕಾರ ಪ್ರಿಯಾ,\n\nಮಲೆನಾಡು ಟೆಕ್‌ನಲ್ಲಿ ಗ್ರಾಹಕ ಪರಿಶೀಲನೆಯ ಸಿದ್ಧತೆ "
                        "ನಡೆಯುತ್ತಿದೆ.\n\nಧನ್ಯವಾದ, ವಿನಯ್"),
             (VINAY_K, "ನಮಸ್ಕಾರ ಪ್ರಿಯಾ,\n\nಈ ವಾರದ ಒಳಗೆ ಪ್ರಸ್ತುತ ಮಾದರಿಗಳನ್ನು "
                        "ಕಳುಹಿಸಬಹುದೇ ಎಂದು ತಿಳಿಸಿ. ತಂಡವನ್ನು ಸಮನ್ವಯಗೊಳಿಸಬೇಕು.\n\n"
                        "ಧನ್ಯವಾದ, ವಿನಯ್"),
         ]),
    dict(key="kn2", language="kn", mixed=False, bucket="action", sender=VINAY_K,
         subject="Expense report (Kannada)",
         why="ಕೊನೆಯ ಸಂದೇಶ ಅವಧಿಯೊಂದಿಗೆ ಒಂದು ಕೆಲಸವನ್ನು ನಿಗದಿಪಡಿಸುತ್ತದೆ",
         reply_points=[],
         key_facts=["ವೆಚ್ಚದ ವರದಿಯನ್ನು", "೧೫ ರೊಳಗೆ"],
         msgs=[
             (VINAY_K, "ನಮಸ್ಕಾರ ಪ್ರಿಯಾ,\n\nದಯವಿಟ್ಟು ಡಿಸೆಂಬರ್ ೧೫ ರೊಳಗೆ ವೆಚ್ಚದ "
                        "ವರದಿಯನ್ನು ಕಳುಹಿಸಿ.\n\nಧನ್ಯವಾದ, ವಿನಯ್"),
         ]),
    dict(key="kn3", language="kn", mixed=False, bucket="waiting", sender=VINAY_K,
         subject="Vendor response (Kannada)",
         why="ಕೊನೆಯ ಸಂದೇಶ ಮಾರಾಟಗಾರರ ಪ್ರತಿಕ್ರಿಯೆಗಾಗಿ ಕಾಯುತ್ತಿದೆ",
         reply_points=[],
         key_facts=["ಮಾರಾಟಗಾರರ ಪ್ರತಿಕ್ರಿಯೆಗಾಗಿ", "ಕಾಯುತ್ತಿದ್ದೇವೆ"],
         msgs=[
             (VINAY_K, "ನಮಸ್ಕಾರ ಪ್ರಿಯಾ,\n\nನಾವು ಮಾರಾಟಗಾರರ ಪ್ರತಿಕ್ರಿಯೆಗಾಗಿ ಕಾಯುತ್ತಿದ್ದೇವೆ. "
                        "ಪ್ರತಿಕ್ರಿಯೆ ಬಂದ ನಂತರ ತಿಳಿಸುತ್ತೇನೆ.\n\nಧನ್ಯವಾದ, ವಿನಯ್"),
         ]),
    # ---- Malayalam ----
    dict(key="ml1", language="ml", mixed=False, bucket="needs_reply", sender=DEEPA_N,
         subject="Current designs (Malayalam)",
         why="അവസാന സന്ദേശം ഡിസൈനുകൾ അയയ്ക്കാൻ ചോദിക്കുന്നു (ഇംഗ്ലീഷ് കീവേഡ് എഞ്ചിൻ ഇത് വായിക്കുന്നില്ല)",
         reply_points=["നിലവിലെ ഡിസൈനുകൾ"],
         key_facts=["തേക്കടി ഫാംസിൽ", "നിലവിലെ ഡിസൈനുകൾ"],
         msgs=[
             (DEEPA_N, "നമസ്കാരം പ്രിയാ,\n\nതേക്കടി ഫാംസിൽ ക്ലയന്റ് റിവ്യൂ തയ്യാറെടുപ്പ് "
                        "നടക്കുന്നു.\n\nനന്ദി, ദീപ"),
             (DEEPA_N, "നമസ്കാരം പ്രിയാ,\n\nഈ ആഴ്ചയ്ക്കുള്ളിൽ നിലവിലെ ഡിസൈനുകൾ "
                        "അയയ്ക്കാമോ എന്നറിയിക്കുക. ടീമിനെ ഏകോപിപ്പിക്കണം.\n\n"
                        "നന്ദി, ദീപ"),
         ]),
    dict(key="ml2", language="ml", mixed=False, bucket="action", sender=DEEPA_N,
         subject="Expense report (Malayalam)",
         why="അവസാന സന്ദേശം കാലാവധിയോടെ ഒരു ജോലി നിശ്ചയിക്കുന്നു",
         reply_points=[],
         key_facts=["ചെലവ് റിപ്പോർട്ട്", "15-ന് മുമ്പ്"],
         msgs=[
             (DEEPA_N, "നമസ്കാരം പ്രിയാ,\n\nദയവായി ഡിസംബർ 15-ന് മുമ്പ് ചെലവ് റിപ്പോർട്ട് "
                        "അയക്കുക.\n\nനന്ദി, ദീപ"),
         ]),
    dict(key="ml3", language="ml", mixed=False, bucket="waiting", sender=DEEPA_N,
         subject="Vendor response (Malayalam)",
         why="അവസാന സന്ദേശം വിതരണക്കാരന്റെ മറുപടിക്കായി കാത്തിരിക്കുന്നു",
         reply_points=[],
         key_facts=["വിതരണക്കാരന്റെ മറുപടിക്കായി", "കാത്തിരിക്കുന്നു"],
         msgs=[
             (DEEPA_N, "നമസ്കാരം പ്രിയാ,\n\nഞങ്ങൾ വിതരണക്കാരന്റെ മറുപടിക്കായി "
                        "കാത്തിരിക്കുന്നു. മറുപടി ലഭിച്ചാൽ അറിയിക്കാം.\n\nനന്ദി, ദീപ"),
         ]),
    # ---- Gujarati ----
    dict(key="gu1", language="gu", mixed=False, bucket="needs_reply", sender=SWAPNIL_DESAI,
         subject="Current mockups (Gujarati)",
         why="છેલ્લા સંદેશામાં મોકઅપ્સ મોકલવા વિનંતી છે (અંગ્રેજી કીવર્ડ એન્જિન આ વાંચી શકતું નથી)",
         reply_points=["હાલના મોકઅપ્સ"],
         key_facts=["કોકણ ફૂડ્સ", "હાલના મોકઅપ્સ"],
         msgs=[
             (SWAPNIL_DESAI, "નમસ્તે પ્રિયા,\n\nકોકણ ફૂડ્સમાં ગ્રાહક સમીક્ષાની તૈયારી ચાલે છે.\n\n"
                              "આભાર, સ્વપ્નિલ"),
             (SWAPNIL_DESAI, "નમસ્તે પ્રિયા,\n\nઆ અઠવાડિયાના અંત સુધીમાં હાલના મોકઅપ્સ મોકલી "
                              "શકો છો તે જણાવો. ટીમને સંકલિત કરવી છે.\n\nઆભાર, સ્વપ્નિલ"),
         ]),
    dict(key="gu2", language="gu", mixed=False, bucket="action", sender=SWAPNIL_DESAI,
         subject="Expense report (Gujarati)",
         why="છેલ્લા સંદેશામાં મુદત સાથે એક કાર્ય નક્કી થાય છે",
         reply_points=[],
         key_facts=["ખર્ચનો અહેવાલ", "15 સુધીમાં"],
         msgs=[
             (SWAPNIL_DESAI, "નમસ્તે પ્રિયા,\n\nકૃપા કરીને ડિસેમ્બર 15 સુધીમાં ખર્ચનો અહેવાલ "
                              "મોકલો.\n\nઆભાર, સ્વપ્નિલ"),
         ]),
    dict(key="gu3", language="gu", mixed=False, bucket="waiting", sender=SWAPNIL_DESAI,
         subject="Vendor response (Gujarati)",
         why="છેલ્લા સંદેશામાં વેચાણકર્તાના જવાબની રાહ જોવાઈ રહી છે",
         reply_points=[],
         key_facts=["વેચાણકર્તાના જવાબની", "રાહ જોઈએ છીએ"],
         msgs=[
             (SWAPNIL_DESAI, "નમસ્તે પ્રિયા,\n\nઅમે વેચાણકર્તાના જવાબની રાહ જોઈએ છીએ. જવાબ "
                              "મળે એટલે જણાવીશ.\n\nઆભાર, સ્વપ્નિલ"),
         ]),
]


def _body(m: EmailMessage) -> str:
    """The decoded body (set_content stores multilingual bodies base64 - the
    generator must read the DECODED text, exactly like the product's parser)."""
    return str(m.get_content())


def mid(key: str, i: int) -> str:
    domain = THREADS_BY_KEY[key]["sender"][1].rsplit("@", 1)[-1]
    return f"<s5-{key}-{i}@{domain}>"


THREADS_BY_KEY = {t["key"]: t for t in THREADS}


def build_messages() -> list[tuple[dict, EmailMessage]]:
    """Deterministic: fixed dates stepping 31 hours from BASE_DATE, threading
    headers chaining every reply to its thread's root."""
    out: list[tuple[dict, EmailMessage]] = []
    step = 0
    for t in THREADS:
        root_id = mid(t["key"], 1)
        thread_base = BASE_DATE + timedelta(hours=37 * step)  # one weekday per thread
        step += len(t["msgs"])
        for i, (snd, body) in enumerate(t["msgs"], start=1):
            when = thread_base + timedelta(minutes=15 * (i - 1))  # same weekday: the
            # store's RFC 2822 string sort stays chronological within the thread
            m = EmailMessage()
            m["From"] = f"{snd[0]} <{snd[1]}>"
            m["To"] = f"{OWNER[0]} <{OWNER[1]}>"
            m["Subject"] = t["subject"]
            m["Date"] = format_datetime(when)
            m["Message-ID"] = mid(t["key"], i)
            if i > 1:
                m["In-Reply-To"] = root_id
                m["References"] = root_id
            if t.get("list_unsub"):
                m["List-Unsubscribe"] = f"<https://{snd[1].rsplit('@', 1)[-1]}/unsubscribe>"
                m["Precedence"] = "bulk"
            m.set_content(body)
            out.append((t, m))
    return out


def serialize(pairs: list[tuple[dict, EmailMessage]]) -> str:
    """Unix-mbox serialization (parses with the stdlib mailbox.mbox reader)."""
    chunks: list[str] = []
    for _, m in pairs:
        sender_addr = str(m["From"]).split("<")[-1].rstrip(">")
        when = str(m["Date"])
        text = m.as_string()
        if not text.endswith("\n"):
            text += "\n"
        chunks.append(f"From {sender_addr} {when}\n{text}\n")
    return "".join(chunks)


def ask_sentence(body: str) -> str:
    """The span the templates drafter quotes (mirrors the product's splitter:
    the first >= 4-word chunk over '?'/danda, terminator preserved)."""
    text = " ".join((body or "").split())
    for chunk in text.replace("?", "?\u0000").replace("।", "।\u0000").split("\u0000"):
        chunk = chunk.strip()
        if len(chunk.split()) >= 4:
            if not chunk.endswith((".", "!", ":", "।")):
                return chunk + "?"
            return chunk
    return text[:240]


def gold_json(pairs: list[tuple[dict, EmailMessage]]) -> dict:
    by_key: dict[str, list[EmailMessage]] = {}
    for t, m in pairs:
        by_key.setdefault(t["key"], []).append(m)
    threads = []
    for t in THREADS:
        entry = {
            "root_message_id": mid(t["key"], 1),
            "subject": t["subject"],
            "bucket": t["bucket"],
            "why": t["why"],
            "language": t["language"],
            "mixed": bool(t.get("mixed")),
            "sender": f"{t['sender'][0]} <{t['sender'][1]}>",
            "summary_key_facts": t["key_facts"],
        }
        if t["bucket"] == "needs_reply":
            entry["draft_reply_points"] = t["reply_points"]
        threads.append(entry)
    n_messages = len(pairs)
    return {
        "n_threads": len(THREADS),
        "n_messages": n_messages,
        "n_mixed_threads": sum(1 for t in THREADS if t.get("mixed")),
        "languages": sorted({t["language"] for t in THREADS}),
        "note": ("S5/A17 multilingual gold (D7 fictional): the bucket-defining event is "
                 "always the LAST message; summary_key_facts are spans of the extractive "
                 "baseline's spans (subject + lead sentences); draft_reply_points are spans "
                 "of the last message's ask sentence. Generated by scripts/gen_multilingual.py "
                 "(rng-free; byte-identical regeneration)."),
        "threads": threads,
    }


def self_check(pairs: list[tuple[dict, EmailMessage]]) -> list[str]:
    """Deterministic guards (exit 1 on any failure). Returns the failure list."""
    problems: list[str] = []
    by_key: dict[str, list[EmailMessage]] = {}
    for t, m in pairs:
        by_key.setdefault(t["key"], []).append(m)

    sys.path.insert(0, str(ROOT / "src"))
    from inboxpilot.langs import sender_language  # noqa: E402
    from inboxpilot.mailparse import ParsedMessage  # noqa: E402
    from inboxpilot.triage.rules import classify_thread  # noqa: E402

    for t in THREADS:
        msgs = by_key[t["key"]]
        last_body = _body(msgs[-1])

        # every sender is fictional (D7)
        for m in msgs:
            addr = str(m["From"]).rsplit("@", 1)[-1].rstrip(">")
            if not addr.endswith(".example"):
                problems.append(f"{t['key']}: non-fictional sender {addr}")

        # detection agrees with the gold language (incl. hi/mr and the mixed threads)
        parsed = [ParsedMessage(message_id=str(m["Message-ID"]),
                                in_reply_to=m.get("In-Reply-To"),
                                subject=str(m["Subject"]), sender=str(m["From"]),
                                sender_addr=str(m["From"]), date=str(m["Date"]),
                                body=_body(m),
                                has_list_unsubscribe=bool(str(m.get("List-Unsubscribe", "")).strip()))
             for m in msgs]
        got = sender_language(parsed)
        if got != t["language"]:
            problems.append(f"{t['key']}: sender_language={got} gold={t['language']}")

        # reply points are spans of the last message's ask sentence
        if t["bucket"] == "needs_reply":
            ask = ask_sentence(last_body)
            for point in t["reply_points"]:
                if point not in ask:
                    problems.append(f"{t['key']}: reply point {point!r} not in the ask sentence")

        # key facts are spans the EXTRACTIVE baseline includes: the subject or a
        # message's lead sentence (first_sentence over the danda-aware splitter)
        from inboxpilot.textutil import first_sentence

        lead_spans = [str(m["Subject"])]
        for m in msgs:
            lead_spans.append(first_sentence(_body(m)))
        for fact in t["key_facts"]:
            if not any(fact in span for span in lead_spans):
                problems.append(f"{t['key']}: key fact {fact!r} is not an extractive span")

        # the shipped rules engine reproduces gold exactly on supported languages
        # (hi/ta incl. the mixed threads) and genuinely misses on the six
        # unsupported candidates (the honest below-bar record S5 measures)
        bucket, reason = classify_thread(parsed, OWNER[1])
        if t["language"] in ("hi", "ta"):
            if bucket != t["bucket"]:
                problems.append(f"{t['key']}: rules bucket {bucket} != gold {t['bucket']}")
            if not any("\u0900" <= ch <= "\u097F" if t["language"] == "hi"
                       else "\u0B80" <= ch <= "\u0BFF" for ch in reason):
                problems.append(f"{t['key']}: the reason is not in-language: {reason!r}")
        else:
            if bucket != "fyi":
                problems.append(
                    f"{t['key']}: the English keyword engine read {t['language']} as {bucket} "
                    f"- the below-bar record must be an honest miss, not a lucky hit")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=None,
                    help="write multilingual.mbox + gold/multilingual.json under DIR "
                         "(default: the committed fixture paths)")
    args = ap.parse_args()
    out_dir = Path(args.out_dir) if args.out_dir else MAILBOX_DIR
    gold_dir = out_dir / "gold"

    pairs = build_messages()
    problems = self_check(pairs)
    if problems:
        for p in problems:
            print(f"gen_multilingual: FAIL {p}", file=sys.stderr)
        return 1

    (out_dir).mkdir(parents=True, exist_ok=True)
    gold_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "multilingual.mbox").write_text(serialize(pairs), encoding="utf-8")
    (gold_dir / "multilingual.json").write_text(
        json.dumps(gold_json(pairs), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    g = gold_json(pairs)
    print(f"multilingual.mbox: {g['n_messages']} messages / {g['n_threads']} threads "
          f"across {len(g['languages'])} languages "
          f"(hi/ta full depth, {g['n_mixed_threads']} code-mixed, six unsupported candidates)")
    print("gen_multilingual: self-check clean (rules reproduce hi/ta gold; the six "
          "unsupported candidates are honest misses; detection matches gold)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
