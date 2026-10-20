"""Content-sized, paginated dashboard layout shared by every execution mode."""
from __future__ import annotations

from itertools import zip_longest
import json
import textwrap


CARD_WIDTH = 3.0
CARD_GAP = .18
MAX_COLUMNS = 6
MAX_WORKFLOW_HEIGHT = 14.0


def _wrap(text, width, size=9, weight="normal"):
    """Wrap to a physical width, including identifiers without whitespace."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.font_manager import FontProperties

    renderer = RendererAgg(1, 1, 72)
    font = FontProperties(size=size, weight=weight)
    paragraphs = str(text).splitlines() or [""]
    columns = max(map(len, paragraphs)) or 1
    while True:
        lines = [line for paragraph in paragraphs
                 for line in (textwrap.wrap(paragraph, columns) or [""])]
        measured = max(renderer.get_text_width_height_descent(line, font, False)[0]
                       for line in lines)
        if measured <= width * 72 or columns == 1:
            return "\n".join(lines)
        columns = max(1, min(columns - 1, int(columns * width * 72 / measured)))


def _prepare_card(card):
    sections = []
    for key, size, weight in (("title", 10, "bold"), ("geometry", 9, "normal"),
                              ("state", 9, "bold"), ("metrics", 9, "normal"),
                              ("footer", 8.5, "normal")):
        text = card.get(key, "")
        if text:
            wrapped = _wrap(text, CARD_WIDTH - .30, size, weight)
            height = len(wrapped.splitlines()) * size * 1.3 / 72
            sections.append((wrapped, size, weight, height))
    return {**card, "sections": sections,
            "height": .32 + sum(section[3] + .07 for section in sections)}


def _workflow_pages(stages, columns):
    pages, page, height = [], [], 0.0
    for label, cards in stages:
        for start in range(0, len(cards), columns):
            batch = [_prepare_card(card) for card in cards[start:start + columns]]
            card_height = max(card["height"] for card in batch)
            for card in batch:
                card["height"] = card_height
            row_height = card_height + .48
            if page and height + row_height > MAX_WORKFLOW_HEIGHT:
                pages.append(page)
                page, height = [], 0.0
            page.append((label + (" (continued)" if start else ""), batch, row_height))
            height += row_height
    if page:
        pages.append(page)
    return pages


def _draw_workflow(axis, page, columns):
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
    from matplotlib.path import Path

    width = columns * (CARD_WIDTH + CARD_GAP) - CARD_GAP
    height = sum(row[2] for row in page)
    axis.set(xlim=(-.05, width + .55), ylim=(0, height), aspect="equal")
    axis.axis("off")
    axis.set_title("Simulations workflow and measured performance", fontsize=12,
                   fontweight="bold", pad=12)
    top, positions = height, {}
    for label, cards, row_height in page:
        axis.text(0, top - .08, label, fontsize=10, fontweight="bold", va="top")
        offset = (width - len(cards) * (CARD_WIDTH + CARD_GAP) + CARD_GAP) / 2
        for index, card in enumerate(cards):
            x, y = offset + index * (CARD_WIDTH + CARD_GAP), top - row_height + .10
            patch = FancyBboxPatch((x, y), CARD_WIDTH, card["height"],
                                  boxstyle="round,pad=0.02", facecolor=card["color"],
                                  edgecolor=card.get("edge", "none"),
                                  linewidth=card.get("linewidth", 2))
            axis.add_patch(patch)
            cursor = y + card["height"] - .16
            for text, size, weight, text_height in card["sections"]:
                axis.text(x + CARD_WIDTH / 2, cursor, text, ha="center", va="top",
                          fontsize=size, fontweight=weight, linespacing=1.3)
                cursor -= text_height + .07
            positions[card["key"]] = (x, y, card["height"])
        top -= row_height
    # Route lineage through the inter-row gaps and outside the cards. The
    # footer retains source identity even when the source is on another page.
    for _, cards, _ in page:
        for card in cards:
            if card.get("source") not in positions:
                continue
            sx, sy, _ = positions[card["source"]]
            tx, ty, th = positions[card["key"]]
            lane = width + .14
            vertices = [(sx + CARD_WIDTH / 2, sy), (sx + CARD_WIDTH / 2, sy - .06),
                        (lane, sy - .06), (lane, ty + th + .06),
                        (tx + CARD_WIDTH / 2, ty + th + .06), (tx + CARD_WIDTH / 2, ty + th)]
            axis.add_patch(FancyArrowPatch(path=Path(vertices), arrowstyle="-|>",
                                          color="#1d4ed8", linewidth=1.3,
                                          linestyle="--", mutation_scale=9))
    arrow_x = width + .40
    axis.annotate("", xy=(arrow_x, .1), xytext=(arrow_x, height - .1),
                  arrowprops={"arrowstyle": "->", "color": "#6c757d", "lw": 1.2})


def write_dashboard(output_dir, output_stem, title, panels, stages, footnote=None):
    """Write readable PNG/SVG pages and a complete PDF, never omit content.

    A panel callback receives a figure and a two-row SubplotSpec. Workflow
    cards have title, geometry, state, metrics, footer, color and identity.
    """
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    columns = min(MAX_COLUMNS, max(1, max((len(cards) for _, cards in stages), default=1)))
    width = max(10.0, columns * (CARD_WIDTH + CARD_GAP) + .8,
                min(3, len(panels)) * 4.4 + .6)
    workflow_pages = _workflow_pages(stages, columns)
    panel_pages = [panels[index:index + 3] for index in range(0, len(panels), 3)]
    note_lines = _wrap(footnote, width - .9).splitlines() if footnote else []
    note_pages = [note_lines[index:index + 8] for index in range(0, len(note_lines), 8)]
    pages = list(zip_longest(panel_pages, workflow_pages, note_pages, fillvalue=[])) or [([], [], [])]
    files = []
    with PdfPages(output_dir / f"{output_stem}.pdf") as pdf:
        for index, (page_panels, page_workflow, page_notes) in enumerate(pages, 1):
            heading = title
            if len(pages) > 1:
                heading += f"\nPage {index} of {len(pages)} · complete report: {output_stem}.pdf"
            heading = _wrap(heading, width - .8, 16, "bold")
            heights = ([6.4] if page_panels else [])
            if page_workflow:
                heights.append(sum(row[2] for row in page_workflow) + .45)
            if page_notes:
                heights.append(.48 + len(page_notes) * .18)
            if not heights:
                heights = [1]
            figure = plt.figure(figsize=(width, sum(heights) + 1.0 + .25 * len(heading.splitlines())),
                                constrained_layout=True)
            try:
                figure.suptitle(heading, fontsize=16, fontweight="bold")
                figure.get_layout_engine().set(w_pad=.12, h_pad=.12, hspace=0, wspace=0)
                grid = figure.add_gridspec(len(heights), 1, height_ratios=heights)
                section = 0
                if page_panels:
                    panel_grid = grid[section].subgridspec(1, len(page_panels), wspace=0)
                    for column, draw in enumerate(page_panels):
                        draw(figure, panel_grid[column].subgridspec(2, 1, hspace=0))
                    panel_width = (width - .8) / len(page_panels) - .6
                    for axis in figure.axes:
                        axis.set_title(_wrap(axis.get_title(), panel_width, axis.title.get_fontsize()))
                        legend = axis.get_legend()
                        if legend:
                            for text in legend.get_texts():
                                text.set_text(_wrap(text.get_text(), panel_width, text.get_fontsize()))
                    section += 1
                if page_workflow:
                    _draw_workflow(figure.add_subplot(grid[section]), page_workflow, columns)
                    section += 1
                if page_notes:
                    axis = figure.add_subplot(grid[section])
                    axis.axis("off")
                    axis.set_title("Prediction quality (guidance only)", loc="left", fontsize=11,
                                   fontweight="bold", color="#1f2937", pad=8)
                    axis.text(0, 1, "\n".join(page_notes), transform=axis.transAxes,
                              va="top", fontsize=9, linespacing=1.3, color="#4b5563")
                stem = output_stem if index == 1 else f"{output_stem}_page_{index}"
                figure.savefig(output_dir / f"{stem}.png", dpi=180)
                figure.savefig(output_dir / f"{stem}.svg")
                pdf.savefig(figure)
                files.append({"png": f"{stem}.png", "svg": f"{stem}.svg"})
            finally:
                plt.close(figure)
    (output_dir / f"{output_stem}_pages.json").write_text(
        json.dumps({"pages": files, "pdf": f"{output_stem}.pdf"}, indent=2) + "\n", encoding="utf8")
