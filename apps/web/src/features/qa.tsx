"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, write, type User } from "@nachtlabs/api-client";
import { Badge, Empty, ErrorNotice, Form, Heading, Loading } from "@/components/ui";

type StepResult = {
  name: string;
  method: string;
  path: string;
  status: number | null;
  passed: boolean;
  error: string | null;
  detail: string | null;
  duration_ms: number;
};

type QARunResult = {
  id: number;
  target: string;
  plan: string;
  passed: boolean;
  total: number;
  failures: { name: string; status: number | null; error: string | null; detail: string | null }[];
  steps: StepResult[];
  started_at: string;
  finished_at: string;
};

type ResultsList = {
  results: QARunResult[];
  count: number;
};

type GateConfig = {
  configured: boolean;
  target_url: string | null;
  plan: string | null;
  max_attempts: number | null;
  enabled: boolean;
};

export function QAScreen({ user }: { user: User }) {
  const [target, setTarget] = useState("http://192.168.2.170:3040");
  const [plan, setPlan] = useState("brain");
  const [lastRun, setLastRun] = useState<QARunResult | null>(null);
  const queryClient = useQueryClient();

  const { data: results, isLoading: loadingResults } = useQuery({
    queryKey: ["qa-results"],
    queryFn: () => api<ResultsList>("/qa/results"),
    refetchInterval: 10000,
  });

  const runMutation = useMutation({
    mutationFn: () => write<QARunResult>("/qa/run", { target, plan }),
    onSuccess: (data: QARunResult) => {
      setLastRun(data);
      queryClient.invalidateQueries({ queryKey: ["qa-results"] });
    },
  });

  return (
    <div className="space-y-6">
      <Heading
        title="Quality Assurance"
        note="Run user-simulation tests against any service. Tests execute inside the API container and return structured pass/fail results."
      />

      <BuildGate />

      {/* Run form */}
      <Form
        fields={[
          { name: "target", label: "Target URL", type: "url", required: true },
          {
            name: "plan",
            label: "Test Plan",
            type: "select",
            options: [
              { value: "brain", label: "Brain app (11 steps)" },
              { value: "generic", label: "Generic (1 step)" },
            ],
          },
        ]}
        initial={{ target, plan }}
        onFieldChange={(name, value) => {
          if (name === "target") setTarget(value);
          if (name === "plan") setPlan(value);
        }}
        submit={async () => {
          await runMutation.mutateAsync();
        }}
        label="Run Tests"
      >
        {runMutation.isError && (
          <ErrorNotice error={runMutation.error} />
        )}
      </Form>

      {/* Latest run results */}
      {lastRun && (
        <div className="card space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-semibold">
              {lastRun.passed ? (
                <Badge good>All {lastRun.total} tests passed</Badge>
              ) : (
                <Badge>
                  {lastRun.failures.length} of {lastRun.total} failed
                </Badge>
              )}
            </h3>
            <span className="text-sm text-gray-400">
              {lastRun.finished_at?.replace("T", " ").slice(0, 19)} UTC
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-700 text-left">
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Test</th>
                  <th className="py-2 pr-4">Method</th>
                  <th className="py-2 pr-4">Path</th>
                  <th className="py-2 pr-4">HTTP</th>
                  <th className="py-2 pr-4">ms</th>
                  <th className="py-2">Detail</th>
                </tr>
              </thead>
              <tbody>
                {lastRun.steps.map((s, i) => (
                  <tr key={i} className="border-b border-gray-800">
                    <td className="py-2 pr-4">
                      {s.passed ? (
                        <span className="text-green-400">✓</span>
                      ) : (
                        <span className="text-red-400">✗</span>
                      )}
                    </td>
                    <td className="py-2 pr-4 font-mono">{s.name}</td>
                    <td className="py-2 pr-4">{s.method}</td>
                    <td className="py-2 pr-4 font-mono text-xs">{s.path}</td>
                    <td className="py-2 pr-4">{s.status ?? "—"}</td>
                    <td className="py-2 pr-4">{s.duration_ms}</td>
                    <td className="py-2 text-xs text-gray-400">
                      {s.detail || s.error || ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Run history */}
      <div>
        <h3 className="text-lg font-semibold mb-3">Run History</h3>
        {loadingResults ? (
          <Loading />
        ) : results && results.results && results.results.length > 0 ? (
          <div className="space-y-2">
            {results.results.map((r) => (
              <div key={r.id} className="card flex items-center justify-between text-sm">
                <div className="flex items-center gap-3">
                  <span className={r.passed ? "text-green-400" : "text-red-400"}>
                    {r.passed ? "✓" : "✗"}
                  </span>
                  <span className="font-mono">{r.target}</span>
                  <Badge good={r.passed}>
                    {r.passed ? `${r.total}/${r.total}` : `${r.total - r.failures.length}/${r.total}`}
                  </Badge>
                </div>
                <span className="text-xs text-gray-500">
                  {r.finished_at?.replace("T", " ").slice(0, 19)} UTC
                </span>
              </div>
            ))}
          </div>
        ) : (
          <Empty title="No runs yet">
            <p>Run a test plan above to see results here.</p>
          </Empty>
        )}
      </div>
    </div>
  );
}

function BuildGate() {
  const queryClient = useQueryClient();
  const [target, setTarget] = useState("http://192.168.2.170:3040");
  const [plan, setPlan] = useState("generic");
  const [attempts, setAttempts] = useState("3");
  const [enabled, setEnabled] = useState("false");
  const [retestId, setRetestId] = useState("");

  const { data: config, isLoading } = useQuery({
    queryKey: ["qa-config"],
    queryFn: () => api<GateConfig>("/qa/config"),
    refetchInterval: 15000,
  });

  const saveMutation = useMutation({
    mutationFn: () =>
      write<GateConfig>(
        "/qa/config",
        {
          target_url: target,
          plan,
          max_attempts: Number(attempts) || 3,
          enabled: enabled === "true",
        },
        "PUT",
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["qa-config"] });
      queryClient.invalidateQueries({ queryKey: ["qa-results"] });
    },
  });

  const retestMutation = useMutation({
    mutationFn: () =>
      write<{ state: string; stage: string; error_code: string | null }>(
        `/runs/${encodeURIComponent(retestId.trim())}/qa-retest`,
        {},
      ),
  });

  return (
    <div className="card space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h3 className="text-lg font-semibold">
            Build Gate{" "}
            <span className="text-sm text-gray-400">(ADR 0008)</span>
          </h3>
          <p className="text-sm text-gray-400">
            When enforced, every run is user-tested against this target before it can be
            reported built. Red parks the run until it re-tests green — the gate never
            guesses a fix.
          </p>
        </div>
        <Badge good={config?.enabled}>
          {config?.enabled ? "ENFORCED" : "OFF"}
        </Badge>
      </div>

      {isLoading ? (
        <Loading />
      ) : (
        <Form
          fields={[
            { name: "target", label: "Target URL", type: "url", required: true },
            {
              name: "plan",
              label: "Test Plan",
              type: "select",
              options: [
                { value: "generic", label: "Generic (health, API, search, 404)" },
                { value: "brain", label: "Brain app (11 steps)" },
              ],
            },
            { name: "attempts", label: "Max fix attempts", type: "number" },
            {
              name: "enabled",
              label: "Enforce gate",
              type: "select",
              options: [
                { value: "true", label: "Enforced — red blocks delivery" },
                { value: "false", label: "Off — builds deliver without the gate" },
              ],
            },
          ]}
          initial={{
            target: config?.target_url ?? target,
            plan: config?.plan ?? plan,
            attempts: config?.max_attempts != null ? String(config.max_attempts) : attempts,
            enabled: config?.enabled ? "true" : "false",
          }}
          onFieldChange={(name, value) => {
            if (name === "target") setTarget(value);
            if (name === "plan") setPlan(value);
            if (name === "attempts") setAttempts(value);
            if (name === "enabled") setEnabled(value);
          }}
          submit={async () => {
            await saveMutation.mutateAsync();
          }}
          label="Save Gate Config"
        >
          {saveMutation.isError && (
            <ErrorNotice error={saveMutation.error} />
          )}
        </Form>
      )}

      <div>
        <label className="block text-sm text-gray-400" htmlFor="qa-retest-run">
          Re-test a parked run
        </label>
        <div className="mt-1 flex gap-2">
          <input
            id="qa-retest-run"
            value={retestId}
            onChange={(e) => setRetestId(e.target.value)}
            placeholder="Run UUID parked at the QA gate (human_review / qa_gate_failed)"
            className="flex-1"
          />
          <button
            type="button"
            disabled={!retestId.trim() || retestMutation.isPending}
            onClick={() => retestMutation.mutateAsync()}
          >
            {retestMutation.isPending ? "Testing…" : "Re-test now"}
          </button>
        </div>
        {retestMutation.data && (
          <p
            className={`mt-2 text-sm ${
              retestMutation.data.state === "human_review" &&
              retestMutation.data.error_code === "qa_gate_failed"
                ? "text-red-400"
                : "text-green-400"
            }`}
          >
            {retestMutation.data.state === "human_review" &&
            retestMutation.data.error_code === "qa_gate_failed"
              ? "GATE-RED — parked again. Fix the cause, then re-test."
              : "GATE-GREEN — the run is moving forward."}
          </p>
        )}
        {retestMutation.isError && (
          <ErrorNotice error={retestMutation.error} />
        )}
      </div>
    </div>
  );
}
