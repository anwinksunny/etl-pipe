export function Section({ step, title, description, children, first = false, className = "" }) {
  return (
    <section className={className || (first ? "" : "border-t-2 border-neutral-900 pt-6 dark:border-neutral-100")}>
      <div className="mb-5 flex items-start gap-3">
        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center border border-neutral-900 bg-neutral-900 font-mono text-sm font-bold text-white shadow-[3px_3px_0_0_#a3a3a3] dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900 dark:shadow-[3px_3px_0_0_#404040]">
          {step}
        </span>
        <div>
          <h2 className="text-xl font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
            {title}
          </h2>
          {description && (
            <p className="mt-1 max-w-3xl text-sm text-neutral-600 dark:text-neutral-300">
              {description}
            </p>
          )}
        </div>
      </div>
      {children}
    </section>
  );
}

export function PanelTitle({ children, hint }) {
  return (
    <div className="mb-4">
      <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
        {children}
      </h3>
      {hint && <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-300">{hint}</p>}
    </div>
  );
}

export default Section;
