project = "Auto Load Balance (AutoLB)"
author = "Barcelona Supercomputing Center"

extensions = ["myst_parser"]
myst_enable_extensions = ["dollarmath"]
myst_heading_anchors = 4
exclude_patterns = ["_build"]

html_theme = "pydata_sphinx_theme"
html_title = "AutoLB"
html_favicon = "_static/autolb-icon.svg"
templates_path = ["_templates"]
html_sidebars = {
    "index": [],
    "**": ["sidebar-collapse.html", "autolb-navigation.html"],
}
html_theme_options = {
    "show_toc_level": 2,
    "logo": {
        "image_light": "_static/autolb-logo.svg",
        "image_dark": "_static/autolb-logo-dark.svg",
        "alt_text": "AutoLB home",
    },
}
