LOGS_DIR := logs
$(shell mkdir -p $(LOGS_DIR))
export PYTHONUNBUFFERED=1
export PYTHONPATH=.

.PHONY: ollama-ast gemini-ast gpt-ast claude-ast claude-commit gemini-commit gpt-commit ollama-commit claude-cve-only gemini-cve-only gpt-cve-only ollama-cve-only claude-commit-only gemini-commit-only gpt-commit-only ollama-commit-only ollama-websearch claude-websearch gemini-websearch gpt-websearch ollama-missing-1 ollama-missing-2 ollama-missing-3 ollama-ast-medium ollama-ast-low vllm-ast vllm-commit vllm-cve-only vllm-commit-only vllm-ablation-step1 vllm-ablation-step2 vllm-ablation-step3 vllm-ablation-medium vllm-ablation-low gateway-gpt-ast gateway-claude-ast gateway-gemini-ast gateway-gemini-commit gateway-gemini-cve-only gateway-gemini-commit-only gateway-gemini-websearch codex clone-repos tables vascanner eval-claude-cve-only eval-gemini-cve-only eval-gpt-cve-only eval-ollama-cve-only eval-claude-commit-only eval-gemini-commit-only eval-gpt-commit-only eval-ollama-commit-only eval-all eval-all-cve-only eval-all-commit-only

# VMSpot
ollama-ast:
	SHEET_NAME="VMSpot-gpt-oss-120b-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$${SHEET_NAME}_$$TIMESTAMP.log"

gemini-ast:
	SHEET_NAME="VMSpot-gemini3.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type gemini --model-name gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$${SHEET_NAME}_$$TIMESTAMP.log"

gpt-ast:
	SHEET_NAME="VMSpot-gpt5.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type openai --model-name gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$${SHEET_NAME}_$$TIMESTAMP.log"

claude-ast:
	SHEET_NAME="VMSpot-claude4.5-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$${SHEET_NAME}_$$TIMESTAMP.log"

# CVE+commit
claude-commit:
	SHEET_NAME="CVE+commit-claude4.5"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_commit --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/claude-commit_$$TIMESTAMP.log

gemini-commit:
	SHEET_NAME="CVE+commit-gemini3.1"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_commit --start-row 1 --end-row 187 --model-type gemini --model-name gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gemini-commit_$$TIMESTAMP.log

gpt-commit:
	SHEET_NAME="CVE+commit-gpt5.1"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_commit --start-row 1 --end-row 187 --model-type openai --model-name gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gpt-commit_$$TIMESTAMP.log

ollama-commit:
	SHEET_NAME="CVE+commit-gpt-oss-120b"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_commit --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-commit_$$TIMESTAMP.log


# CVE only
claude-cve-only:
	SHEET_NAME="CVE-only-Claude4.5-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/claude-cve-only_$$TIMESTAMP.log

gemini-cve-only:
	SHEET_NAME="CVE-only-gemini3.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only --start-row 1 --end-row 187 --model-type gemini --model-name gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gemini-cve-only_$$TIMESTAMP.log

gpt-cve-only:
	SHEET_NAME="CVE-only-gpt5.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only --start-row 1 --end-row 187 --model-type openai --model-name gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gpt-cve-only_$$TIMESTAMP.log

ollama-cve-only:
	SHEET_NAME="CVE-only-gpt-oss-120b-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-cve-only_$$TIMESTAMP.log

# Commit only
claude-commit-only:
	SHEET_NAME="commit-only-claude4.5-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/claude-commit-only_$$TIMESTAMP.log

gemini-commit-only:
	SHEET_NAME="commit-only-gemini3.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only --start-row 1 --end-row 187 --model-type gemini --model-name gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gemini-commit-only_$$TIMESTAMP.log

gpt-commit-only:
	SHEET_NAME="commit-only-gpt5.1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only --start-row 1 --end-row 187 --model-type openai --model-name gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gpt-commit-only_$$TIMESTAMP.log

ollama-commit-only:
	SHEET_NAME="commit-only-gpt-oss-120b-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-commit-only_$$TIMESTAMP.log

# Websearch
ollama-websearch:
	SHEET_NAME="CVE+Commit+Websearch-gpt-oss"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_websearch --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-websearch_$$TIMESTAMP.log

claude-websearch:
	SHEET_NAME="CVE+Commit+Websearch-claude4.5"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_websearch --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/claude-websearch_$$TIMESTAMP.log

gemini-websearch:
	SHEET_NAME="CVE+Commit+Websearch-gemini3.1"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_websearch --start-row 1 --end-row 187 --model-type gemini --model-name gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gemini-websearch_$$TIMESTAMP.log

gpt-websearch:
	SHEET_NAME="CVE+Commit+Websearch-gpt5.1"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 -u runners/auto_batch_runner.py --py-name agentic_sheet_websearch --start-row 1 --end-row 187 --model-type openai --model-name gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME \
	&& python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/gpt-websearch_$$TIMESTAMP.log


# Ablation study
ollama-missing-1:
	SHEET_NAME="ablation_study-noStep1-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 1 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-missing-step-1_$$TIMESTAMP.log

ollama-missing-2:
	SHEET_NAME="ablation_study-noStep2-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 2 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-missing-step-2_$$TIMESTAMP.log

ollama-missing-3:
	SHEET_NAME="ablation_study-noStep3-high"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 3 \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-missing-step-3_$$TIMESTAMP.log

ollama-ast-medium:
	SHEET_NAME="ablation_study-medium"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 --think medium \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-full-step-medium_$$TIMESTAMP.log

ollama-ast-low:
	SHEET_NAME="ablation_study-low"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet --start-row 1 --end-row 187 --model-type ollama --model-name gpt-oss:120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name $$SHEET_NAME --missing-step 0 --think low \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name $$SHEET_NAME --write-to-sheet) 2>&1 | tee $(LOGS_DIR)/ollama-full-step-low_$$TIMESTAMP.log


RUN ?=
ROWS = $(if $(ROW),--start-row $(ROW) --end-row $(ROW),--start-row 1 --end-row 187)

vllm-ast:
	SHEET_NAME="VMSpot-gpt-oss-120b-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-commit:
	SHEET_NAME="CVE+commit-gpt-oss-120b$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-cve-only:
	SHEET_NAME="CVE-only-gpt-oss-120b-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-commit-only:
	SHEET_NAME="commit-only-gpt-oss-120b-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

# Ablation study (Table V); the first run of each configuration used Ollama, runs -1 to -3 used vLLM
vllm-ablation-step1:
	SHEET_NAME="ablation_study-noStep1-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 1 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-ablation-step2:
	SHEET_NAME="ablation_study-noStep2-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 2 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-ablation-step3:
	SHEET_NAME="ablation_study-noStep3-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 3 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-ablation-medium:
	SHEET_NAME="ablation_study-medium$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think medium \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

vllm-ablation-low:
	SHEET_NAME="ablation_study-low$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type ollama-vllm --model-name openai/gpt-oss-120b --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think low \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

# Closed models through the gateway (Table VI)
gateway-gpt-ast:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="VMSpot-gpt5.1-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type infron --model-name openai/gpt-5.1 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

gateway-claude-ast:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="VMSpot-claude4.5-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type infron --model-name anthropic/claude-opus-4.5 --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

gateway-gemini-ast:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="VMSpot-gemini3.1-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet $(ROWS) --model-type infron --model-name google/gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" --missing-step 0 --think high \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

# Gemini-3.1-Pro baselines on the development dataset
gateway-gemini-commit:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="CVE+commit-gemini3.1$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit $(ROWS) --model-type infron --model-name google/gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

gateway-gemini-cve-only:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="CVE-only-gemini3.1-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_cve_only $(ROWS) --model-type infron --model-name google/gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

gateway-gemini-commit-only:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="commit-only-gemini3.1-high$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_commit_only $(ROWS) --model-type infron --model-name google/gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

gateway-gemini-websearch:
	@test -n "$$INFRON_KEY" || { echo "ERROR: export INFRON_KEY first"; exit 1; }
	SHEET_NAME="CVE+Commit+Websearch-gemini3.1$(RUN)"; \
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	(python3 runners/auto_batch_runner.py --py-name agentic_sheet_websearch $(ROWS) --model-type infron --model-name google/gemini-3.1-pro-preview --sheet-column "llm_result" --enable-tracing --no-skip-processed --sheet-name "$$SHEET_NAME" \
	&& python3 tools/calculate_score.py --result-column "llm_result" --sheet-name "$$SHEET_NAME" --write-to-sheet) 2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

# Codex baseline (GPT-5.1-Codex-Max through the Codex CLI). Clone the projects first (make clone-repos).
# The sheet tab must list the entries (a copy of the dataset tab); CODEX_SHEET names it
CODEX_SHEET ?= Codex result
CODEX_MODEL ?= gpt-5.1-codex-max
codex:
	TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	python3 runners/batch_codex_cli_runner.py --sheet-name "$(CODEX_SHEET)" --model-name $(CODEX_MODEL) --result-dir codex_result --no-skip-processed $(if $(ROW),--start-row $(ROW) --end-row $(ROW)) \
	2>&1 | tee "$(LOGS_DIR)/$@_$$TIMESTAMP.log"

clone-repos:
	python3 tools/clone_repos.py

# Numbers of Tables IV-VI, Fig. 6(b) and Fig. 7 from data/*.xlsx, and the VAScanner row of Table IV
tables:
	python3 tools/make_tables.py

vascanner:
	python3 tools/vascanner_policy.py
	python3 tools/vascanner_policy.py --holdout

# Evaluate targets
eval-claude-cve-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "CVE-only-Claude4.5-high" --write-to-sheet

eval-gemini-cve-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "CVE-only-gemini3.1-high" --write-to-sheet

eval-gpt-cve-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "CVE-only-gpt5.1-high" --write-to-sheet

eval-ollama-cve-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "CVE-only-gpt-oss-120b-high" --write-to-sheet

eval-claude-commit-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "commit-only-claude4.5-high" --write-to-sheet

eval-gemini-commit-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "commit-only-gemini3.1-high" --write-to-sheet

eval-gpt-commit-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "commit-only-gpt5.1-high" --write-to-sheet

eval-ollama-commit-only:
	python3 -u tools/calculate_score.py --result-column "llm_result" --sheet-name "commit-only-gpt-oss-120b-high" --write-to-sheet

eval-all: eval-all-cve-only eval-all-commit-only

eval-all-cve-only: eval-claude-cve-only eval-gemini-cve-only eval-gpt-cve-only eval-ollama-cve-only

eval-all-commit-only: eval-claude-commit-only eval-gemini-commit-only eval-gpt-commit-only eval-ollama-commit-only