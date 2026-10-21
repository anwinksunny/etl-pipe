import { useTheme } from "../../context/ThemeContext";

export default function Navbar({ wsStatus, storage }) {
  const { theme, toggleTheme } = useTheme();
  const connected = wsStatus === "connected";

  return (
    <header className="sticky top-0 z-30 border-b border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-950">
      <div className="flex h-14 items-center justify-between px-4 lg:px-6">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center border border-neutral-900 bg-neutral-900 text-xs font-bold text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900">
            E
          </span>
          <span className="text-sm font-semibold tracking-wide text-neutral-900 dark:text-neutral-100">
            ETL CONTROL ROOM
          </span>
          <span className="hidden text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400 sm:inline">
            banking pipeline
          </span>
        </div>

        <div className="flex items-center gap-4">
          <span className="hidden items-center gap-2 text-xs text-neutral-500 dark:text-neutral-400 sm:flex">
            <span
              className={`h-2 w-2 rounded-full ${
                connected ? "bg-emerald-500" : "bg-neutral-300 dark:bg-neutral-700"
              }`}
            />
            {connected ? "live" : "offline"}
          </span>

          {storage && (
            <span className="hidden text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400 lg:inline">
              sql {storage.sql_backend} · docs {storage.doc_backend}
            </span>
          )}

          <button
            onClick={toggleTheme}
            className="flex h-8 w-8 items-center justify-center border border-neutral-300 text-neutral-700 transition-colors hover:border-neutral-900 hover:text-neutral-900 dark:border-neutral-700 dark:text-neutral-300 dark:hover:border-neutral-100 dark:hover:text-neutral-100"
            title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          >
            {theme === "dark" ? (
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
              </svg>
            ) : (
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
              </svg>
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
