"""Bank transaction categories that count as money available to reinvest in stocks."""

DIVIDEND_CATEGORIES = ("Dividends",)
INTEREST_CATEGORIES = ("Interest",)
# Redemption > Stock Refund (also matches the name Stock Redemption, if renamed)
STOCK_REDEMPTION_CATEGORIES = ("Stock Refund", "Stock Redemption")

REDEMPTION_CATEGORIES = DIVIDEND_CATEGORIES + INTEREST_CATEGORIES + STOCK_REDEMPTION_CATEGORIES
