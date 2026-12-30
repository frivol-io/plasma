import doctest
import os
import sys

sys.path.insert(0, os.path.abspath("../python"))

import plasma  # noqa: E402

project = "Plasma"
author = "The Plasma Authors"
copyright = "2026, The Plasma Authors"
release = plasma.__version__

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.doctest",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
]

source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
exclude_patterns = ["_build", "requirements.txt"]
myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

html_theme = "pydata_sphinx_theme"
html_title = "Plasma"
html_theme_options = {
    "github_url": "https://github.com/frivol-io/plasma",
    "navbar_align": "left",
    "show_toc_level": 2,
    "announcement": "Plasma is pre-alpha. Pages describe the target design; see each page's status note.",
}

# NORMALIZE_WHITESPACE lets an example break a long result over several lines.
doctest_default_flags = (
    doctest.ELLIPSIS
    | doctest.IGNORE_EXCEPTION_DETAIL
    | doctest.DONT_ACCEPT_TRUE_FOR_1
    | doctest.NORMALIZE_WHITESPACE
)
