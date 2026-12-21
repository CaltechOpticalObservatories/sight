# Sphinx configuration for the SIGHT documentation (design + RTC build).

project = "SIGHT"
author = "SIGHT contributors"
copyright = "2026, SIGHT contributors"
release = "draft"

extensions = [
    "myst_parser",
    "sphinxcontrib.mermaid",
    "sphinx_design",
    "sphinx_copybutton",
]

source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
root_doc = "index"
exclude_patterns = ["_build", "build", "Thumbs.db", ".DS_Store"]

# -- MyST --------------------------------------------------------------------
myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "fieldlist",
    "attrs_block",
    "attrs_inline",
]
myst_heading_anchors = 3
# Plain ```mermaid fences render as diagrams here *and* on GitHub.
myst_fence_as_directive = ["mermaid"]

# -- Mermaid -----------------------------------------------------------------
mermaid_light_theme = "default"
mermaid_dark_theme = "dark"
# Size diagrams to their content instead of a fixed 500px box (see custom.css).
mermaid_height = "auto"
# Layout and typography shared by every diagram. Colours live in _static/diagrams.css,
# keyed by the semantic classes (obs, ifc, rt, hw, sup, ...) used in the diagrams.
mermaid_init_config = {
    "startOnLoad": False,
    "fontFamily": '-apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif',
    # useMaxWidth=False keeps each diagram at its natural size instead of stretching
    # small diagrams to the page width; wide ones still shrink to fit (custom.css).
    "flowchart": {
        "curve": "basis",
        "nodeSpacing": 36,
        "rankSpacing": 48,
        "padding": 14,
        "htmlLabels": True,
        "wrappingWidth": 280,
        "useMaxWidth": False,
    },
    "state": {"useMaxWidth": False},
    "mindmap": {"useMaxWidth": False},
    "quadrantChart": {"useMaxWidth": False},
    "sequence": {
        "useMaxWidth": False,
        "mirrorActors": False,
        "actorMargin": 56,
        "messageMargin": 32,
        "boxMargin": 8,
    },
}

# -- HTML / Shibuya ----------------------------------------------------------
html_theme = "shibuya"
html_title = "SIGHT"
html_static_path = ["_static"]
html_css_files = ["custom.css", "diagrams.css"]

html_theme_options = {
    "accent_color": "indigo",
    "color_mode": "auto",
    "nav_links": [
        {"title": "Operations", "url": "operations/home"},
        {"title": "Overview", "url": "overview/index"},
        {"title": "AO Software Stack", "url": "ao-stack/index"},
        {"title": "RTC Design", "url": "rtc/index"},
        {"title": "RTC Build", "url": "rtc_build"},
    ],
    "github_url": "https://github.com/CaltechOpticalObservatories/sight",
}

# Once the repository is on GitHub, enable "Edit this page" links:
# html_context = {
#     "source_type": "github",
#     "source_user": "CaltechOpticalObservatories",
#     "source_repo": "sight",
#     "source_version": "main",
#     "source_docs_path": "/docs/",
# }
