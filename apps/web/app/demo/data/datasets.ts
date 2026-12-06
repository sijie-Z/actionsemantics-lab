import failEvents from "./events.json";
import failReport from "./report.json";
import passEvents from "./pass-events.json";
import passReport from "./pass-report.json";
import unknownEvents from "./unknown-events.json";
import unknownReport from "./unknown-report.json";

export type DemoReport = typeof failReport;
export type DemoEvent = (typeof failEvents)[number];

export type DemoDataset = {
  id: string;
  title: string;
  description: string;
  report: DemoReport;
  events: DemoEvent[];
};

export const DEMO_DATASETS: DemoDataset[] = [
  {
    id: "refund-fail-duplicate",
    title: "Duplicate effect / FAIL",
    description:
      "Same logical action produced two committed effects; the contract reports MAX_EFFECT_COUNT_EXCEEDED and TOTAL_AMOUNT_MISMATCH.",
    report: failReport,
    events: failEvents,
  },
  {
    id: "refund-pass-single",
    title: "Single effect / PASS",
    description:
      "One committed effect with a single attempt; the contract invariants are satisfied.",
    report: passReport as DemoReport,
    events: passEvents as DemoEvent[],
  },
  {
    id: "refund-unknown-in-flight",
    title: "In-flight / UNKNOWN",
    description:
      "Oracle evidence is nonterminal; the demo keeps UNKNOWN and never promotes it to PASS or FAIL.",
    report: unknownReport as unknown as DemoReport,
    events: unknownEvents as unknown as DemoEvent[],
  },
];

export function getDemoDataset(id: string): DemoDataset | undefined {
  return DEMO_DATASETS.find((dataset) => dataset.id === id);
}
