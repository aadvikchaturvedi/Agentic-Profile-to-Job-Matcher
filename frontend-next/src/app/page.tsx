"use client";

import { useState, useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Play,
  Pause,
  Square,
  Download,
  Clock,
  Globe,
  FileSearch,
  Wifi,
  WifiOff,
} from "lucide-react";
import {
  fetchRunDetail,
  fetchActiveResume,
  pauseRun,
  resumeRun,
  stopRun,
  downloadExport,
} from "@/lib/api";
import { useRunSocket } from "@/hooks/useRunSocket";
import AgentLiveStream from "@/components/AgentLiveStream";
import ResultsGrid from "@/components/ResultsGrid";

function formatDuration(ms: number | null): string {
  if (!ms) return "—";
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  const sec = s % 60;
  return m > 0 ? `${m}m ${sec}s` : `${sec}s`;
}

export default function Home() {
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [timer, setTimer] = useState(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const { events, connected, reconnecting } = useRunSocket(activeRunId);

  const { data: resume } = useQuery({
    queryKey: ["activeResume"],
    queryFn: fetchActiveResume,
    refetchInterval: 10000,
  });

  const { data: runDetail, refetch: refetchRun } = useQuery({
    queryKey: ["run", activeRunId],
    queryFn: () => fetchRunDetail(activeRunId!, !!resume),
    enabled: !!activeRunId,
    refetchInterval: (query) =>
      query.state.data?.status === "running" || query.state.data?.status === "pending" ||
      query.state.data?.status === "paused"
        ? 2000
        : false,
  });

  // Listen for run selection from Sidebar
  useEffect(() => {
    const handler = (e: Event) => {
      const id = (e as CustomEvent).detail;
      setActiveRunId(id);
      setError("");
    };
    window.addEventListener("select-run", handler);
    return () => window.removeEventListener("select-run", handler);
  }, []);

  // Timer for running extractions
  useEffect(() => {
    if (runDetail?.status === "running" || runDetail?.status === "pending") {
      setTimer(0);
      timerRef.current = setInterval(() => {
        setTimer((t) => t + 1);
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [runDetail?.status]);

  const act = async (action: () => Promise<void>) => {
    setError("");
    try {
      await action();
      refetchRun();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  };

  const isRunning = runDetail?.status === "running" || runDetail?.status === "pending";
  const isPaused = runDetail?.status === "paused";

  if (!activeRunId) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="text-center">
          <FileSearch size={48} className="mx-auto text-[#d4d4d4] mb-4" />
          <h1 id="content" tabIndex={-1} className="text-lg font-semibold text-[#6b6b6b]">
            Multi-Agent Job Extractor
          </h1>
          <p className="text-sm text-[#6b6b6b] mt-1">
            Select a run from the sidebar or start a new extraction.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col md:overflow-hidden">
      {/* Header */}
      <header className="border-b border-[#e5e5e5] bg-white px-4 md:px-6 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0 max-w-full">
            <h1 id="content" tabIndex={-1} className="text-sm font-semibold text-[#1c1c1e]">
              {runDetail?.domain || "Extraction"}
            </h1>
            <div className="flex flex-wrap items-center gap-3 mt-1">
              <span className="flex items-center gap-1 min-w-0 text-[11px] text-[#6b6b6b]">
                <Globe size={11} className="shrink-0" />
                <span className="break-all">{runDetail?.url || "—"}</span>
              </span>
              <span className="flex items-center gap-1 text-[11px] text-[#6b6b6b]">
                <Clock size={11} />
                {isRunning
                  ? `${Math.floor(timer / 60)}m ${timer % 60}s`
                  : formatDuration(runDetail?.duration_ms ?? null)}
              </span>
              {reconnecting && (
                <span className="flex items-center gap-1 text-[11px] text-amber-700">
                  <WifiOff size={11} />
                  reconnecting...
                </span>
              )}
              {connected && !reconnecting && (
                <span className="flex items-center gap-1 text-[11px] text-green-700">
                  <Wifi size={11} />
                  live
                </span>
              )}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {isRunning && !isPaused && (
              <button
                type="button"
                onClick={() => act(() => pauseRun(activeRunId))}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e5e5e5] text-[12px] font-medium text-[#6b6b6b] hover:bg-[#f5f5f5] transition-colors"
              >
                <Pause size={13} />
                Pause
              </button>
            )}
            {isPaused && (
              <button
                type="button"
                onClick={() => act(() => resumeRun(activeRunId))}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e5e5e5] text-[12px] font-medium text-[#6b6b6b] hover:bg-[#f5f5f5] transition-colors"
              >
                <Play size={13} />
                Resume
              </button>
            )}
            {(isRunning || isPaused) && (
              <button
                type="button"
                onClick={() => act(() => stopRun(activeRunId))}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-red-200 text-[12px] font-medium text-red-600 hover:bg-red-50 transition-colors"
              >
                <Square size={13} />
                Stop
              </button>
            )}
            {(["json", "csv"] as const).map((format) => (
              <button
                key={format}
                type="button"
                onClick={() => act(() => downloadExport(activeRunId, format))}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#e5e5e5] text-[12px] font-medium text-[#6b6b6b] hover:bg-[#f5f5f5] transition-colors"
              >
                <Download size={13} />
                <span className="visually-hidden">Download </span>
                {format.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
        {error && <p role="alert" className="mt-2 text-[12px] text-red-700">{error}</p>}
        <p role="status" className="visually-hidden">
          {runDetail ? `Run ${runDetail.status}` : ""}
        </p>
      </header>

      {/* Content */}
      <div className="flex-1 overflow-y-auto px-4 md:px-6 py-4 space-y-6">
        {/* Live stream */}
        <div>
          <h2 className="text-[11px] font-semibold text-[#6b6b6b] uppercase tracking-wider mb-3">
            Agent Pipeline
          </h2>
          <AgentLiveStream events={events} runStatus={runDetail?.status} />
        </div>

        {/* Results */}
        <div>
          <h2 className="text-[11px] font-semibold text-[#6b6b6b] uppercase tracking-wider mb-3">
            Results ({runDetail?.job_count || 0} jobs)
          </h2>
          <ResultsGrid jobs={runDetail?.jobs || []} resume={resume} />
        </div>
      </div>
    </div>
  );
}
