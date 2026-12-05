import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api";

type State<T> = { data: T | null; error: string | null; loading: boolean };

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true });
  const counter = useRef(0);

  const run = useCallback(async () => {
    const id = ++counter.current;
    setState((prev) => ({ ...prev, loading: true, error: null }));
    try {
      const data = await fn();
      if (id === counter.current) setState({ data, error: null, loading: false });
    } catch (err) {
      if (id === counter.current) {
        setState({
          data: null,
          error: err instanceof ApiError ? err.message : "Could not load this view.",
          loading: false,
        });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    void run();
  }, [run]);

  return { ...state, reload: run };
}

export function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(t);
  }, [value, delay]);
  return debounced;
}
