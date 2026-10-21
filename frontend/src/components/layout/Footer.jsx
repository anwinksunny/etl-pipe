export default function Footer() {
  return (
    <footer className="border-t border-neutral-200 bg-white px-4 py-3 text-xs text-neutral-500 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-400 lg:px-6">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
        <span>
          End-to-End ETL Data Engineering Pipeline · PySpark · AI ETL Advisor · FastAPI + React
        </span>
        <span className="uppercase tracking-wide">
          Team 8 · Dept. of CSE · Jyothi Engineering College
        </span>
      </div>
    </footer>
  );
}
