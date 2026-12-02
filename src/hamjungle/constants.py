import re

CATALOGUE_KINDS = (
    'problems',
    'complexity_classes',
    'references',
    'hamiltonians',
)

SLUG_PATTERN = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

# Supported result types
RESULT_TYPES = frozenset({
    'complete',
    'hard',
    'membership',
    'algorithm',
    'inapprox',
    'decidable',
    'other',
})

# Supported problem categories
PROBLEM_CATEGORIES = {
    'decision',
    'optimization',
    'sampling',
    'counting',
    'learning',
    'connectivity',
    'simulation',
    'approximation'
}

# Supported venue types
VENUES_Types = {
    'journal',
    'conference',
    'book',
    'thesis',
    'preprint',
    'talk',
    'private'
}

# Supported instance fields
INSTANCE_FIELDS = frozenset({
    'name',
    'equation',
    'conditions',
    'techniques',
    'notes',
    'tags',
})


RED = "\033[31m"
GRN = "\033[32m"
CYN = "\033[36m"
BLD = "\033[1m"
RST = "\033[0m"
