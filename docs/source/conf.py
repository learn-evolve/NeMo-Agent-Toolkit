"""Sphinx configuration for the harness docs.

Phase 0 lands a minimal myst-parser + sphinx-mermaid setup so the
architecture diagrams render. Other extensions added as docs grow.
"""

from __future__ import annotations

project = "learning-harness"
author = "Maurice Project"
release = "0.2.0"

extensions = [
    "myst_parser",
    "sphinx_copybutton",
    "sphinx_design",
    "sphinx_mermaid",
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
]

myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "tasklist",
]

source_suffix = {
    ".md": "markdown",
    ".rst": "restructuredtext",
}

templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

html_theme = "alabaster"
html_static_path = ["_static"]
