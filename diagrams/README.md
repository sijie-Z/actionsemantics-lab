# Architecture Diagrams

`mermaid/` contains editable Mermaid sources. `svg/` contains rendered SVG and PNG previews.

> **Source-of-truth status (2026-12-03 freeze):** Mermaid is normative for architecture intent. The checked-in SVG/PNG previews were rendered with Graphviz 2.42.4 from the `graphviz/*.dot` files and are **illustrative**, not byte-identical to the Mermaid sources. `id_correlation.svg` and `roadmap.svg` have no checked-in DOT source. Do not treat a preview as a specification. A full re-render/parity pass is a Gate 5 docs task.

| Diagram | Mermaid source | SVG preview | PNG preview |
|---|---|---|---|
| System architecture | `mermaid/system_architecture.mmd` | `svg/system_architecture.svg` | `svg/system_architecture.png` |
| Late commit sequence | `mermaid/late_commit_sequence.mmd` | `svg/late_commit_timeline.svg` | `svg/late_commit_timeline.png` |
| ID correlation | `mermaid/id_correlation.mmd` | `svg/id_correlation.svg` | `svg/id_correlation.png` |
| Three-lane timeline | `mermaid/three_lane_timeline.mmd` | `svg/three_lane_timeline.svg` | `svg/three_lane_timeline.png` |
| Development roadmap | `mermaid/dev_roadmap.mmd` | `svg/roadmap.svg` | `svg/roadmap.png` |
| Core data model | `mermaid/data_model.mmd` | `svg/data_model.svg` | `svg/data_model.png` |

The late-commit diagram shows the **eventual `get_refund_summary` projection** and two delayed commits at T+4s and T+7s. `get_refund_status` (the authoritative durable-job API) is described in the text/spec, not drawn in the sequence diagram; do not infer that the diagram omits the authoritative API by mistake.

## Render sources

`graphviz/` contains DOT render sources for four preview diagrams (architecture, late-commit sequence, three-lane timeline, data model). Render with `dot -Tsvg diagrams/graphviz/<name>.dot -o diagrams/svg/<preview>.svg`; convert to PNG with CairoSVG or an equivalent pinned renderer. Keep Mermaid and DOT semantically aligned when updating. Known gaps: `id_correlation` and `roadmap` previews lack checked-in DOT sources; fix them during the Gate 5 docs task.
