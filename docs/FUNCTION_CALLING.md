# Native function calling

[AgentEngine](../backend/app/agents/engine.py) supplies Pydantic-derived function schemas to Ollama. It receives requested calls, checks the configured tool list and sends the decoded arguments to [BusinessTools](../backend/app/tools/business.py). The tool service validates arguments, uses the session contact, records a safe event, and returns a structured result. The agent feeds read results back to the model within a bounded tool loop.

For an explicit appointment change, the next model request offers the lookup or preview tool appropriate to the current step. If a model returns prose during an unambiguous lookup or preview step, it gets one structured JSON request with the validated tool name and exact arguments. The same tool validator handles that request. A preview still needs separate caller approval.

```mermaid
flowchart LR
    Q[Caller asks to book] --> A[Native tool selection]
    A --> V[Validated slot or operation preview]
    V --> C[Explicit approval of exact proposal]
    C --> T[SQLite transaction]
    T --> R[Authoritative localized result]
```

Booking, rescheduling and cancellation preview the exact change with a five-minute confirmation. The caller approves the pending proposal by button or explicit recognized affirmation. The model's `confirm_booking` function cannot approve on their behalf. Tokens are scoped to the session and contact, and the commit rechecks slot availability and appointment revision. A repeat request with a resolved token returns the original result. Unique indexes stop duplicate reservations under concurrency.

The contact is selected inside the fictional workspace. A supplied phone number does not grant access. The live conversation result comes from the transaction and the cancellation takes effect only after approval. No real scheduling system is connected.
