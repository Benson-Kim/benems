"""How large a survey may be. Each limit bounds the work one request can cause."""

from __future__ import annotations

MAX_QUESTIONS_PER_VERSION = 100
MAX_RULES_PER_VERSION = 100
MAX_STEPS_PER_VERSION = 20
MAX_STEP_TITLE = 80
MAX_AST_DEPTH = 6
MAX_AST_NODES_PER_RULE = 32
MAX_TOTAL_AST_NODES = 1000
MAX_PIPING_REFS_PER_QUESTION = 5
MAX_DISTINCT_UPSTREAM_VARS_PER_RULE = 6
MAX_BACKWARD_CLOSURE_VARS = 8
# Conditions looked at and answers tried while proving one rule or one repeated answer.
MAX_SOLVER_STEPS = 2_000
# The same for all the proofs of one version, since a hundred of them could each come near the limit.
MAX_TOTAL_SOLVER_STEPS = 40_000

MIN_OPTIONS = 2
MAX_OPTIONS = 50
MAX_ROWS = 20
MIN_COLUMNS = 2
MAX_COLUMNS = 10
MAX_EVIDENCE_FILES = 5
MAX_SHORT_TEXT = 280
MAX_LONG_TEXT = 4000
MAX_LABEL = 500
MAX_OPTION_LABEL = 200
MAX_STATEMENT = 4000
# Paragraphs, headings and list items of one formatted text.
MAX_TEXT_LINES = 500
MAX_LIST_DEPTH = 3
MAX_LIST_START = 999
MAX_LINK = 2000
MAX_LINKED_RUNS = 100
MAX_SCALE = 4
MAX_RELATIVE_DAYS = 36_525

# Fewest people an anonymous figure may stand for.
MIN_ANONYMOUS_GROUP = 5
# A figure of the system below this is given as "fewer than".
MIN_FIGURE = 5
# Anonymous answers are deleted this long after the day their campaign was to close.
ANONYMOUS_RESPONSE_DAYS = 730
DRAFT_DAYS = 30
MAX_AUDIENCE = 5000
