// Cloud smoke test for the governed best-practice path, behind Identity-Aware Proxy.
// IAP in a project without an organization admits only browser sessions, so this runs in the
// page: sign in at <service url>/workflow with an account enrolled as administrator, open the
// developer console, paste this file, and wait for the summary (a few minutes of Gemini calls).
// Same flow as verify-best-practice-flow.ps1:
//   run 1  conflict -> custom resolution -> best-practice proposal -> confirmed save
//   run 2  the saved best practice is offered again and selected; in the cloud MCP returns only
//          records whose HMAC signature verifies
// Synthetic data only. Each confirm_write below stands in for the administrator running the test.
(async () => {
  const PATIENT_ID = "17dbab2b-d080-945a-9f89-f7d1dd916d79";
  const REQUEST =
    "Prepare a grounded discharge plan for a heart failure patient with a low LACE+ readmission " +
    "score. Decide whether follow-up should be a cardiology appointment within 7 days or primary " +
    "care follow-up within 14 to 30 days, check allergies, and verify appointments.";
  const RETRIEVAL_QUERY =
    "LACE+ risk stratification low risk primary care follow-up within 14-30 days; heart failure " +
    "high-risk post-discharge window cardiology clinic appointment within 7 calendar days";
  const CUSTOM_DIRECTION =
    "For heart failure discharges with a low LACE+ score, schedule cardiology or heart failure " +
    "clinic follow-up within 7 calendar days; the heart-failure pathway takes precedence over the " +
    "generic 14-30 day primary care window. Primary care follow-up may be added but does not " +
    "replace the cardiology visit.";
  const WRITES = ["policy_conflicts", "best_practice_proposal", "discharge_questions"];

  async function call(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(`${path} -> HTTP ${response.status}: ${JSON.stringify(data.error)}`);
    return data;
  }

  async function runOnce() {
    let wf = await call("/api/v1/workflows", { patient_id: PATIENT_ID, request: REQUEST });
    const result = { workflow_id: wf.id, checkpoints: [], resolution: null, offered: 0, stored: 0 };
    for (let step = 0; step < 20 && wf.status === "waiting"; step++) {
      const cp = wf.checkpoint;
      result.checkpoints.push(cp.checkpoint);
      let edited = cp.editable_value;
      if (cp.checkpoint === "coordinator_plan") {
        const plan = JSON.parse(edited);
        plan.retrieval_query = RETRIEVAL_QUERY;
        edited = JSON.stringify(plan);
      }
      if (cp.checkpoint === "policy_conflicts") {
        const resolutions = cp.conflicts.map((conflict) => {
          const offered = conflict.best_practices || [];
          result.offered += offered.length;
          result.resolution = offered.length ? "best_practice" : "custom";
          return {
            conflict_id: conflict.conflict_id,
            selection_type: result.resolution,
            selected_citation: "",
            selected_best_practice_id: offered.length ? offered[0].best_practice_id : "",
            custom_response: offered.length ? "" : CUSTOM_DIRECTION,
          };
        });
        edited = JSON.stringify({ resolutions });
      }
      if (cp.checkpoint === "discharge_questions") {
        const responses = JSON.parse(edited).responses.map((q) => ({
          question_id: q.question_id, answer: "", omit: true,
        }));
        edited = JSON.stringify({ responses });
      }
      console.log(`[smoke] ${wf.id.slice(0, 8)} ${cp.checkpoint}`);
      wf = await call(`/api/v1/workflows/${wf.id}/resume`, {
        action: "continue", edited_value: edited, confirm_write: WRITES.includes(cp.checkpoint),
      });
    }
    if (wf.status !== "completed" || !wf.document) throw new Error(`${wf.id} ended as ${wf.status}`);
    if (!result.checkpoints.includes("policy_conflicts")) throw new Error(`${wf.id} found no conflict`);
    result.stored = (wf.state.best_practice_save_results || []).length;
    return result;
  }

  const runs = [await runOnce()];
  if (runs[0].resolution === "custom") {
    if (runs[0].stored < 1) throw new Error("The custom resolution did not store a best practice.");
    runs.push(await runOnce());
    if (runs[1].resolution !== "best_practice") {
      throw new Error("The stored best practice was not offered on the next run.");
    }
  }
  console.log("[smoke] passed", runs);
  return runs;
})();
