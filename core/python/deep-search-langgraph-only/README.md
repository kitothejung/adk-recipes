# Deep Search — LangGraph Only (Windows)

A command-line research recipe for Windows. LangGraph orchestrates the workflow, Ollama runs the LLM locally on CPU, and Tavily supplies external web search results. Vertex AI and a frontend are not required.

## Run

Install Ollama for Windows, then pull the CPU-friendly, non-thinking Qwen3 4B Instruct model:

~~~cmd
ollama pull qwen3:4b-instruct
~~~

From this recipe directory:

~~~cmd
uv sync
copy app\.env.example app\.env
~~~

Set `TAVILY_API_KEY` in `app/.env`, then run a search directly from CMD:

~~~cmd
uv run python -m app.cli "your research question"
~~~

Approve the plan in the terminal to begin searching. See [README.ko.md](README.ko.md) for the full setup, VS Code debugging, and graph line references.
