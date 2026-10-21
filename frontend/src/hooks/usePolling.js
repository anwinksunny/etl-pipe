import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Fetch data from an async function on an interval.
 *
 * Returns a `refetch` that callers can trigger after a mutation (e.g. after
 * Auto-Heal), plus `isDemo` when the backend could not be reached so the UI can
 * say so instead of rendering an empty page.
 */
export default function usePolling(fetcher, { interval = 15000, fallback = null, deps = [] } = {}) {
  const [data, setData] = useState(fallback);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [isDemo, setIsDemo] = useState(false);
  const mounted = useRef(true);
  const haveData = useRef(false);
  const requestId = useRef(0);
  const fetcherRef = useRef(fetcher);
  const fallbackRef = useRef(fallback);
  fetcherRef.current = fetcher;
  fallbackRef.current = fallback;

  const refetch = useCallback(
    async (options = {}) => {
      // The interval uses a quiet background refresh; a manual refetch or a
      // dependency change shows the full loader.
      const background = options && options.background === true;
      const id = ++requestId.current;
      if (background) setRefreshing(true);
      else setLoading(true);

      try {
        const result = await fetcherRef.current();
        if (!mounted.current || id !== requestId.current) return;
        setData(result);
        setIsDemo(false);
        setError(null);
        haveData.current = true;
      } catch (err) {
        if (!mounted.current || id !== requestId.current) return;
        setError(err.message);
        // Keep showing the last successful payload instead of blanking the page on a
        // transient error (e.g. a restart briefly resetting store tables mid-read).
        if (!haveData.current && fallbackRef.current !== null) {
          setData(fallbackRef.current);
          setIsDemo(true);
        }
      } finally {
        if (mounted.current && id === requestId.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
      // eslint-disable-next-line react-hooks/exhaustive-deps
    },
    []
  );

  useEffect(() => {
    mounted.current = true;
    refetch();
    if (!interval) {
      return () => {
        mounted.current = false;
      };
    }
    const timer = setInterval(() => refetch({ background: true }), interval);
    return () => {
      mounted.current = false;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [interval, refetch, ...deps]);

  return { data, loading, refreshing, error, isDemo, refetch };
}
