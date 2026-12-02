from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from finance_tracker.database import get_session, init_db
from finance_tracker.services.category_targets import seed_category_targets
from finance_tracker.services.stock_sectors import seed_sector_targets
from finance_tracker.api.routers import accounts, transactions, categories, import_, rules, mutual_funds, stocks
from finance_tracker.api.routers import alt_investments
from finance_tracker.api.routers import user_profile
from finance_tracker.api.routers import stock_reinvestment
from finance_tracker.api.routers import mf_advisor
from finance_tracker.api.routers import portfolio_analysis
from finance_tracker.api.routers import stock_advisor
from finance_tracker.api.routers import stock_rebalance
from finance_tracker.api.routers import advisor_control



@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with get_session() as session:      # agreed category targets, if none saved yet
        seed_category_targets(session)
        seed_sector_targets(session)       # planned stock sector allocation, if none saved
    yield


app = FastAPI(
    title="Finance Tracker API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts.router)
app.include_router(transactions.router)
app.include_router(categories.router)
app.include_router(import_.router)
app.include_router(rules.router)
app.include_router(mutual_funds.router)
app.include_router(stocks.router)
app.include_router(alt_investments.router)
app.include_router(user_profile.router)
app.include_router(stock_reinvestment.router)
app.include_router(mf_advisor.router)
app.include_router(portfolio_analysis.router)
app.include_router(stock_advisor.router)
app.include_router(stock_rebalance.router)
app.include_router(advisor_control.router)

