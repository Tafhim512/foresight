"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, BusinessSummary } from "@/lib/api";

interface AppState {
  businesses: BusinessSummary[];
  currentBusinessId: string | null;
  selectedRunId: string | null;
  selectedScenarioId: string | null;
  loading: boolean;
  refresh: () => Promise<void>;
  setCurrentBusiness: (id: string | null) => void;
  setRun: (runId: string | null, scenarioId?: string | null) => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [businesses, setBusinesses] = useState<BusinessSummary[]>([]);
  const [currentBusinessId, setCurrentBusinessId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedScenarioId, setSelectedScenarioId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.listBusinesses();
      setBusinesses(list);
      if (!currentBusinessId && list.length) {
        const demo = list.find((b) => b.is_demo) || list[0];
        setCurrentBusinessId(demo.id);
      }
    } catch {
      /* backend not reachable */
    } finally {
      setLoading(false);
    }
  }, [currentBusinessId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const setCurrentBusiness = useCallback((id: string | null) => {
    setCurrentBusinessId(id);
    setSelectedRunId(null);
    setSelectedScenarioId(null);
  }, []);

  const setRun = useCallback((runId: string | null, scenarioId?: string | null) => {
    setSelectedRunId(runId);
    if (scenarioId) setSelectedScenarioId(scenarioId);
  }, []);

  return (
    <Ctx.Provider
      value={{
        businesses,
        currentBusinessId,
        selectedRunId,
        selectedScenarioId,
        loading,
        refresh,
        setCurrentBusiness,
        setRun,
      }}
    >
      {children}
    </Ctx.Provider>
  );
}

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp must be used inside AppProvider");
  return ctx;
}
