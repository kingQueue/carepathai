"use strict";

const nextRole = {patient_id:"Validate patient scope",request:"Coordinator planning",coordinator_plan:"Evidence research",evidence_research:"Care operations",operations_plan:"Safety review",safety_review:"Final coordination",final_plan:"Save confirmed draft"};
const byId = (id) => document.getElementById(id);
let workflowId = new URLSearchParams(window.location.search).get("id");
let authorization = "";

function showLoading(checkpoint) { byId("loading-role").textContent = nextRole[checkpoint] || "Loading workflow"; byId("loading").classList.add("visible"); }
function hideLoading() { byId("loading").classList.remove("visible"); }
function errorText(error) { return JSON.stringify(error,null,2); }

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

function render(data) {
  hideLoading(); if (data.error) { byId("workflow-error").textContent=errorText(data.error); return; }
  byId("start-card").hidden=true; byId("security-card").hidden=false;
  byId("security-actor").textContent=data.security?.actor_id || "pending";
  byId("security-roles").textContent=(data.security?.roles || []).join(", ");
  byId("security-patient").textContent=data.security?.patient_access_verified ? "Verified; patient ID locked" : "pending";
  byId("security-write").textContent=data.security?.final_write_requires_confirmation ? "Explicit confirmation required" : "pending";
  byId("correlation-id").textContent=data.correlation_id || "pending";
  byId("security-audit").textContent=JSON.stringify(data.audit_events || [],null,2);
  renderHistory(data.token_usage_history || []);
  renderMcp(data.checkpoint?.mcp_discovery || data.state?.mcp_discovery,data.checkpoint?.mcp_call_history || data.state?.mcp_call_history || []);
  if (data.status === "completed" || data.status === "error") { byId("workflow-card").hidden=true; byId("complete-card").hidden=false; byId("complete-output").textContent=JSON.stringify(data.state,null,2); return; }
  const checkpoint=data.checkpoint; byId("workflow-card").hidden=false;
  byId("checkpoint-title").textContent=`Review: ${checkpoint.checkpoint.replaceAll("_"," ")}`;
  byId("checkpoint-question").textContent=checkpoint.question; byId("role").textContent=checkpoint.role; byId("model").textContent=checkpoint.model;
  const usage=checkpoint.usage || {prompt_tokens:0,completion_tokens:0,total_tokens:0,context_window:1};
  byId("prompt-tokens").textContent=String(usage.prompt_tokens); byId("completion-tokens").textContent=String(usage.completion_tokens);
  const percent=Math.min(100,(usage.total_tokens / usage.context_window) * 100); byId("context-bar").style.width=`${percent}%`;
  byId("context-label").textContent=`${usage.total_tokens.toLocaleString()} / ${usage.context_window.toLocaleString()} context tokens (${percent.toFixed(2)}%)`;
  byId("review-value").value=checkpoint.editable_value;
  byId("continue-button").textContent=checkpoint.checkpoint === "final_plan" ? "Confirm and save draft" : "Continue workflow";
  byId("workflow-error").textContent="";
}

async function requestJson(url,options={}) { const response=await fetch(url,options); const data=await response.json().catch(()=>({error:{code:"invalid_response"}})); if (!response.ok) throw data; return data; }
function authorize() { const token=byId("access-token").value.trim(); if (!token) throw {error:{code:"token_required",message:"Paste an authorized bearer token."}}; authorization=`Bearer ${token}`; byId("access-token").value=""; }

byId("start-button").addEventListener("click",async()=>{
  const button=byId("start-button"); button.disabled=true; byId("start-error").textContent="";
  try {
    authorize(); showLoading(workflowId ? "load" : "patient_id");
    const data=workflowId ? await requestJson(`/api/v1/workflows/${workflowId}`,{headers:{Authorization:authorization}})
      : await requestJson("/api/v1/workflows",{method:"POST",headers:{"Content-Type":"application/json",Authorization:authorization},body:JSON.stringify({patient_id:byId("patient-id").value,request:byId("request").value})});
    workflowId=data.id; history.replaceState({},"",`/workflow?id=${workflowId}`); render(data);
  } catch (error) { hideLoading(); byId("start-error").textContent=errorText(error); } finally { button.disabled=false; }
});

byId("continue-button").addEventListener("click",async()=>{
  const checkpoint=byId("checkpoint-title").textContent.replace("Review: ","").replaceAll(" ","_"); const button=byId("continue-button"); button.disabled=true; showLoading(checkpoint);
  try {
    const data=await requestJson(`/api/v1/workflows/${workflowId}/resume`,{method:"POST",headers:{"Content-Type":"application/json",Authorization:authorization},body:JSON.stringify({action:"continue",edited_value:byId("review-value").value,confirm_write:checkpoint === "final_plan"})}); render(data);
  } catch (error) { hideLoading(); byId("workflow-error").textContent=errorText(error); } finally { button.disabled=false; }
});

if (workflowId) { byId("start-title").textContent="Resume a care plan"; byId("new-workflow-fields").hidden=true; byId("start-button").textContent="Load workflow"; }
