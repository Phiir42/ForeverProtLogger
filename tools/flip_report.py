"""Render the report of tools/flip_maps.py as Markdown and as one offline HTML page."""


def markdown(report):
    return "\n".join(c["options"][c["picked"]] for c in report["choices"])


def page(report):
    return "<html>"
