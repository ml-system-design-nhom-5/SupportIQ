/**
 * The figures of a report (console UI design, reports.png): one panel per section, flowing down
 * three columns at the console width (visual refresh design), each figure with its value and its
 * target (UI-44).
 */
import { FigureTable, Grid } from "@/design-system";
import type { ReportSection } from "@/features/console/model/report-section";

/** Props of {@link ReportGrid}. */
type ReportGridProps = {
  readonly sections: readonly ReportSection[];
};

/**
 * Render the sections of a report.
 *
 * @param props - The sections, in the order of the page.
 * @returns The grid of panels.
 */
export function ReportGrid({ sections }: ReportGridProps) {
  return (
    <Grid align="flow">
      {sections.map((section) => (
        <FigureTable
          key={section.id}
          title={section.title}
          rows={section.figures}
          emptyText={section.emptyText}
        />
      ))}
    </Grid>
  );
}
