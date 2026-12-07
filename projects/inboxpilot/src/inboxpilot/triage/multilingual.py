"""The rules engine's per-language data (S5/A17): the D5 candidate languages
the shipped triage engine can READ. Hindi and Tamil carry keyword tables and
native reason lines; every other candidate (Telugu, Bengali, Marathi, Kannada,
Malayalam, Gujarati) has NO entry here - the honest record that the English
keyword engine cannot read them (the S5 eval measures exactly this and the
below-bar languages are refused with UNSUPPORTED_LANGUAGE, never silently
guessed).

The construction follows the S0 convention, published: the committed multilingual
fixtures' bucket-defining phrases are drawn from these tables, so the rules
engine reproduces their gold buckets by construction - the same
construction-sharing limitation the English fixtures carry (docs/evidence/S1
limitations), re-published for S5."""
from __future__ import annotations

# per-language waiting phrases (checked against the LAST message's body)
WAITING_WORDS: dict[str, tuple[str, ...]] = {
    "hi": ("इंतज़ार", "प्रतीक्षा", "रुका हुआ", "टाला गया"),
    "ta": ("காத்திருக்கிறோம்", "காத்திருக்க", "ஒத்திவைக்கப்பட்ட"),
}

# per-language task patterns (a concrete request, usually with a deadline)
TASK_PATTERNS: dict[str, tuple[str, ...]] = {
    "hi": ("कृपया", "अंतिम तिथि", "तक भेजें", "तक जमा", "जमा करें", "भेज दें"),
    "ta": ("தயவுசெய்து", "காலக்கெடு", "வரை அனுப்புங்கள்", "சமர்ப்பிக்கவும்"),
}

# native one-line reasons per bucket (UC11: triaged IN the sender's language
# when it is enabled; the English reasons ship for every language without a
# table here - honest, and the pipeline's language flag keeps it visible)
REASONS: dict[str, dict[str, str]] = {
    "hi": {
        "owner_waiting": "थ्रेड का अंतिम संदेश आपका है; यह किसी और का इंतज़ार है",
        "waiting": "अंतिम संदेश किसी तीसरे पक्ष का इंतज़ार करता है (अभी आपसे कोई उत्तर नहीं चाहिए)",
        "needs_reply": "अंतिम संदेश आपसे एक सीधा प्रश्न पूछता है जिसका उत्तर अभी चाहिए",
        "action": "अंतिम संदेश एक ठोस कार्य निर्धारित करता है ({hits})",
        "fyi": "सूचनात्मक; अंतिम संदेश में आपसे कुछ नहीं माँगा गया है",
        "newsletter": "बल्क डाइजेस्ट: List-Unsubscribe/Precedence हेडर, सूचनात्मक सामग्री",
        "promotion": "मार्केटिंग ऑफ़र: List-Unsubscribe हेडर के साथ प्रोमो कीवर्ड ({hits})",
    },
    "ta": {
        "owner_waiting": "இந்த தொடரின் கடைசி செய்தி உங்களுடையது; அது வேறொருவரின் பதிலுக்காக காத்திருக்கிறது",
        "waiting": "கடைசி செய்தி மூன்றாம் தரப்பின் பதிலுக்காக காத்திருக்கிறது (இப்போது உங்களிடம் பதில் தேவையில்லை)",
        "needs_reply": "கடைசி செய்தி உங்களிடம் இப்போதே பதில் தேவைப்படும் நேரடி கேள்வியைக் கேட்கிறது",
        "action": "கடைசி செய்தி ஒரு குறிப்பிட்ட காலக்கெடுவுடன் பணியை நிர்ணயிக்கிறது ({hits})",
        "fyi": "தகவலுக்காக மட்டுமே; கடைசி செய்தியில் உங்களிடம் எதுவும் கோரப்படவில்லை",
        "newsletter": "மொத்த டைஜெஸ்ட்: List-Unsubscribe/Precedence தலைப்புகள், தகவல் உள்ளடக்கம்",
        "promotion": "சந்தைப்படுத்தல் சலுகை: List-Unsubscribe தலைப்புடன் விளம்பர முக்கிய வார்த்தைகள் ({hits})",
    },
}


def supports(lang: str) -> bool:
    """True when the rules engine carries a keyword table for `lang`."""
    return lang in WAITING_WORDS
