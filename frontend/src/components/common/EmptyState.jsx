export default function EmptyState({ title, description, action }) {
  return (
    <div className="flex flex-col items-center gap-2 border border-dashed border-neutral-300 px-6 py-10 text-center dark:border-neutral-700">
      <p className="text-sm font-medium text-neutral-700 dark:text-neutral-200">{title}</p>
      {description && (
        <p className="max-w-md text-xs text-neutral-500 dark:text-neutral-400">{description}</p>
      )}
      {action}
    </div>
  );
}
