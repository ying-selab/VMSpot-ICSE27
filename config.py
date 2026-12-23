import os

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

# External services. The defaults match the local services started by docker-compose.yml (SearXNG, Crawl4AI)
# and a local Ollama; set the environment variables to use servers elsewhere
SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:18080/search")
CRAWL4AI_URL = os.getenv("CRAWL4AI_URL", "http://localhost:11235/crawl")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
CRAWL4AI_API_TOKEN = os.getenv("CRAWL4AI_API_TOKEN", "")  # Bearer token if your Crawl4AI server requires auth; empty = no auth

# gpt-oss-120b served by vLLM's OpenAI-compatible API (model type 'ollama-vllm'); used for the holdout runs
VLLM_BASE_URL = os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1")
# OpenAI-compatible LLM gateway for model type 'infron' (API key in INFRON_KEY). Defaults to Infron;
# set to https://openrouter.ai/api/v1 to use OpenRouter instead
INFRON_BASE_URL = os.getenv("INFRON_BASE_URL", "https://llm.onerouter.pro/v1")
# OpenRouter only: route every request to this upstream provider without fallback (e.g. google-vertex)
INFRON_PROVIDER = os.getenv("INFRON_PROVIDER", "")
# Web search with gpt-oss (Ollama): 'per-result' caps every tool result at ~2000 tokens (development dataset runs);
# 'budget' truncates tool results to what is left of a 64K-token context budget (holdout runs)
TOOL_RESULT_LIMIT = os.getenv("TOOL_RESULT_LIMIT", "per-result")

# GumTree executable for the AST diff; defaults to the copy bundled in libs/gumtree
GUMTREE_BIN = os.getenv("GUMTREE_BIN", os.path.join(PROJECT_ROOT, "libs", "gumtree", "bin", "gumtree"))

# Google Sheets configuration
SCOPES = ['https://www.googleapis.com/auth/spreadsheets']
CREDENTIALS_FILE = 'credentials.json'
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID", "YOUR_SPREADSHEET_ID")  # The ID in your Google Sheet URL: docs.google.com/spreadsheets/d/<ID>/edit

# Dataset the batch runner processes (data/holdout.csv for the holdout dataset)
DATASET_CSV = os.getenv("DATASET_CSV", "data/dataset.csv")

# Column names to extract
CVE_LINK_COLUMN = 'cve_link'
COMMIT_URL_COLUMN = 'github_commit_links'
