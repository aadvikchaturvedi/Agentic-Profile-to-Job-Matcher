"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import {
  FileSearch,
  Plus,
  Clock,
  Cpu,
  HardDrive,
  Upload,
  FileText,
  Trash2,
  User,
} from "lucide-react";
import {
  fetchHealth,
  fetchRuns,
  fetchActiveResume,
  uploadResume,
  deleteResume,
  RunSummary,
  createRun,
  parseUtc,
} from "@/lib/api";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong";
}

function StatusDot({ status }: { status: string }) {
  const color =
    status === "completed"
      ? "#22c55e"
      : status === "running" || status === "pending"
        ? "#f59e0b"
        : status === "failed"
          ? "#ef4444"
          : "#9e9e9e";
  return (
    <>
      <span className="inline-block w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
      <span className="visually-hidden">{status}</span>
    </>
  );
}

function RelativeTime({ dateStr }: { dateStr: string }) {
  const [label, setLabel] = useState("");
  useEffect(() => {
    const update = () => {
      const diff = Date.now() - parseUtc(dateStr).getTime();
      const mins = Math.floor(diff / 60000);
      if (mins < 1) setLabel("just now");
      else if (mins < 60) setLabel(`${mins}m ago`);
      else if (mins < 1440) setLabel(`${Math.floor(mins / 60)}h ago`);
      else setLabel(`${Math.floor(mins / 1440)}d ago`);
    };
    update();
    const id = setInterval(update, 30000);
    return () => clearInterval(id);
  }, [dateStr]);
  return <>{label}</>;
}

function GroupedRuns({ runs, onSelect, activeId }: {
  runs: RunSummary[];
  onSelect: (id: string) => void;
  activeId: string | null;
}) {
  const groups: Record<string, RunSummary[]> = {};
  for (const r of runs) {
    const date = parseUtc(r.created_at).toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
    });
    if (!groups[date]) groups[date] = [];
    groups[date].push(r);
  }

  return (
    <nav aria-label="Run history" className="flex-1 max-h-64 md:max-h-none overflow-y-auto space-y-3 px-2">
      {Object.entries(groups).map(([date, items]) => (
        <div key={date}>
          <p className="text-[11px] font-medium text-[#a1a1a6] uppercase tracking-wider mb-1 px-2">
            {date}
          </p>
          {items.map((r) => (
            <button
              key={r.id}
              type="button"
              aria-current={activeId === r.id ? "true" : undefined}
              onClick={() => onSelect(r.id)}
              className={`w-full text-left px-3 py-2 rounded-md text-sm transition-colors ${
                activeId === r.id
                  ? "bg-[#2c2c2e] text-white"
                  : "text-[#9e9e9e] hover:bg-[#2c2c2e] hover:text-white"
              }`}
            >
              <div className="flex items-center gap-2">
                <StatusDot status={r.status} />
                <span className="truncate flex-1 text-[13px]">{r.domain}</span>
              </div>
              <div className="flex items-center gap-2 mt-1 text-[11px] text-[#a1a1a6]">
                <span className="flex items-center gap-1">
                  <FileSearch size={10} />
                  {r.job_count} jobs
                </span>
                <span>·</span>
                <span className="flex items-center gap-1">
                  <Clock size={10} />
                  {r.duration_ms ? `${(r.duration_ms / 1000).toFixed(1)}s` : "—"}
                </span>
                <span>·</span>
                <RelativeTime dateStr={r.created_at} />
              </div>
              {r.latest_event && (
                <p className="text-[11px] text-[#a1a1a6] mt-1 truncate">
                  {r.latest_event}
                </p>
              )}
            </button>
          ))}
        </div>
      ))}
      {runs.length === 0 && (
        <p className="text-[12px] text-[#a1a1a6] px-2">No runs yet</p>
      )}
    </nav>
  );
}

export default function Sidebar() {
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [url, setUrl] = useState("");
  const [maxPages, setMaxPages] = useState(3);
  const [runError, setRunError] = useState("");
  const [resumeError, setResumeError] = useState("");
  const [creating, setCreating] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: fetchHealth,
    refetchInterval: 10000,
  });
  const { data: runs, refetch: refetchRuns } = useQuery({
    queryKey: ["runs"],
    queryFn: fetchRuns,
    refetchInterval: 5000,
  });
  const { data: resume, refetch: refetchResume } = useQuery({
    queryKey: ["activeResume"],
    queryFn: fetchActiveResume,
    refetchInterval: 10000,
  });

  const uploadMutation = useMutation({
    mutationFn: uploadResume,
    onSuccess: () => {
      refetchResume();
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteResume,
    onMutate: () => setResumeError(""),
    onError: (err) => setResumeError(errorText(err)),
    onSuccess: () => {
      refetchResume();
    },
  });

  const handleSelectRun = useCallback((id: string) => {
    setActiveRunId(id);
    window.dispatchEvent(new CustomEvent("select-run", { detail: id }));
  }, []);

  const handleCreateRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunError("");
    setCreating(true);
    try {
      const result = await createRun(url, maxPages);
      setUrl("");
      setShowForm(false);
      await refetchRuns();
      handleSelectRun(result.run_id);
    } catch (err) {
      setRunError(errorText(err));
    } finally {
      setCreating(false);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // so choosing the same file again still fires
    if (!file) return;
    setResumeError("");
    if (file.size > 10 * 1024 * 1024) {
      setResumeError("File is too large (10 MB maximum).");
      return;
    }
    try {
      await uploadMutation.mutateAsync(file);
    } catch (err) {
      setResumeError(errorText(err));
    }
  };

  return (
    <aside aria-label="Resume and runs" className="w-full md:w-72 bg-[#1c1c1e] text-white flex flex-col shrink-0 border-r border-[#2c2c2e]">
      {/* Brand */}
      <div className="px-4 py-4 border-b border-[#2c2c2e]">
        <div className="flex items-center gap-2">
          <FileSearch size={18} className="text-[#a5b4fc]" />
          <span className="font-semibold text-sm">Job Extract</span>
        </div>
        <div className="flex items-center gap-2 mt-2">
          <span
            className={`inline-block w-2 h-2 rounded-full ${
              health?.status === "ok"
                ? "bg-green-500"
                : "bg-red-500 animate-pulse-dot"
            }`}
          />
          <span className="text-[11px] text-[#a1a1a6]">
            {health?.status === "ok"
              ? "Backend: Connected"
              : "Backend: Disconnected"}
          </span>
        </div>
      </div>

      {/* Resume */}
      <div className="px-3 py-3 border-b border-[#2c2c2e]">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-medium text-[#a1a1a6] uppercase tracking-wider flex items-center gap-1">
            <User size={11} />
            Resume
          </span>
          {resume && (
            <button
              type="button"
              aria-label="Remove resume"
              onClick={() => deleteMutation.mutate(resume.id)}
              className="p-1.5 text-[#a1a1a6] hover:text-red-400 transition-colors"
            >
              <Trash2 size={12} />
            </button>
          )}
        </div>
        {resume ? (
          <div className="bg-[#2c2c2e] rounded-md px-3 py-2 text-[12px]">
            <div className="flex items-center gap-2 text-[#9e9e9e]">
              <FileText size={12} />
              <span className="truncate flex-1">{resume.filename}</span>
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              {resume.parsed_skills.slice(0, 4).map((s) => (
                <span key={s} className="text-[10px] px-1 py-0.5 rounded bg-[#3a3a3c] text-[#9e9e9e]">
                  {s}
                </span>
              ))}
              {resume.parsed_skills.length > 4 && (
                <span className="text-[10px] text-[#a1a1a6]">+{resume.parsed_skills.length - 4}</span>
              )}
            </div>
            {resume.years_experience && (
              <p className="text-[10px] text-[#a1a1a6] mt-1">
                {resume.years_experience} yr exp · {resume.seniority_level}
              </p>
            )}
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="mt-1.5 py-1.5 text-[10px] text-[#a5b4fc] hover:text-white transition-colors"
            >
              Swap resume
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={uploadMutation.isPending}
            onClick={() => fileInputRef.current?.click()}
            className="w-full border border-dashed border-[#3a3a3c] rounded-md px-3 py-4 text-center cursor-pointer hover:border-[#6366f1] transition-colors"
          >
            <Upload size={16} className="mx-auto text-[#a1a1a6] mb-1" />
            <span className="block text-[11px] text-[#a1a1a6]">
              {uploadMutation.isPending ? "Uploading..." : "Upload resume (PDF, DOCX or TXT)"}
            </span>
            <span className="block text-[10px] text-[#a1a1a6] mt-0.5">
              Up to 10 MB. Enables AI job matching
            </span>
          </button>
        )}
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.txt"
          aria-label="Resume file"
          hidden
          onChange={handleFileChange}
        />
        {resumeError && (
          <p role="alert" className="mt-2 text-[11px] text-red-300">{resumeError}</p>
        )}
        <p className="mt-2 text-[11px] text-[#a1a1a6]">
          Your resume and runs are tied to this browser. Clearing browser data loses access to them.
        </p>
      </div>

      {/* New Extraction */}
      <div className="px-3 py-3 border-b border-[#2c2c2e]">
        <button
          type="button"
          aria-expanded={showForm}
          aria-controls="new-run"
          onClick={() => setShowForm(!showForm)}
          className="w-full flex items-center justify-center gap-2 py-2 rounded-lg bg-[#4f46e5] hover:bg-[#4338ca] text-white text-sm font-medium transition-colors disabled:opacity-50"
        >
          <Plus size={16} />
          New Extraction
        </button>
        {showForm && (
          <form id="new-run" onSubmit={handleCreateRun} className="mt-3 space-y-2">
            <label htmlFor="run-url" className="text-[11px] text-[#a1a1a6]">Job listings page URL</label>
            <input
              id="run-url"
              required
              aria-invalid={runError ? true : undefined}
              aria-describedby={runError ? "run-error" : undefined}
              type="url"
              placeholder="https://example.com/jobs"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              className="w-full px-3 py-2 rounded-md bg-[#2c2c2e] border border-[#3a3a3c] text-white text-[13px] placeholder:text-[#a1a1a6] focus:border-[#6366f1]"
            />
            <div className="flex items-center gap-2">
              <label htmlFor="max-pages" className="text-[11px] text-[#a1a1a6]">Max pages:</label>
              <input
                id="max-pages"
                type="number"
                min={1}
                max={10}
                value={maxPages}
                onChange={(e) => setMaxPages(Math.max(1, Math.min(10, Number(e.target.value))))}
                className="w-16 px-2 py-1 rounded-md bg-[#2c2c2e] border border-[#3a3a3c] text-white text-[13px] text-center focus:border-[#6366f1]"
              />
            </div>
            {runError && (
              <p id="run-error" role="alert" className="text-[11px] text-red-300">{runError}</p>
            )}
            <button
              type="submit"
              disabled={creating}
              className="w-full py-1.5 rounded-md bg-[#4f46e5] hover:bg-[#4338ca] text-white text-[13px] font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {creating ? "Starting..." : "Start Extraction"}
            </button>
          </form>
        )}
      </div>

      {/* Run history label */}
      <div className="px-4 py-2">
        <p className="text-[11px] font-medium text-[#a1a1a6] uppercase tracking-wider">
          Run History
        </p>
      </div>

      {/* Runs list */}
      <GroupedRuns
        runs={runs || []}
        onSelect={handleSelectRun}
        activeId={activeRunId}
      />

      {/* Resource metrics */}
      <div className="px-4 py-3 border-t border-[#2c2c2e] space-y-1.5">
        <p className="text-[10px] text-[#a1a1a6] uppercase tracking-wider font-medium">
          System
        </p>
        <div className="flex items-center gap-2 text-[11px] text-[#a1a1a6]">
          <Cpu size={12} />
          <span>CPU {health?.cpu_percent?.toFixed(0) ?? "—"}%</span>
          <HardDrive size={12} />
          <span>MEM {health?.memory_percent?.toFixed(0) ?? "—"}%</span>
        </div>
      </div>
    </aside>
  );
}
