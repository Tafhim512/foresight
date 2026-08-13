"use client";

import { useEffect, useRef, useState } from "react";
import { api, RunStatus } from "@/lib/api";

/** Poll a run until it reaches a terminal state. */
export function useRunStatus(
  runId: string | null,
  onComplete?: (status: RunStatus) => void
) {
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const done = useRef(false);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    if (!runId) {
      setStatus(null);
      return;
    }
    done.current = false;
    setStatus(null);
    setError(null);

    const tick = async () => {
      try {
        const s = await api.runStatus(runId);
        setStatus(s);
        if (s.status === "completed" || s.status === "failed" || s.status === "cancelled") {
          if (timer.current) clearInterval(timer.current);
          if (!done.current) {
            done.current = true;
            onCompleteRef.current?.(s);
          }
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "polling error");
        if (timer.current) clearInterval(timer.current);
      }
    };

    tick();
    timer.current = setInterval(tick, 700);
    return () => {
      if (timer.current) clearInterval(timer.current);
    };
  }, [runId]);

  return { status, error };
}
