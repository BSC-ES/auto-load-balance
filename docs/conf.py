project = "Auto Load Balance (AutoLB)"
author = "Barcelona Supercomputing Center"

extensions = ["myst_parser"]
myst_enable_extensions = ["dollarmath", "attrs_inline"]
myst_heading_anchors = 4
exclude_patterns = ["_build"]

html_theme = "pydata_sphinx_theme"
html_title = "AutoLB"
html_favicon = "_static/autolb-icon.svg"
html_sidebars = {
    "index": [],
    "**": ["sidebar-collapse.html", "page-toc.html"],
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
