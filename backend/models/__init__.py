"""CSIP domain models.

Importing all model modules eagerly so SQLAlchemy can resolve string-named
relationships (e.g. ``relationship("CompetitorDomain")``) at mapper-configure
time. Without this, the first ORM operation against ``Project`` raises
``InvalidRequestError: failed to locate a name ('CompetitorDomain')``.
"""

from models import (  # noqa: F401
    audit,
    billing,
    competitor,
    domain,
    gap,
    notification,
    ontology,
    strategy,
    task_run,
)
