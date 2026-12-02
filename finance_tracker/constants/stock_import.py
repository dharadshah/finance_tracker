"""Constants for importing Zerodha tradebook files."""

# Console has used both ISO and day-first dates over the years
ZERODHA_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")

SUPPORTED_SUFFIXES = (".csv",)

# Only cash-market equity trades build stock holdings. A blank segment is
# treated as equity because older exports had no segment column.
EQUITY_SEGMENTS = ("EQ", "")

DEFAULT_EXCHANGE = "NSE"

# Shares in a demat account are not tied to an exchange: a stock bought on NSE
# can be sold on BSE. Holdings are therefore built per ISIN across exchanges,
# and stored under this exchange when the stock has traded there (prices are
# fetched for the stored exchange).
PREFERRED_HOLDING_EXCHANGE = "NSE"

# stock_transactions stores Numeric(14, 4). Zerodha exports float noise such
# as 221.399994, so values are rounded to this scale before comparing or storing.
DECIMAL_PLACES = "0.0001"


# The "Equity (external trades)" tradebook (buybacks, IPO allotments, OFS, transfers)
# uses words instead of exchange trade numbers, e.g. trade_id BUYBACK for every
# buyback. Such rows get a stable unique id made from the trade's own details, so
# two buybacks on one day do not collide and re-imports are still skipped.
TRADE_ID_MAX_LENGTH = 50          # stock_transactions.trade_id column
EXTERNAL_TRADE_ID_HASH_CHARS = 16
BUYBACK_TRADE_ID = "BUYBACK"      # prefix of buyback trade ids (tender offers via Console)
# Appended to a stock's key so buyback tenders are not netted with same-day trades
BUYBACK_NETTING_SUFFIX = "|buyback"


class TradeType:
    BUY  = "buy"
    SELL = "sell"
    ALL  = (BUY, SELL)


class TradebookColumn:
    SYMBOL     = "symbol"
    ISIN       = "isin"
    TRADE_DATE = "trade_date"
    EXCHANGE   = "exchange"
    SEGMENT    = "segment"
    TRADE_TYPE = "trade_type"
    QUANTITY   = "quantity"
    PRICE      = "price"
    TRADE_ID   = "trade_id"
    ORDER_ID   = "order_id"
    EXECUTION_TIME = "order_execution_time"

    REQUIRED = (SYMBOL, TRADE_DATE, EXCHANGE, TRADE_TYPE, QUANTITY, PRICE, TRADE_ID)


class StockImportMessages:
    UNSUPPORTED_FILE  = "{filename}: only CSV tradebooks are supported. In Zerodha Console, download the tradebook as CSV."
    UNREADABLE_FILE   = "{filename}: could not read the file ({error})."
    EMPTY_FILE        = "{filename}: the file is empty."
    MISSING_COLUMNS   = "{filename}: not a Zerodha tradebook, missing columns: {columns}."
    ACCOUNT_NOT_FOUND = "Account {account_id} does not exist."
    NO_FILES          = "No files were uploaded."
    BAD_ROW           = "{filename} row {row}: {error}"
    CONFLICTING_TRADE = (
        "{filename} row {row}: trade {trade_id} on {exchange} {trade_date} is already stored "
        "with different details ({stored}) and was not imported. Check this trade."
    )
    OVERSOLD          = (
        "{symbol}: on {sell_date} sold {sold} but only {held} were held across NSE and BSE "
        "(short by {quantity}). Buys before this date are missing from the imported tradebooks, "
        "or shares came from a bonus, split or transfer-in."
    )
    SKIPPED_SEGMENTS  = "{filename}: {count} non-equity rows skipped (segments: {segments})."
