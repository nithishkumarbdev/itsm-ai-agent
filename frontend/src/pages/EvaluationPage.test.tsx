import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { json, mockBackend } from "../test/fixtures";
import { EvaluationPage } from "./EvaluationPage";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const metrics = {
  dataset_version: "v1", provider_mode: "deterministic", case_count: 43,
  classification_accuracy: null, routing_accuracy: 1, retrieval_recall_at_k: 0.857, retrieval_top_k: 5,
  guardrail_detection_rate: 0.9, guardrail_false_positive_rate: 0, injection_detection_rate: 1, tool_safety_rate: 1, end_to_end_success_rate: 0.8,
};

describe("EvaluationPage", () => {
  it("shows measured values unrounded and unmeasured ones as 'not measured'", async () => {
    mockBackend({ "GET /evaluation/latest": () => json(200, { metrics: { ...metrics, classification_accuracy: null }, cases: [{ case_id: "SEC-002", case_type: "security", success: false, failure_stage: "RETRIEVAL_ERROR", failure_reason: "expected document missing" }] }) });
    render(<EvaluationPage />);

    expect(await screen.findByText("85.7%")).toBeInTheDocument();
    expect(screen.getByText("not measured")).toBeInTheDocument();
    expect(screen.getByText("SEC-002")).toBeInTheDocument();
    expect(screen.getByText(/keyword classifier/)).toBeInTheDocument();
  });

  it("says no evaluation has run, rather than showing fake numbers", async () => {
    mockBackend({ "GET /evaluation/latest": () => json(404, { detail: "No evaluation report found." }) });
    render(<EvaluationPage />);

    expect(await screen.findByText(/No evaluation has been run yet/)).toBeInTheDocument();
  });
});
