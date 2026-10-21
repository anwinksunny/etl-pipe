import { useCallback, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import SearchBar from "../components/common/SearchBar";
import TransactionTable from "../components/tables/TransactionTable";
import usePolling from "../hooks/usePolling";
import { transactionApi } from "../services/api";
import { formatNumber } from "../utils/helpers";

export default function Transactions() {
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [fraudOnly, setFraudOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [exportError, setExportError] = useState(null);
  const limit = 50;

  const { data, loading, refreshing, refetch } = usePolling(
    useCallback(
      () =>
        transactionApi.list({
          limit,
          offset,
          search: appliedSearch || undefined,
          transaction_type: type || undefined,
          status: status || undefined,
          fraud_only: fraudOnly || undefined,
        }),
      [offset, appliedSearch, type, status, fraudOnly]
    ),
    { interval: 30000, fallback: { items: [], total: 0 }, deps: [offset, appliedSearch, type, status, fraudOnly] }
  );

  const rows = data?.items || [];
  const total = data?.total || 0;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(Math.ceil(total / limit), 1);

  const exportCsv = () => {
    setExportError(null);
    try {
      const link = document.createElement("a");
      link.href = transactionApi.exportCsvUrl({
        search: appliedSearch || undefined,
        transaction_type: type || undefined,
        status: status || undefined,
        fraud_only: fraudOnly || undefined,
      });
      link.rel = "noopener";
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (err) {
      setExportError(err.message);
    }
  };

  return (
    <div className="space-y-6">
      <Header
        title="Transactions"
        description="Clean, rule-compliant rows mirrored into the relational store, with their fraud scores."
        actions={
          <div className="flex flex-wrap items-center gap-3">
            {refreshing && <RefreshIndicator label="Updating rows" />}
            <span className="text-xs text-neutral-500 dark:text-neutral-400">
              {formatNumber(total)} rows stored
            </span>
          </div>
        }
      />

      <div className="card p-5">
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-4">
          <div className="lg:col-span-2">
            <label className="label">Search</label>
            <SearchBar
              value={search}
              onChange={setSearch}
              onSubmit={() => {
                setOffset(0);
                setAppliedSearch(search);
              }}
              placeholder="Transaction ID, account or customer name"
            />
          </div>
          <div>
            <label className="label">Type</label>
            <select
              className="input"
              value={type}
              onChange={(event) => {
                setOffset(0);
                setType(event.target.value);
              }}
            >
              <option value="">all</option>
              <option value="Deposit">Deposit</option>
              <option value="Withdrawal">Withdrawal</option>
              <option value="Payment">Payment</option>
              <option value="Transfer">Transfer</option>
            </select>
          </div>
          <div>
            <label className="label">Status</label>
            <select
              className="input"
              value={status}
              onChange={(event) => {
                setOffset(0);
                setStatus(event.target.value);
              }}
            >
              <option value="">all</option>
              <option value="Success">Success</option>
              <option value="Failed">Failed</option>
              <option value="Pending">Pending</option>
              <option value="Reversed">Reversed</option>
              <option value="Blocked">Blocked</option>
            </select>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-sm text-neutral-700 dark:text-neutral-300">
            <input
              type="checkbox"
              checked={fraudOnly}
              onChange={(event) => {
                setOffset(0);
                setFraudOnly(event.target.checked);
              }}
            />
            flagged as fraud only
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn-outline" onClick={exportCsv}>
              Export to CSV
            </button>
            <button className="btn-outline" onClick={() => refetch()}>
              Refresh
            </button>
          </div>
        </div>
        <p className="mt-2 text-xs text-neutral-500 dark:text-neutral-400">
          Export includes every row matching the current filters, not just this page.
        </p>
        {exportError && (
          <p className="mt-2 border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
            {exportError}
          </p>
        )}
      </div>

      <div className="card">
        {loading ? <Loader label="Loading transactions" /> : <TransactionTable rows={rows} />}
        {rows.length > 0 && (
          <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-xs text-neutral-500 dark:border-neutral-800 dark:text-neutral-400">
            <span>
              Page {page} of {pages}
            </span>
            <div className="flex gap-2">
              <button
                className="btn-outline px-2 py-1 text-xs"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(offset - limit, 0))}
              >
                Previous
              </button>
              <button
                className="btn-outline px-2 py-1 text-xs"
                disabled={offset + limit >= total}
                onClick={() => setOffset(offset + limit)}
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
