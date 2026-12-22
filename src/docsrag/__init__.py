"""Question answering over company docs with hybrid search and checked citations."""

import os

# Unstructured reports usage to its vendor by default. A tool that reads internal
# documents should not, so this is switched off before the library is imported.
os.environ.setdefault("DO_NOT_TRACK", "true")
os.environ.setdefault("SCARF_NO_ANALYTICS", "true")
os.environ.setdefault("UNSTRUCTURED_DISABLE_NOTICE", "1")
