# Model Context Protocol

An MCP host owns the user experience and permissions. It launches the VoiceOps server as a subprocess and creates an MCP client. The client initializes an MCP session, discovers tools with `list_tools`, and invokes a chosen tool with structured arguments. This project uses the official Python SDK and stdio transport. The MCP subprocess calls safe FastAPI operations on loopback so the data reflects the running app. [Official Python SDK](https://github.com/modelcontextprotocol/python-sdk).

Run the API first, then run `.\.venv-v2\Scripts\python.exe -m scripts.check_mcp`. The check initializes a real MCP client, discovers the tools, reads business hours, checks live fictional appointment availability and invokes a read-only preview. Add `--knowledge` to test semantic retrieval once the demo documents are indexed. Use the working directory of this repository when configuring `python -m backend.app.mcp.server` in an MCP host.

| Mechanism | Caller | Boundary |
|---|---|---|
| REST | Browser or trusted local script | VoiceOps OpenAPI routes on port 8001 |
| Native function calling | Ollama requests an action | FastAPI validates and executes through BusinessTools |
| MCP | MCP host requests a discovered capability | stdio tool contracts, adapter to safe local REST endpoints |

MCP exposes search, business hours, availability, and a preview that creates no reservation or approval token. Appointment mutation stays inside the separately confirmed conversation flow. Remote MCP registration and host management are outside this demo.
