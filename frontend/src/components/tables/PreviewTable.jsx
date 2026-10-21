import { formatNumber } from "../../utils/helpers";

/**
 * Renders arbitrary rows (raw CSV head rows) with a column list discovered from
 * the data. Used by the Datasets page, where the shape is not known ahead of
 * time, so it deliberately takes `columns` + `rows` as plain data.
 */
export default function PreviewTable({ columns = [], rows = [], total = null, offset = 0, caption }) {
  if (!rows.length) {
    return (
      <p className="px-4 py-6 text-sm text-neutral-500 dark:text-neutral-400">
        No rows to preview.
      </p>
    );
  }

  const headers = columns.length ? columns : Object.keys(rows[0]);

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head w-12 text-right">#</th>
            {headers.map((column) => (
              <th key={column} className="table-head whitespace-nowrap font-mono">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={index}
              className="border-b border-neutral-100 last:border-0 hover:bg-neutral-50 dark:border-neutral-800/60 dark:hover:bg-neutral-800/40"
            >
              <td className="table-cell text-right font-mono text-xs text-neutral-400 dark:text-neutral-500">
                {offset + index + 1}
              </td>
              {headers.map((column) => {
                const value = row[column];
                const empty = value === null || value === undefined || value === "";
                return (
                  <td
                    key={column}
                    className={
                      empty
                        ? "table-cell whitespace-nowrap font-mono text-xs italic text-amber-600 dark:text-amber-400"
                        : "table-cell whitespace-nowrap font-mono text-xs"
                    }
                  >
                    {empty ? "null" : String(value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="border-t border-neutral-200 px-4 py-2 text-xs text-neutral-500 dark:border-neutral-800 dark:text-neutral-400">
        {caption ||
          `Showing rows ${formatNumber(offset + 1)}–${formatNumber(offset + rows.length)}${
            total ? ` of ${formatNumber(total)}` : ""
          } · empty fields are shown as null`}
      </p>
    </div>
  );
}
