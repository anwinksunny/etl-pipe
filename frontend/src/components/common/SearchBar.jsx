export default function SearchBar({ value, onChange, onSubmit, placeholder = "Search…" }) {
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit?.();
      }}
    >
      <input
        className="input"
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
      <button type="submit" className="btn-outline whitespace-nowrap">
        Search
      </button>
    </form>
  );
}
