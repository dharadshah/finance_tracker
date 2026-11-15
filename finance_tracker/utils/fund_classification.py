"""Fund category labels (Small Cap, Mid Cap, Flexi Cap ...) from the MFAPI
category text or, failing that, the fund name."""


def classify_fund(scheme_category: str | None, scheme_name: str) -> str:
    """
    Display category such as Small Cap, Mid Cap, Flexi Cap.
    Uses the MFAPI category string first, then the fund name.
    More specific labels are checked first.
    """
    rules = [
        ("large & mid cap", "Large & Mid Cap"),
        ("large and mid cap", "Large & Mid Cap"),
        ("small cap", "Small Cap"),
        ("mid cap", "Mid Cap"),
        ("large cap", "Large Cap"),
        ("flexi cap", "Flexi Cap"),
        ("multi cap", "Multi Cap"),
        ("elss", "ELSS"),
        ("focused", "Focused"),
        ("value", "Value / Contra"),
        ("contra", "Value / Contra"),
        ("overseas", "International"),
        ("nasdaq", "International"),
        ("global", "International"),
        ("us equity", "International"),
        ("us bluechip", "International"),
        ("debt scheme", "Debt"),
        ("gilt", "Debt"),
        ("liquid", "Debt"),
        ("bond", "Debt"),
        ("gold", "Gold"),
        ("index", "Index"),
        ("sectoral", "Sectoral / Thematic"),
        ("thematic", "Sectoral / Thematic"),
        ("defence", "Sectoral / Thematic"),
        ("infrastructure", "Sectoral / Thematic"),
        ("psu", "Sectoral / Thematic"),
        ("banking", "Sectoral / Thematic"),
        ("technology", "Sectoral / Thematic"),
        ("digital", "Sectoral / Thematic"),
    ]
    spellings = (
        ("midcap", "mid cap"),
        ("smallcap", "small cap"),
        ("largecap", "large cap"),
        ("flexicap", "flexi cap"),
        ("multicap", "multi cap"),
    )
    for text in (scheme_category, scheme_name):
        if not text:
            continue
        t = text.lower()
        for old, new in spellings:
            t = t.replace(old, new)
        for keyword, label in rules:
            if keyword in t:
                return label
    return "Other"
