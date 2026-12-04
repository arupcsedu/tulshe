"""Shared lexical cues for explicitly named sources, never semantic authority.

The caller normalizes question and title terms with the same tokenizer. A title
needs two matching terms unique within this collection; broad topic words alone
cannot narrow discovery. IDs are opaque and may be captured IDs or literal URLs.
"""
from collections import Counter


def focus_ids(query_terms, rows):
    """Return strongly named row IDs, or an empty set to preserve broad scope."""
    if not isinstance(query_terms, (set, frozenset)) or not all(isinstance(t, str) and t for t in query_terms):
        raise ValueError('Normalized question terms must be a set of nonempty strings')
    if not isinstance(rows, (list, tuple)) or len(rows) > 128:
        raise ValueError('Source focus requires at most128 explicit title rows')
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'id', 'terms'}
                or not isinstance(row['id'], str) or not 1 <= len(row['id']) <= 2048
                or row['id'] in seen or not isinstance(row['terms'], frozenset)
                or len(row['terms']) > 1024 or not all(isinstance(t, str) and t for t in row['terms'])):
            raise ValueError('Source focus needs unique IDs and normalized frozen title terms')
        seen.add(row['id'])
    frequencies = Counter(term for row in rows for term in row['terms'])
    unique = {term for term, count in frequencies.items() if count == 1}
    return {row['id'] for row in rows if len(query_terms & row['terms'] & unique) >= 2}
