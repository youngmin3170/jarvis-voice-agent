from .weather import get_current_weather, get_weather_forecast
from .search import search_web, fetch_webpage_content
from .files import list_directory, read_file, write_file, delete_file, delete_directory
from .terminal import run_python_script
from .knowledge import build_knowledge_base, search_knowledge_base
from .finance_data import analyze_ticker_exit
from .sector_scanner import scan_industry_etfs, analyze_industry_sentiment
from .portfolio_cache import upsert_position, get_cached_portfolio, update_portfolio_watermarks, sync_brokerage_holdings, close_position
# Export all active tools to main.py
ALL_TOOLS = [
    get_current_weather,
    get_weather_forecast,
    search_web,
    fetch_webpage_content,
    list_directory,
    read_file,
    write_file,
    delete_file,
    delete_directory,
    run_python_script,
    build_knowledge_base,
    search_knowledge_base,
    analyze_ticker_exit,
    scan_industry_etfs,
    analyze_industry_sentiment,
    upsert_position,
    get_cached_portfolio,
    update_portfolio_watermarks,
    sync_brokerage_holdings,
    close_position
]