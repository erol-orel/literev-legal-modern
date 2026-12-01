"""Django side of the legal research assistant (docs/legal-research.md).

The research engine itself is the framework-free ``lr_research`` package; it
only talks to the outside world through the ports in
``lr_contracts.research``. This package provides the app's implementations of
those ports and everything around a research job:

- ``case_law``: ``CaseLawSearchPort`` over the per-source Elasticsearch
  indexes, plus the decision lookup behind the decision viewer.
- ``llm``: ``LLMPort`` over OpenAI (JSON mode) or Hactar.
- ``statutes``: the ``StatutePort`` factory over the Fedlex article index.
- ``runner``: the body of the ``run_legal_research`` Celery task.
- ``service``: validation, creation, listing and deletion for the REST API.
- ``report``: the Word (.docx) export of a memo.
"""
