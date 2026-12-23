# LLM-Based High-Precision Detection of Vulnerable Method APIs in Third-Party Libraries (ICSE 2027)

This repository contains the official implementation and dataset for the paper **"LLM-Based High-Precision Detection of Vulnerable Method APIs in Third-Party Libraries"**.

---

## Repository Structure

| Path | Contents |
|---|---|
| `runners/` | Entry points. `agentic_sheet.py` is VMSpot. `agentic_sheet_cve_only.py`, `agentic_sheet_commit_only.py`, `agentic_sheet_commit.py` and `agentic_sheet_websearch.py` are the CVE, VFC, CVE+VFC and CVE+VFC+Web Search baselines. `auto_batch_runner.py` runs one of them over a whole dataset. `agentic_codex_cli.py` and `batch_codex_cli_runner.py` run the Codex baseline. |
| `wrappers/` | LLM clients (Gemini, OpenAI, Claude, Ollama, vLLM and an OpenAI-compatible gateway), Phoenix tracing, CVE description fetching and Google Sheets I/O. |
| `tools/` | Checkout of the pre-fix and post-fix snapshots, AST differencing (`ast_diff_external.py`), the scoring script (`calculate_score.py`), the paper's tables (`make_tables.py`), the VAScanner analysis (`vascanner_policy.py`) and the repository cloning for Codex (`clone_repos.py`). |
| `libs/gumtree/` | Pre-compiled GumTree used for AST differencing. |
| `data/dataset.csv` | Development dataset: 184 CVE entries with 627 labeled vulnerable methods (VMs), in column `Root cause description` (one method per line). |
| `data/holdout.csv` | Temporal holdout dataset: 30 CVE entries with 58 labeled VMs, in the same format. |
| `data/Data-final-184.xlsx` | Per-entry predictions, token usage and running time of every approach and LLM on the development dataset (one tab per experiment). |
| `data/Data-new-30.xlsx` | The same for the holdout dataset. |
| `data/cve_descriptions.db` | SQLite cache of the CVE descriptions used in the experiments. |
| `file_dataset/` | For each development entry, the files changed by its fix commit: `before/` (pre-fix), `after/` (post-fix), `commit.patch` and `shas.json`. Provided for offline inspection; the pipeline checks out the repositories itself. |
| `ast_diff_output/`, `ast_diff_output_holdout/` | The method-level AST diff that VMSpot reconstructed for each development and holdout entry. |

In `file_dataset/NNN_*`, `ast_diff_output/N.json` and `ast_diff_output_holdout/N.json`, the number is the entry's row in the dataset sheet, counting the header as row 1 (the first entry is 2).

---

## Prerequisites

Ensure the following dependencies are installed:

* **Python**: 3.10.12
* **Java**: JDK 17+ (Required for GumTree)
* **Git**: Version control system
* **Docker**: Version 28.3.3 (Build 980b856)
* **Ollama**: 0.14.2
* **vLLM** (optional): serves `gpt-oss-120b` for the holdout and repeated runs
* **Codex CLI** (optional): for the Codex baseline

---

## Installation & Configuration

### 1. Project Setup

Clone the repository or download the source code, then navigate to the project directory. Run all commands below from the project root.

### 2. Install Python Dependencies

Use Python 3.10; the experiments were run with Python 3.10.12, and `requirements.txt` pins the package versions used there.

```bash
python3.10 -m venv .venv
source .venv/bin/activate  # Linux

pip install -r requirements.txt
```

### 3. Configure GumTree

This project utilizes GumTree for AST Diff analysis. Pre-compiled binaries are provided in the `libs/gumtree/bin` directory, and `config.py` uses `libs/gumtree/bin/gumtree` by default, so nothing needs to be configured beyond the JDK listed in Prerequisites. To use another GumTree installation, set `GUMTREE_BIN` to its executable (the binary, not the folder).

### 4. Start Services

To enable web search and fetching capabilities (SearXNG and Crawl4AI) for local models, first give SearXNG its own secret key, then start the containers:

```bash
sed -i "s/ultrasecretkey/$(openssl rand -hex 32)/" searxng-settings.yml
docker compose up -d
```

To enable trace logging for prompts and LLM responses (Phoenix):

```bash
source .venv/bin/activate
phoenix serve
```

To start the local `gpt-oss:120b` (at least 66GB VRAM required):

```bash
ollama run gpt-oss:120b
```

To serve it with vLLM instead (model type `ollama-vllm`), with the settings described in the paper (a 131,072-token context and no prompt caching):

```bash
vllm serve openai/gpt-oss-120b --max-model-len 131072 --no-enable-prefix-caching
```

### 5. Environment Variables

Configure API keys and, if needed, the service addresses. These can be exported in the terminal or added to your shell configuration (`~/.bashrc` or `~/.zshrc`).

**Service Addresses (optional):**

The defaults point to the services started on the same machine by `docker compose up -d` and to a local Ollama, so set these only if a service runs elsewhere:

```bash
# export SEARXNG_URL="http://your-host:18080/search"    # default http://localhost:18080/search
# export CRAWL4AI_URL="http://your-host:11235/crawl"    # default http://localhost:11235/crawl
# export OLLAMA_HOST="http://your-host:11434"           # default http://localhost:11434
```

**Model API Keys (Configure as needed):**

```bash
export GOOGLE_API_KEY="your-google-api-key"
export ANTHROPIC_API_KEY="your-anthropic-api-key"
export OPENAI_API_KEY="your-openai-api-key"

# OpenAI-compatible LLM gateway (model type `infron`); Infron by default
export INFRON_KEY="your-gateway-api-key"
# export INFRON_BASE_URL="https://openrouter.ai/api/v1"   # use OpenRouter instead
# export INFRON_PROVIDER="google-vertex"                    # OpenRouter: pin the upstream provider

# vLLM server (model type `ollama-vllm`); default http://localhost:8000/v1
# export VLLM_BASE_URL="http://your-vllm-host:8000/v1"
```

### 6. Google Sheets Setup

1. **Prepare Sheet**: Import `data/Data-final-184.xlsx` into a new Google Sheet (and `data/Data-new-30.xlsx` into another one for the holdout dataset).
2. **Service Account**: Create a Google Cloud Service Account ([Guide](https://developers.google.com/workspace/sheets/api/quickstart/python)).
3. **Credentials**: Download the JSON key file, rename it to `credentials.json`, and place it in the project root.
4. **Permissions**: Share the Google Sheet with the Service Account email (Editor access).
5. **Config**: Replace `YOUR_SPREADSHEET_ID` in `config.py` with the ID in your sheet's URL, or pass `SPREADSHEET_ID=<id>` to `make`.

---

## Usage

### Single Case Analysis

Analyze a specific CVE and commit using different LLM providers. The scripts in `runners/` import modules from the project root, so run them from the root with `PYTHONPATH=.`:

```bash
# Claude
PYTHONPATH=. python runners/agentic_sheet.py \
  --commit-url https://github.com/keycloak/keycloak/commit/86f0a7864f2bdd991d5e24e6844ddabfce0aa6de \
  --cve-link https://www.cve.org/CVERecord?id=CVE-2025-7365 \
  --model-type claude \
  --model-name claude-opus-4-5-20251101 \
  --out result.json \
  --enable-tracing

# Gemini
PYTHONPATH=. python runners/agentic_sheet.py \
  --commit-url https://github.com/keycloak/keycloak/commit/86f0a7864f2bdd991d5e24e6844ddabfce0aa6de \
  --cve-link https://www.cve.org/CVERecord?id=CVE-2025-7365 \
  --model-type gemini \
  --model-name gemini-3.1-pro-preview \
  --out result.json \
  --enable-tracing

# OpenAI
PYTHONPATH=. python runners/agentic_sheet.py \
  --commit-url https://github.com/keycloak/keycloak/commit/86f0a7864f2bdd991d5e24e6844ddabfce0aa6de \
  --cve-link https://www.cve.org/CVERecord?id=CVE-2025-7365 \
  --model-type openai \
  --model-name gpt-5.1 \
  --out result.json \
  --enable-tracing

# GPT-oss:120b (Local)
PYTHONPATH=. python runners/agentic_sheet.py \
  --commit-url https://github.com/keycloak/keycloak/commit/86f0a7864f2bdd991d5e24e6844ddabfce0aa6de \
  --cve-link https://www.cve.org/CVERecord?id=CVE-2025-7365 \
  --model-type ollama \
  --model-name gpt-oss:120b \
  --out result.json \
  --enable-tracing
```

### Batch Analysis

Batch processing is managed via `makefile`, which sets `PYTHONPATH` and writes logs to `logs/`. It defaults to processing `data/dataset.csv`.

```bash
make ollama-ast
make ollama-cve-only
# See makefile for more commands
```

### Model Backends Used in the Paper

| Results | Backend (`--model-type`) | make targets |
|---|---|---|
| GPT-oss-120b on the development dataset (first run of every experiment) | `ollama` | `ollama-ast`, `ollama-commit`, `ollama-cve-only`, `ollama-commit-only`, `ollama-websearch`, `ollama-missing-1/2/3`, `ollama-ast-medium`, `ollama-ast-low` |
| GPT-oss-120b repeated runs (`-1` to `-3`, Table V) and all holdout runs | `ollama-vllm` | `vllm-ast`, `vllm-commit`, `vllm-cve-only`, `vllm-commit-only`, `vllm-ablation-*` (web search stays on Ollama) |
| GPT-5.1 and Claude-4.5-Opus on the development dataset | `openai`, `claude` | `gpt-ast`, `claude-ast`, and the other `gpt-*` / `claude-*` targets |
| GPT-5.1 and Claude-4.5-Opus on the holdout dataset; Gemini-3.1-Pro on both datasets | `infron` (Infron; part of the Gemini-3.1-Pro runs went through OpenRouter pinned to `google-vertex`) | `gateway-gpt-ast`, `gateway-claude-ast`, `gateway-gemini-*` |
| Codex | Codex CLI | `codex` |

All LLMs run with high reasoning effort except the Medium and Low ablation configurations and Codex (see below).

### Holdout Dataset

Import `data/Data-new-30.xlsx` into a Google Sheet, then pass the holdout dataset and that sheet on the command line. For example:

```bash
H="DATASET_CSV=data/holdout.csv OUTPUTS_ROOT=outputs/holdout SPREADSHEET_ID=<holdout sheet id>"
make vllm-ast $H                     # VMSpot with gpt-oss-120b; add RUN=-1 for a repeated run
make vllm-cve-only $H                # CVE, VFC and CVE+VFC baselines: vllm-cve-only, vllm-commit-only, vllm-commit
make ollama-websearch $H TOOL_RESULT_LIMIT=budget
make gateway-gpt-ast $H              # also gateway-claude-ast, gateway-gemini-ast
make vllm-ablation-step1 $H          # ablation: vllm-ablation-step1/2/3, vllm-ablation-medium, vllm-ablation-low
```

On the holdout dataset, web search with gpt-oss limits tool results by a 64K-token context budget (`TOOL_RESULT_LIMIT=budget`) instead of capping every result at about 2,000 tokens.

### Codex Baseline

1. Install the [Codex CLI](https://github.com/openai/codex) and configure the model in `~/.codex/config.toml`. Our runs used:

   ```toml
   model = "gpt-5.1-codex-max"
   model_reasoning_effort = "medium"
   ```

   For the holdout dataset we reached the same model through OpenRouter (`model = "openai/gpt-5.1-codex-max"` with an `openrouter` model provider, `CODEX_HOME` pointing at that configuration, and `CODEX_MODEL=openai/gpt-5.1-codex-max`).
2. Clone the projects: `make clone-repos` (or `make clone-repos DATASET_CSV=data/holdout.csv`). The clones go to `repo/`; set `CODEX_REPO_DIR` to use another folder.
3. Run `make codex` (the `Codex result` tab of the sheet lists the entries; `CODEX_SHEET` selects another tab).

---

## Reproducing the Paper's Numbers

The per-entry results of every run are in `data/Data-final-184.xlsx` and `data/Data-new-30.xlsx`. From them:

```bash
make tables       # Tables IV-VI, Fig. 6(b) and Fig. 7
make vascanner    # VAScanner row of Table IV (development and holdout datasets)
```

`tools/make_tables.py` lists at the top which tab each table cell comes from. Where an experiment was run four times, the tables use the tabs below:

* Table IV, VMSpot: `VMSpot-gpt-oss-120b-high` (development) and `VMSpot-gpt-oss-120b-high-1` (holdout).
* Table V: the four runs (no suffix, `-1`, `-2`, `-3`) of `VMSpot-gpt-oss-120b-high`, `ablation_study-noStep1-high`, `ablation_study-noStep2-high`, `ablation_study-noStep3-high`, `ablation_study-medium` and `ablation_study-low` (mean ± standard deviation).
* Table VI and Fig. 7, development / holdout: GPT-oss-120b `VMSpot-gpt-oss-120b-high` / `-1`; GPT-5.1 `VMSpot-gpt5.1-high` / `VMSpot-gpt5.1-high`; Claude-4.5-Opus `VMSpot-claude4.5-high` / `-1`; Gemini-3.1-Pro `VMSpot-gemini3.1-high-1` / `VMSpot-gemini3.1-high`.

In the tab names, `noStepN` is the configuration without analysis step N (V1–V3 in the paper), and `medium` / `low` are the full prompt with medium / low reasoning effort.

In the result column (`llm_result`), `FAILED: token limit exceeded` marks a request that exceeded the model's context limit. Such entries have no prediction: they stay in the denominators with no retrieved VMs and are not counted in the Suc column.

---

## Script Arguments

### Core Analysis (`runners/agentic_sheet.py`)

**Required Parameters:**
- `--commit-url`: GitHub Commit URL
- `--cve-link`: CVE Record URL

**Optional Parameters:**
- `--model-type`: Model backend (gemini, claude, openai, ollama, ollama-vllm, infron). Default: `gemini`
- `--model-name`: Specific model version (e.g., `gemini-3.1-pro-preview`; for `infron`, the gateway's model ID such as `google/gemini-3.1-pro-preview`)
- `--out`: Output file path. Default: `agent_output.json`
- `--upload-to-sheet`: Enable upload to Google Sheets (flag)
- `--enable-tracing`: Enable Phoenix tracing (flag)
- `--missing-step`: Ablation study - step to skip (0-3). Default: 0 (No skip)
- `--think`: Reasoning effort for `ollama`, `ollama-vllm` and `infron` (low, medium, high). Default: `high`

### Batch Runner (`runners/auto_batch_runner.py`)

Used for automated dataset processing.

**Parameters:**
- `--start-row`: Starting row index (inclusive)
- `--end-row`: Ending row index (inclusive)
- `--no-skip-processed`: Force reprocessing of rows that already have results
- `--sheet-name`: Target Google Sheet tab name
- `--py-name`: Script to execute (e.g., `agentic_sheet_cve_only` for ablation, located in `runners/` directory)

The dataset is read from `DATASET_CSV` (default `data/dataset.csv`) and the per-entry outputs go to `OUTPUTS_ROOT/<sheet name>/` (default `outputs/`).

---

## Results & Evaluation

### JSON Output

The analysis generates a JSON file with identified vulnerable methods:

```json
{
  "vulnerable_methods": [
    {
      "rank": 1,
      "method": "com.example.SecureUtils.validate(String input)"
    },
    {
      "rank": 2,
      "method": "..."
    }
  ]
}
```

### Google Sheets Output

If `--upload-to-sheet` is enabled, the following metrics are logged:

* **Vulnerable Methods**: Model predictions.
* **Token Usage**: Input/Output token counts.
* **Duration**: Analysis time per instance.
