from .concepts import (
    LANGUAGES,
    BooleanQuery,
    Concept,
    ConceptQueryError,
    build_boolean_query,
    concept_prompt,
    format_term,
    normalize_languages,
    parse_concepts,
)
from .parsing import (
    ElasticSearchQueryBuilder,
    Parser,
    date_range_filter,
    extract_after_endroit,
    parse_expression,
    process_search_query,
    process_search_query_elasticsearch,
    tokenize_expression,
    validate_expression,
)


def convert_nl_to_boolean(*args, **kwargs):
    raise ModuleNotFoundError(
        "lr_query.convert_nl_to_boolean requires the optional 'litellm' dependency"
    )


try:
    from .boolean_query import (
        convert_nl_to_boolean as _convert_nl_to_boolean,
    )
except ModuleNotFoundError as exc:
    if exc.name != "litellm":
        raise
else:
    convert_nl_to_boolean = _convert_nl_to_boolean

__all__ = [
    "LANGUAGES",
    "BooleanQuery",
    "Concept",
    "ConceptQueryError",
    "ElasticSearchQueryBuilder",
    "Parser",
    "build_boolean_query",
    "concept_prompt",
    "convert_nl_to_boolean",
    "date_range_filter",
    "extract_after_endroit",
    "format_term",
    "normalize_languages",
    "parse_concepts",
    "parse_expression",
    "process_search_query",
    "process_search_query_elasticsearch",
    "tokenize_expression",
    "validate_expression",
]
