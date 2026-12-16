FROM python:3.11-slim

# Install quantitative backtesting & charting libraries once into the image
RUN pip install --no-cache-dir \
    numpy \
    pandas \
    yfinance \
    matplotlib

WORKDIR /app