.PHONY: install test ingest run eval eval-offline demo-offline health docker lint

install:          ## Install the package and dev tools
	pip install -e ".[aws,dev]"

test:             ## Run the test suite (offline backend, no model needed)
	pytest -q

health:           ## Check Ollama connectivity and models
	hcloudpolicydesk health

ingest:           ## Build the ChromaDB knowledge base from the policy PDFs
	hcloudpolicydesk ingest

run:              ## Start the Streamlit app
	streamlit run app/streamlit_app.py

eval:             ## Evaluate with the configured backend (Ollama)
	hcloudpolicydesk eval --dataset test_set && hcloudpolicydesk eval --dataset holdout_set

eval-offline:     ## Evaluate with the deterministic offline backend
	HCLOUDPOLICYDESK_BACKEND=offline hcloudpolicydesk eval --dataset test_set && \
	HCLOUDPOLICYDESK_BACKEND=offline hcloudpolicydesk eval --dataset holdout_set

demo-offline:     ## Run the UI without a model server
	HCLOUDPOLICYDESK_BACKEND=offline streamlit run app/streamlit_app.py

docker:           ## Local stack: Ollama + app on http://localhost:8501
	docker compose up --build

lint:
	ruff check src app tests
