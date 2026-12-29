"use strict";

const nextRole = {patient_id:"Validate patient scope",request:"Coordinator planning",coordinator_plan:"Evidence research",evidence_research:"Care operations",operations_plan:"Check evidence and policy conflicts",policy_conflicts:"Generate a best practice or continue",best_practice_proposal:"Store approved FHIR best practice",safety_review:"Apply corrections or identify unresolved questions",discharge_questions:"Generate protected discharge document"};
const byId = (id) => document.getElementById(id);
let workflowId = new URLSearchParams(window.location.search).get("id");
let authorization = "";
let currentCheckpoint = "";
let reviewEditor = null;

function showLoading(checkpoint) { byId("loading-role").textContent = nextRole[checkpoint] || "Loading workflow"; byId("loading").classList.add("visible"); }
function hideLoading() { byId("loading").classList.remove("visible"); }
function errorText(error) {
  if (error?.userMessage) return error.userMessage;
  if (typeof error?.error?.detail === "string") return error.error.detail;
  if (typeof error?.error?.message === "string") return error.error.message;
  return "The request could not be completed. Review the highlighted information and try again.";
}

function renderHistory(items=[]) {
  const root=byId("history"); root.replaceChildren();
  for (const item of items) {
    const row=document.createElement("div"); row.className="history-row";
    const route=`${item.route_target || "standard"}${item.cache_hit ? " · cache hit" : ""}`;
    for (const value of [item.role,item.model,route,`${item.total_tokens} / ${item.context_window}`]) { const cell=document.createElement("span"); cell.textContent=value; row.appendChild(cell); }
    root.appendChild(row);
  }
  byId("history-card").hidden=!items.length;
}

function renderMcp(discovery,calls=[]) {
  const hasData=Boolean(discovery || calls.length); byId("mcp-card").hidden=!hasData; if (!hasData) return;
  const tools=discovery?.tools || [];
  byId("mcp-server").textContent=`${discovery?.server_name || "pending"} ${discovery?.server_version || ""}`;
  byId("mcp-transport").textContent=`${discovery?.transport || "pending"} / ${discovery?.protocol_version || "pending"}`;
  byId("mcp-tool-count").textContent=String(tools.length);
  byId("mcp-auth").textContent=tools[0]?.authentication?.required ? "Workload identity + internal authorization" : "pending";
  byId("mcp-discovery").textContent=JSON.stringify(tools,null,2);
  const root=byId("mcp-history"); root.replaceChildren();
  for (const item of calls) {
    const row=document.createElement("div"); row.className="mcp-row";
    const values=[item.tool_name,item.transport,`${item.trace_verified ? "Verified" : "Unverified"} · ${item.trace_id}`,`${Number(item.duration_ms).toFixed(1)} ms`,`${item.connection_attempts} attempt(s)`];
    for (const value of values) { const cell=document.createElement("span"); cell.textContent=value; if (String(value).startsWith("Verified")) cell.className="ok"; row.appendChild(cell); }
    root.appendChild(row);
  }
}

function renderQuestions(checkpoint) {
  const root=byId("questionnaire"); root.replaceChildren();
  const questions=checkpoint.questions || [];
  if (!questions.length) {
    const note=document.createElement("p"); note.className="notice"; note.textContent="No material discharge questions remain unanswered. Continue to generate the document."; root.appendChild(note);
  }
  for (const question of questions) {
    const card=document.createElement("fieldset"); card.className="question-card"; card.dataset.questionId=question.question_id;
    const legend=document.createElement("legend"); legend.textContent=question.label; card.appendChild(legend);
    const prompt=document.createElement("p"); prompt.className="question-text"; prompt.textContent=question.question; card.appendChild(prompt);
    const why=document.createElement("p"); why.className="field-help"; why.textContent=`Why this matters: ${question.why_needed}`; card.appendChild(why);
    const label=document.createElement("label"); label.textContent="Answer"; label.htmlFor=`answer-${question.question_id}`; card.appendChild(label);
    const answer=document.createElement("textarea"); answer.id=label.htmlFor; answer.className="question-answer"; answer.maxLength=2000; answer.placeholder=question.answer_hint || "Enter the confirmed information"; card.appendChild(answer);
    const itemError=document.createElement("p"); itemError.className="question-error"; itemError.id=`error-${question.question_id}`; itemError.setAttribute("role","alert"); itemError.hidden=true; card.appendChild(itemError); answer.setAttribute("aria-describedby",itemError.id);
    const omitLabel=document.createElement("label"); omitLabel.className="omit-row";
    const clearError=()=>{ card.classList.remove("has-error"); answer.removeAttribute("aria-invalid"); itemError.hidden=true; itemError.textContent=""; };
    answer.addEventListener("input",clearError);
    const omit=document.createElement("input"); omit.type="checkbox"; omit.className="question-omit"; omit.addEventListener("change",()=>{ answer.disabled=omit.checked; if (omit.checked) answer.value=""; clearError(); });
    omitLabel.append(omit,document.createTextNode(" Omit this item from the discharge document")); card.appendChild(omitLabel);
    root.appendChild(card);
  }
}

function collectQuestionResponses() {
  const responses=[];
  const missing=[];
  for (const card of byId("questionnaire").querySelectorAll(".question-card")) {
    const answer=card.querySelector(".question-answer"); const omit=card.querySelector(".question-omit"); const itemError=card.querySelector(".question-error"); const value=answer.value.trim();
    card.classList.remove("has-error"); answer.removeAttribute("aria-invalid"); itemError.hidden=true; itemError.textContent="";
    if (!value && !omit.checked) {
      card.classList.add("has-error"); answer.setAttribute("aria-invalid","true"); itemError.textContent="Enter an answer or select ‘Omit this item’ to continue."; itemError.hidden=false; missing.push(answer);
    }
    responses.push({question_id:card.dataset.questionId,answer:value,omit:omit.checked});
  }
  if (missing.length) { missing[0].focus(); throw {userMessage:`Complete or explicitly omit ${missing.length} remaining ${missing.length === 1 ? "item" : "items"} before generating the discharge document.`}; }
  return JSON.stringify({responses});
}

function renderPolicyConflicts(checkpoint) {
  const root=byId("policy-conflicts"); root.replaceChildren();
  const report=checkpoint.evidence_sufficiency || {};
  const coverage=document.createElement("div"); coverage.className="evidence-summary";
  const covered=(report.checks || []).filter((item)=>item.present).length;
  coverage.textContent=`Evidence gate: ${covered} of ${(report.checks || []).length} required categories verified.`; root.appendChild(coverage);
  for (const conflict of checkpoint.conflicts || []) {
    const defaultResolution=conflict.default_resolution || conflict.prior_case_recommendation || {};
    const card=document.createElement("fieldset"); card.className="conflict-card"; card.dataset.conflictId=conflict.conflict_id;
    const legend=document.createElement("legend"); legend.textContent=conflict.label; card.appendChild(legend);
    const explanation=document.createElement("p"); explanation.className="question-text"; explanation.textContent=conflict.explanation; card.appendChild(explanation);
    if (conflict.prior_case_recommendation) {
      const prior=document.createElement("div"); prior.className="prior-case-note"; prior.textContent=conflict.prior_case_recommendation.note; card.appendChild(prior);
    }
    for (const option of conflict.options) {
      const label=document.createElement("label"); label.className="policy-option";
      const radio=document.createElement("input"); radio.type="radio"; radio.name=`conflict-${conflict.conflict_id}`; radio.value=option.citation_key; radio.dataset.kind="policy";
      if (defaultResolution.selection_type === "policy" && defaultResolution.selected_citation === option.citation_key) radio.checked=true;
      const text=document.createElement("span"); const title=document.createElement("strong"); title.textContent=`${option.document_title} — ${option.section_title}`;
      const citation=document.createElement("small"); citation.textContent=option.citation_key; const directive=document.createElement("span"); directive.textContent=option.directive;
      text.append(title,citation,directive); label.append(radio,text); card.appendChild(label);
    }
    for (const bestPractice of conflict.best_practices || []) {
      const label=document.createElement("label"); label.className="policy-option best-practice-option";
      const radio=document.createElement("input"); radio.type="radio"; radio.name=`conflict-${conflict.conflict_id}`; radio.value=bestPractice.best_practice_id; radio.dataset.kind="best_practice";
      if (defaultResolution.selection_type === "best_practice" && defaultResolution.selected_best_practice_id === bestPractice.best_practice_id) radio.checked=true;
      const text=document.createElement("span"); const title=document.createElement("strong"); title.textContent=`Best practice: ${bestPractice.title}`;
      const identity=document.createElement("small"); identity.textContent=`${bestPractice.best_practice_id} · ${bestPractice.match_reason}`;
      const recommendation=document.createElement("span"); recommendation.textContent=bestPractice.recommendation;
      const disclosure=document.createElement("small"); disclosure.textContent="Administrator approved · Generated from a prior corrected conflict · Human confirmation still required";
      text.append(title,identity,recommendation,disclosure); label.append(radio,text); card.appendChild(label);
    }
    const customLabel=document.createElement("label"); customLabel.className="policy-option custom-policy-option";
    const customRadio=document.createElement("input"); customRadio.type="radio"; customRadio.name=`conflict-${conflict.conflict_id}`; customRadio.value="custom"; customRadio.dataset.kind="custom";
    const customWrap=document.createElement("span"); const customTitle=document.createElement("strong"); customTitle.textContent="Use approved custom direction";
    const custom=document.createElement("textarea"); custom.className="conflict-custom"; custom.maxLength=2000; custom.placeholder="Example: We follow primary care referral for cases with these conditions.";
    if (defaultResolution.selection_type === "custom") { customRadio.checked=true; custom.value=defaultResolution.custom_response || ""; }
    custom.addEventListener("focus",()=>{ customRadio.checked=true; }); customWrap.append(customTitle,custom); customLabel.append(customRadio,customWrap); card.appendChild(customLabel);
    const itemError=document.createElement("p"); itemError.className="question-error"; itemError.setAttribute("role","alert"); itemError.hidden=true; card.appendChild(itemError);
    card.addEventListener("input",()=>{ card.classList.remove("has-error"); itemError.hidden=true; itemError.textContent=""; }); root.appendChild(card);
  }
}

function collectPolicyResolutions() {
  const resolutions=[]; const missing=[];
  for (const card of byId("policy-conflicts").querySelectorAll(".conflict-card")) {
    const selected=card.querySelector("input[type=radio]:checked"); const custom=card.querySelector(".conflict-custom"); const itemError=card.querySelector(".question-error");
    let message=""; if (!selected) message="Select a policy or enter approved custom direction."; else if (selected.dataset.kind === "custom" && !custom.value.trim()) message="Enter the approved custom direction.";
    if (message) { card.classList.add("has-error"); itemError.textContent=message; itemError.hidden=false; missing.push(selected || custom); continue; }
    resolutions.push({conflict_id:card.dataset.conflictId,selection_type:selected.dataset.kind,selected_citation:selected.dataset.kind === "policy" ? selected.value : "",selected_best_practice_id:selected.dataset.kind === "best_practice" ? selected.value : "",custom_response:selected.dataset.kind === "custom" ? custom.value.trim() : ""});
  }
  if (missing.length) { missing[0].focus(); throw {userMessage:"Resolve every potential policy conflict before continuing."}; }
  return JSON.stringify({resolutions});
}

function renderEvidence(report) {
  const card=byId("evidence-card"); const root=byId("evidence-checks"); root.replaceChildren();
  if (!report?.checks?.length) { card.hidden=true; return; }
  card.hidden=false;
  for (const check of report.checks) {
    const row=document.createElement("div"); row.className=`evidence-check ${check.present ? "evidence-present" : "evidence-missing"}`;
    const status=document.createElement("strong"); status.textContent=check.present ? "Verified" : "Needs human input";
    const label=document.createElement("span"); label.textContent=check.label; const source=document.createElement("small"); source.textContent=check.source;
    row.append(status,label,source); root.appendChild(row);
  }
}

// What an administrator needs to know about one answer after marking it.
const TRAINING_NOTES = {
  in_bucket: "Approved. Added to the training data.",
  upload_pending: "Approved, but it could not be added to the training data yet.",
  local_only: "Approved. Kept on this computer, because no training bucket is set.",
  custom_prompt: "Saved. Custom prompts are not used for training.",
  outdated_prompt: "Saved. Not used for training: the instructions for this step have changed since.",
  release_gate_case: "Saved. Not used for training: this request is one of the release tests.",
  needs_administrator: "Saved. An administrator must approve it before it is used for training.",
  incorrect: "Saved as incorrect. Not used for training.",
};

function feedbackStep(step) {
  const card=make("fieldset","question-card"); card.dataset.stepId=step.step_id;
  card.appendChild(make("legend","",`${roleName(step.role)}${step.kind === "feedback_retry" ? " · corrected answer" : ""}`));
  const value=parseAnswer(step.output);
  const preview=value ? answerPreview(value) : step.output;
  if (preview) card.appendChild(make("p","answer-preview",preview));
  const details=make("details"); details.open=step.kind === "feedback_retry";
  const summary=make("summary","","Read the full answer");
  details.append(summary,value ? readAnswer(value) : make("p","answer-text",step.output));
  details.appendChild(make("p","field-help",`Written by ${step.model}${step.kind === "self_check_retry" ? ", which corrected its own first answer" : ""}.`));
  card.appendChild(details);
  if (step.self_check_correct === false && step.self_check_issues.length) {
    const issues=make("div","notice"); issues.append(make("strong","","The model's own check found:"),readValue("concerns",step.self_check_issues)); card.appendChild(issues);
  }
  const buttons=make("div","verdict-row"); buttons.setAttribute("role","group"); buttons.setAttribute("aria-label",`Is this answer correct? ${roleName(step.role)}`);
  buttons.appendChild(make("span","verdict-question","Is this correct?"));
  const status=make("span","field-help"); status.setAttribute("role","status");
  const yes=make("button","verdict-button","Yes"); const no=make("button","verdict-button","No");
  const correction=correctionBox(step,(note)=>sendFeedback(card,controls,false,note),()=>no.focus());
  const controls={yes,no,status,correction,step};
  for (const button of [yes,no]) button.type="button";
  yes.addEventListener("click",()=>{ correction.hidden=true; sendFeedback(card,controls,true); });
  no.addEventListener("click",()=>{
    if (!controls.step.can_retry) { sendFeedback(card,controls,false); return; }
    correction.hidden=false; correction.querySelector("textarea").focus();
  });
  buttons.append(yes,no,status); card.append(buttons,correction); showVerdict(controls); return card;
}

function correctionBox(step,send,cancelled) {
  const box=make("div","correction-box"); box.hidden=true;
  const label=make("label","","What was wrong, or what should it say? (optional)"); label.htmlFor=`correction-${step.step_id}`;
  const text=make("textarea"); text.id=label.htmlFor; text.maxLength=2000; text.placeholder="Example: The follow-up must be with cardiology within 7 days, not 14.";
  const help=make("p","field-help","The model answers again using your note. Leave it blank to let the model find the problem itself.");
  const save=make("button","primary-button","Save and correct"); save.type="button"; save.addEventListener("click",()=>send(text.value.trim()));
  const cancel=make("button","link-button","Cancel"); cancel.type="button"; cancel.addEventListener("click",()=>{ box.hidden=true; cancelled(); });
  const row=make("div","verdict-row"); row.append(save,cancel); box.append(label,text,help,row); return box;
}

function showVerdict({yes,no,status,step}) {
  yes.setAttribute("aria-pressed",String(step.human_correct === true)); no.setAttribute("aria-pressed",String(step.human_correct === false));
  status.textContent=TRAINING_NOTES[step.training_status] || "";
}

async function sendFeedback(card,controls,correct,correction="") {
  const {status}=controls; const inputs=card.querySelectorAll("button, textarea");
  byId("feedback-error").textContent=""; inputs.forEach((input)=>{ input.disabled=true; });
  status.textContent=correct ? "Saving…" : controls.step.can_retry ? "Saving. The model is answering again…" : "Saving…";
  try {
    const data=await requestJson(`/api/v1/workflows/${workflowId}/feedback`,{method:"POST",headers:{"Content-Type":"application/json",...authHeaders()},body:JSON.stringify({step_id:card.dataset.stepId,correct,correction})});
    controls.step=data.step; controls.correction.hidden=true; showVerdict(controls);
    if (data.retry_failed) status.textContent="Saved as incorrect, but the model could not answer again.";
    if (data.retried_step) { status.textContent="Saved as incorrect. Review the corrected answer below."; card.after(feedbackStep(data.retried_step)); }
  } catch (error) { showVerdict(controls); byId("feedback-error").textContent=errorText(error); }
  finally { inputs.forEach((input)=>{ input.disabled=false; }); }
}

async function loadFeedback() {
  try {
    const data=await requestJson(`/api/v1/workflows/${workflowId}/feedback`,{headers:{...authHeaders()}});
    byId("feedback-training").textContent=data.approves_training
      ? "Only answers you mark yes, including corrected ones, are used to train the model."
      : "An administrator must approve an answer before it is used to train the model.";
    byId("feedback-steps").replaceChildren(...data.steps.map(feedbackStep)); byId("feedback-card").hidden=!data.steps.length;
  } catch (error) { byId("feedback-card").hidden=false; byId("feedback-error").textContent=errorText(error); }
}

const ENTRY_LABELS={running:"Running",done:"Done",attention:"Check this",failed:"Failed"};
let activity=null;
let activityTimer=0;

function activityEntry(entry) {
  const row=make("li",`activity-entry activity-${entry.status}`);
  const head=make("div","activity-head"); head.append(make("strong","",entry.title),make("span","activity-state",ENTRY_LABELS[entry.status] || entry.status));
  const time=make("span","field-help",new Date(entry.at).toLocaleTimeString()+(entry.seconds ? ` · ${entry.seconds.toFixed(1)} s` : "")); head.appendChild(time);
  row.append(head,make("p","activity-message",entry.message || "Working…"));
  if (entry.details.length) {
    const details=make("details"); details.dataset.entry=entry.id; const list=make("ul","answer-list");
    list.append(...entry.details.map((item)=>make("li","",item))); details.append(make("summary","",`Details (${entry.details.length})`),list); row.appendChild(details);
  }
  return row;
}

async function loadActivity() {
  activity=await requestJson(`/api/v1/workflows/${workflowId}/activity`,{headers:{...authHeaders()}});
  const list=byId("activity-list"); const open=new Set([...list.querySelectorAll("details[open]")].map((item)=>item.dataset.entry));
  list.replaceChildren(...activity.entries.map(activityEntry));
  for (const item of list.querySelectorAll("details")) item.open=open.has(item.dataset.entry);
  byId("activity-card").hidden=!activity.entries.length;
  return activity;
}

function showActivityStatus(running,text="") {
  byId("activity-title").textContent=running ? "Running automatically" : "What happened"; byId("activity-status").textContent=text;
  byId("activity-card").classList.toggle("is-running",running);
}

function activityText() {
  const lines=[`CarePath AI workflow log`,`Workflow: ${activity.workflow_id}`,`Mode: ${activity.automatic ? "automatic, no person reviewed every step" : "reviewed step by step"}`,`Status: ${activity.status}`,""];
  activity.entries.forEach((entry,index)=>{
    lines.push(`${index+1}. ${entry.title} [${ENTRY_LABELS[entry.status] || entry.status}] ${new Date(entry.at).toLocaleString()}${entry.seconds ? `, ${entry.seconds.toFixed(1)} s` : ""}`,`   ${entry.message}`,...entry.details.map((item)=>`   - ${item}`),"");
  });
  return lines.join("\n");
}

// Each request takes the run as far as it can; a long run needs more than one.
async function runAutomatically() {
  for (const id of ["workflow-card","start-card","activity-retry"]) byId(id).hidden=true;
  hideLoading(); byId("activity-error").textContent=""; byId("activity-card").hidden=false;
  showActivityStatus(true,"This usually takes one to two minutes. You can leave this page open.");
  const poll=async()=>{ try { await loadActivity(); } catch { /* The next poll or the final load shows the log. */ } activityTimer=setTimeout(poll,2000); };
  activityTimer=setTimeout(poll,500);
  try {
    let data;
    do {
      data=await requestJson(`/api/v1/workflows/${workflowId}/automatic`,{method:"POST",headers:{"Content-Type":"application/json",...authHeaders()},body:"{}"});
    } while (data.status === "waiting" && data.checkpoint?.checkpoint !== "best_practice_proposal");
    showActivityStatus(false); render(data);
  } catch (error) {
    showActivityStatus(false,"The run stopped."); byId("activity-error").textContent=errorText(error); byId("activity-retry").hidden=false;
  } finally { clearTimeout(activityTimer); loadActivity().catch(()=>{}); }
}

byId("activity-retry").addEventListener("click",async()=>{
  try {
    const data=await requestJson(`/api/v1/workflows/${workflowId}`,{headers:{...authHeaders()}});
    if (data.status === "waiting") runAutomatically(); else render(data);
  } catch (error) { byId("activity-error").textContent=errorText(error); }
});
byId("automatic-button").addEventListener("click",runAutomatically);
byId("activity-download").addEventListener("click",()=>{
  const url=URL.createObjectURL(new Blob([activityText()],{type:"text/plain"})); const link=make("a"); link.href=url; link.download=`carepath-log-${workflowId}.txt`;
  document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
});

function render(data) {
  hideLoading(); if (data.error) { byId("workflow-error").textContent=errorText(data.error); return; }
  byId("start-card").hidden=true; byId("security-card").hidden=false;
  workflowId=data.id; byId("prompt-card").hidden=!data.security?.custom_prompts_allowed;
  byId("security-actor").textContent=data.security?.actor_id || "pending";
  byId("security-roles").textContent=(data.security?.roles || []).join(", ");
  byId("security-patient").textContent=data.security?.patient_access_verified ? "Verified; patient ID locked" : "pending";
  byId("security-write").textContent=data.security?.final_write_requires_confirmation ? "Explicit confirmation required" : "Automatic run, no confirmation";
  byId("correlation-id").textContent=data.correlation_id || "pending";
  byId("security-audit").textContent=JSON.stringify(data.audit_events || [],null,2);
  renderHistory(data.token_usage_history || []);
  renderMcp(data.checkpoint?.mcp_discovery || data.state?.mcp_discovery,data.checkpoint?.mcp_call_history || data.state?.mcp_call_history || []);
  byId("activity-retry").hidden=true; byId("automatic-note").hidden=true;
  loadActivity().then(()=>{ byId("automatic-note").hidden=!activity.automatic; }).catch(()=>{});
  renderEvidence(data.checkpoint?.evidence_sufficiency || data.state?.evidence_sufficiency);
  if (data.status === "completed") {
    byId("workflow-card").hidden=true; byId("complete-card").hidden=false;
    const documentInfo=data.document || data.state?.discharge_document || {};
    byId("omitted-count").textContent=String(documentInfo.omitted_item_count || 0);
    byId("document-storage").textContent=documentInfo.storage_backend === "aes256gcm-database" ? `AES-256-GCM · key ${documentInfo.key_version || "versioned"}` : "Protected";
    loadFeedback(); return;
  }
  if (data.status === "error") { byId("workflow-card").hidden=true; byId("complete-card").hidden=false; byId("download-button").hidden=true; byId("download-error").textContent="The workflow ended before a document was created."; loadFeedback(); return; }
  if (data.status === "running") {
    byId("workflow-card").hidden=true; byId("activity-card").hidden=false; byId("activity-retry").hidden=false;
    byId("activity-status").textContent="A step is still running. Continue the run in a moment."; return;
  }
  const checkpoint=data.checkpoint; byId("workflow-card").hidden=false;
  currentCheckpoint=checkpoint.checkpoint;
  byId("checkpoint-title").textContent=`Review: ${checkpoint.checkpoint.replaceAll("_"," ")}`;
  byId("checkpoint-question").textContent=checkpoint.question; byId("role").textContent=checkpoint.role; byId("model").textContent=checkpoint.model;
  const usage=checkpoint.usage || {prompt_tokens:0,completion_tokens:0,total_tokens:0,context_window:1};
  byId("prompt-tokens").textContent=String(usage.prompt_tokens); byId("completion-tokens").textContent=String(usage.completion_tokens);
  const percent=Math.min(100,(usage.total_tokens / usage.context_window) * 100); byId("context-bar").style.width=`${percent}%`;
  byId("context-label").textContent=`${usage.total_tokens.toLocaleString()} / ${usage.context_window.toLocaleString()} context tokens (${percent.toFixed(2)}%)`;
  const isQuestions=checkpoint.value_type === "questions"; const isPolicyConflicts=checkpoint.value_type === "policy_conflicts";
  byId("standard-review").hidden=isQuestions || isPolicyConflicts; byId("questionnaire").hidden=!isQuestions; byId("policy-conflicts").hidden=!isPolicyConflicts;
  if (isQuestions) renderQuestions(checkpoint); else if (isPolicyConflicts) renderPolicyConflicts(checkpoint); else {
    showReview(checkpoint.editable_value,checkpoint.value_type === "json");
    byId("review-mode").hidden=!reviewEditor; byId("review-mode").textContent="Edit as JSON";
  }
  byId("continue-button").textContent=isQuestions ? "Confirm and generate document" : isPolicyConflicts ? "Confirm policy direction" : checkpoint.checkpoint === "best_practice_proposal" ? "Approve and store best practice" : "Continue workflow";
  byId("workflow-error").textContent="";
}

// A structured answer is edited as a form; plain text, or JSON on request, in the text box.
function showReview(text,asForm) {
  const value=asForm ? parseAnswer(text) : null;
  reviewEditor=value ? objectEditor(value) : null;
  byId("review-form").replaceChildren(...(reviewEditor ? [reviewEditor.node] : [])); byId("review-form").hidden=!reviewEditor;
  byId("review-value").value=text; byId("review-value").hidden=Boolean(reviewEditor);
}
function reviewedText() { return reviewEditor ? JSON.stringify(reviewEditor.read(),null,2) : byId("review-value").value; }
byId("review-mode").addEventListener("click",()=>{
  const toForm=!reviewEditor; const text=reviewedText();
  if (toForm && !parseAnswer(text)) { byId("workflow-error").textContent="This is not valid JSON yet. Fix it before going back to the form."; return; }
  byId("workflow-error").textContent=""; showReview(text,toForm); byId("review-mode").textContent=toForm ? "Edit as JSON" : "Back to the form";
});

async function requestJson(url,options={}) { const response=await fetch(url,options); const data=await response.json().catch(()=>({error:{code:"invalid_response"}})); if (!response.ok) throw data; return data; }
const iapMode=document.body.dataset.authMode==="iap";
function authHeaders() { return iapMode ? {} : {Authorization:authorization}; }
function authorize() { if (iapMode) return; const token=byId("access-token").value.trim(); if (!token) throw {error:{code:"token_required",message:"Paste an authorized bearer token."}}; authorization=`Bearer ${token}`; byId("access-token").value=""; }

byId("start-button").addEventListener("click",async()=>{
  const button=byId("start-button"); button.disabled=true; byId("start-error").textContent="";
  try {
    authorize(); showLoading(workflowId ? "load" : "patient_id");
    const data=workflowId ? await requestJson(`/api/v1/workflows/${workflowId}`,{headers:{...authHeaders()}})
      : await requestJson("/api/v1/workflows",{method:"POST",headers:{"Content-Type":"application/json",...authHeaders()},body:JSON.stringify({patient_id:byId("patient-id").value,request:byId("request").value})});
    workflowId=data.id; const automatic=!byId("new-workflow-fields").hidden && byId("automatic").checked;
    history.replaceState({},"",`/workflow?id=${workflowId}`); render(data); if (automatic) runAutomatically();
  } catch (error) { hideLoading(); byId("start-error").textContent=errorText(error); } finally { button.disabled=false; }
});

byId("continue-button").addEventListener("click",async()=>{
  const checkpoint=currentCheckpoint; const button=byId("continue-button"); button.disabled=true; showLoading(checkpoint);
  try {
    const editedValue=checkpoint === "discharge_questions" ? collectQuestionResponses() : checkpoint === "policy_conflicts" ? collectPolicyResolutions() : reviewedText();
    const data=await requestJson(`/api/v1/workflows/${workflowId}/resume`,{method:"POST",headers:{"Content-Type":"application/json",...authHeaders()},body:JSON.stringify({action:"continue",edited_value:editedValue,confirm_write:["discharge_questions","policy_conflicts","best_practice_proposal"].includes(checkpoint)})}); render(data);
  } catch (error) { hideLoading(); byId("workflow-error").textContent=errorText(error); } finally { button.disabled=false; }
});

byId("custom-button").addEventListener("click",async()=>{
  const button=byId("custom-button"); const answer=byId("custom-answer"); button.disabled=true; button.textContent="Running…"; byId("custom-error").textContent=""; answer.hidden=true;
  try {
    const data=await requestJson(`/api/v1/workflows/${workflowId}/prompts`,{method:"POST",headers:{"Content-Type":"application/json",...authHeaders()},body:JSON.stringify({prompt:byId("custom-prompt").value,include_workflow_context:byId("custom-context").checked})});
    answer.textContent=data.answer; answer.hidden=false; if (!byId("feedback-card").hidden) loadFeedback();
  } catch (error) { byId("custom-error").textContent=errorText(error); } finally { button.disabled=false; button.textContent="Run prompt"; }
});

byId("download-button").addEventListener("click",async()=>{
  byId("download-error").textContent="";
  try {
    const response=await fetch(`/api/v1/workflows/${workflowId}/document`,{headers:{...authHeaders()}});
    if (!response.ok) throw await response.json().catch(()=>({error:{code:"download_failed"}}));
    const blob=await response.blob(); const url=URL.createObjectURL(blob); const link=document.createElement("a");
    link.href=url; link.download=`carepath-discharge-${workflowId}.pdf`; document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
  } catch (error) { byId("download-error").textContent=errorText(error); }
});

if (workflowId) { byId("start-title").textContent="Resume a care plan"; byId("new-workflow-fields").hidden=true; byId("start-button").textContent="Load workflow"; }
