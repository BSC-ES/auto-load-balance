import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_reference

project = "Auto Load Balance (AutoLB)"
author = "Barcelona Supercomputing Center"

extensions = ["myst_parser", "sphinx_design"]
myst_enable_extensions = ["dollarmath", "attrs_block", "attrs_inline"]
myst_heading_anchors = 4
exclude_patterns = ["_build"]

html_theme = "pydata_sphinx_theme"
html_title = "AutoLB"
html_favicon = "_static/autolb-icon.svg"
html_static_path = ["_static"]
html_css_files = ["autolb.css"]
templates_path = ["_templates"]
html_sidebars = {
    "index": [],
    "**": ["sidebar-collapse.html", "page-heading.html", "page-toc.html"],
}
html_theme_options = {
    "secondary_sidebar_items": [],
    "show_toc_level": 2,
    "logo": {
        "image_light": "_static/autolb-logo.svg",
        "image_dark": "_static/autolb-logo-dark.svg",
        "alt_text": "AutoLB home",
    },
}


def configure_homepage(app, pagename, templatename, context, doctree):
    if pagename == "index":
        context["theme_show_prev_next"] = False


def setup(app):
    app.connect("source-read", config_reference.render)
    app.connect("build-finished", config_reference.export_schema)
    app.connect("html-page-context", configure_homepage)
