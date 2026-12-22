"""Facts the model may use when writing the cover letter body. It may only describe experience in the resume."""

COVER_LETTER = {
    "about_me": [
        "I am a Senior AI & Backend Software Engineer with 6+ years of experience building production "
        "systems in Python and FastAPI, from data pipelines and REST APIs to GenAI features.",
        "My recent work centres on retrieval-augmented generation: I have built hybrid RAG pipelines that "
        "combine dense vector search with BM25, added evaluation gates so answers stay grounded in their "
        "sources, and connected LLM agents to tools through the Model Context Protocol. At Remora I "
        "shipped a RAG chatbot and async microservices that improved latency by 30%, and I have built "
        "LangGraph-based agents with human-approved remediation.",
        "I care about reliable, governed software. I have worked on RBAC and OAuth2/JWT security, audited "
        "codebases to close vulnerabilities, and kept test coverage high with Pytest and mocking. I also "
        "enjoy mentoring engineers on Python conventions and async patterns.",
    ],
    "sign_off": "Sincerely,",
}
