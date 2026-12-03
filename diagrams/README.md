# Architecture Diagrams

`mermaid/` contains editable Mermaid sources. `svg/` contains rendered SVG and PNG previews.

| Diagram | Mermaid source | SVG preview | PNG preview |
|---|---|---|---|
| System architecture | `mermaid/system_architecture.mmd` | `svg/system_architecture.svg` | `svg/system_architecture.png` |
| Late commit sequence | `mermaid/late_commit_sequence.mmd` | `svg/late_commit_timeline.svg` | `svg/late_commit_timeline.png` |
| ID correlation | `mermaid/id_correlation.mmd` | `svg/id_correlation.svg` | `svg/id_correlation.png` |
| Three-lane timeline | `mermaid/three_lane_timeline.mmd` | `svg/three_lane_timeline.svg` | `svg/three_lane_timeline.png` |
| Development roadmap | `mermaid/dev_roadmap.mmd` | `svg/roadmap.svg` | `svg/roadmap.png` |
| Core data model | `mermaid/data_model.mmd` | `svg/data_model.svg` | `svg/data_model.png` |

The SVG/PNG files are rendered snapshots. The Mermaid files are the editable source of truth. After editing a Mermaid file, regenerate its preview before release; do not ship a source/preview mismatch. The late-commit diagrams specifically distinguish the `get_refund_summary` eventual projection from the authoritative `get_refund_status` durable-job API, and model two delayed commits at T+4s and T+7s. Use Mermaid CLI (`mmdc`) in the implementation repository or an equivalent pinned renderer.


## Render sources

`graphviz/` contains DOT render sources for the four key preview diagrams (architecture, late-commit sequence, three-lane timeline, and data model). They are used to generate the checked-in SVG/PNG previews in this handoff package. Render with `dot -Tsvg diagrams/graphviz/<name>.dot -o diagrams/svg/<preview>.svg`; convert the SVG to PNG with CairoSVG or an equivalent pinned renderer. Keep the Mermaid source and DOT preview semantically aligned when updating these diagrams.
