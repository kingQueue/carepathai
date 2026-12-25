"use strict";

// Shows the model's structured answers as labelled text, and lets a person edit them as a form.
// Everything goes in as textContent or a field value, never as HTML.

const ROLE_NAMES = {
  coordinator: "Care plan outline",
  evidence_researcher: "Evidence found",
  care_operations: "Care actions",
  best_practice_writer: "Best practice proposal",
  safety_reviewer: "Safety review",
  clarification_coordinator: "Questions for the clinician",
  discharge_document_writer: "Discharge document",
  admin_custom_prompt: "Custom prompt",
};

// Label of every field, in reading order.
const FIELD_NAMES = {
  title: "Title", label: "Topic", topic: "Topic", heading: "Heading", objective: "Goal", safe_to_draft: "Safe to write the document",
  introduction: "Introduction", summary: "Summary", evidence_summary: "Summary", operations_summary: "Summary",
  claim: "Finding", action: "Action", question: "Question", body: "Text", recommendation: "Recommendation",
  reason: "Why", why_needed: "Why it matters", rationale: "Why", answer_hint: "Example answer", applicability_conditions: "When it applies",
  retrieval_query: "Policy search used", findings: "Findings", actions: "Actions", medication_safety_flags: "Medication safety", medications: "Medications", concern: "Concern", recommended_review: "Review needed", sections: "Sections", questions: "Questions", proposals: "Proposals",
  concerns: "Concerns", unsupported_claims: "Claims without evidence", already_in_plan: "Already in the plan", required_changes: "Changes needed",
  success_criteria: "What success looks like", risks: "Risks", evidence_gaps: "Missing evidence", tool_failures: "Tool problems",
  decision_support_notes: "Notes for the clinician", source_tool: "Checked with", citations: "Sources", allowed_citations: "Policies available to cite",
};
const FIELD_ORDER = Object.keys(FIELD_NAMES);
// Fixed safety flags and internal IDs. They stay in the data but nobody has to read them.
const HIDDEN_FIELDS = new Set(["requires_human_review", "requires_clinical_review", "requires_admin_review", "question_id", "conflict_id", "check_id", "rule_id"]);
// Chosen from values the server checks, so free typing could only break them.
const FIXED_FIELDS = new Set(["source_tool", "allowed_citations"]);
const SOURCE_FIELDS = new Set(["citations", "allowed_citations"]);

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
const plainWords = (key) => { const words = key.replaceAll("_", " "); return words.charAt(0).toUpperCase() + words.slice(1); };
const fieldName = (key) => FIELD_NAMES[key] || plainWords(key);
const roleName = (role) => ROLE_NAMES[role] || plainWords(role);
const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
function visibleKeys(value) {
  const place = (key) => { const index = FIELD_ORDER.indexOf(key); return index < 0 ? FIELD_ORDER.length : index; };
  return Object.keys(value).filter((key) => !HIDDEN_FIELDS.has(key)).sort((a, b) => place(a) - place(b));
}
function plainValue(key, value) {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === null || value === "") return "None";
  return key === "source_tool" ? plainWords(String(value)) : String(value);
}

function parseAnswer(text) {
  try { const value = JSON.parse(text); return isObject(value) ? value : null; } catch { return null; }
}

function readValue(key, value) {
  if (isObject(value)) return readAnswer(value);
  if (!Array.isArray(value)) return make("p", "answer-text", plainValue(key, value));
  if (!value.length) return make("p", "answer-text muted", "None");
  if (SOURCE_FIELDS.has(key)) {
    const row = make("div", "source-list");
    row.append(...value.map((item) => make("span", "source-chip", String(item))));
    return row;
  }
  const list = make("ol", value.some(isObject) ? "answer-items" : "answer-list");
  for (const item of value) { const row = make("li"); if (isObject(item)) row.appendChild(readAnswer(item)); else row.textContent = plainValue(key, item); list.appendChild(row); }
  return list;
}

function readAnswer(value) {
  const root = make("div", "answer");
  for (const key of visibleKeys(value)) {
    const field = make("div", "answer-field");
    field.append(make("div", "answer-label", fieldName(key)), readValue(key, value[key]));
    root.appendChild(field);
  }
  return root;
}

// One line that says what an answer is about, for the closed state.
function answerPreview(value) {
  const key = visibleKeys(value).find((name) => typeof value[name] === "string" && value[name].length > 20);
  return key ? value[key] : "";
}

// ---- Editing. Each editor is {node, read}: read() returns the edited value.

function textEditor(label, value) {
  const input = make("textarea", "answer-input"); input.rows = 1; input.value = value; input.setAttribute("aria-label", label);
  const fit = () => { input.style.height = "auto"; input.style.height = `${input.scrollHeight + 2}px`; };
  input.addEventListener("input", fit); requestAnimationFrame(fit);
  return {node: input, read: () => input.value};
}

function listEditor(key, values) {
  const label = fieldName(key); const root = make("div", "edit-list"); const rows = [];
  const canAdd = !SOURCE_FIELDS.has(key) && !values.some(isObject);
  const empty = make("p", "answer-text muted", "None");
  const refresh = () => { empty.hidden = rows.length > 0; };
  const add = (value) => {
    const row = make("div", isObject(value) ? "edit-item edit-group" : "edit-item");
    const editor = isObject(value) ? objectEditor(value)
      : SOURCE_FIELDS.has(key) ? {node: make("span", "source-chip", String(value)), read: () => value}
      : textEditor(`${label}, item ${rows.length + 1}`, String(value));
    const remove = make("button", "link-button", "Remove"); remove.type = "button";
    remove.setAttribute("aria-label", `Remove from ${label}: ${(isObject(value) ? answerPreview(value) : String(value)).slice(0, 60) || "new item"}`);
    remove.addEventListener("click", () => { rows.splice(rows.indexOf(editor), 1); row.remove(); refresh(); });
    row.append(editor.node, remove); rows.push(editor);
    root.insertBefore(row, canAdd ? addButton : null); refresh(); return editor;
  };
  const addButton = make("button", "link-button", "Add another"); addButton.type = "button"; addButton.setAttribute("aria-label", `Add to ${label}`);
  addButton.addEventListener("click", () => add("").node.focus());
  root.appendChild(empty); if (canAdd) root.appendChild(addButton);
  values.forEach(add); refresh();
  // A line added and left blank is not an item.
  return {node: root, read: () => rows.map((editor) => editor.read()).filter((value) => typeof value !== "string" || value.trim())};
}

function valueEditor(key, value) {
  if (FIXED_FIELDS.has(key) || value === null) return {node: readValue(key, value), read: () => value};
  if (Array.isArray(value)) return listEditor(key, value);
  if (isObject(value)) return objectEditor(value);
  if (typeof value === "boolean") {
    const select = make("select", "answer-select"); select.setAttribute("aria-label", fieldName(key));
    for (const text of ["Yes", "No"]) select.appendChild(make("option", "", text));
    select.value = value ? "Yes" : "No";
    return {node: select, read: () => select.value === "Yes"};
  }
  const editor = textEditor(fieldName(key), String(value));
  return typeof value === "number" ? {node: editor.node, read: () => Number(editor.read())} : editor;
}

function objectEditor(value) {
  const root = make("div", "answer"); const editors = {};
  for (const key of visibleKeys(value)) {
    editors[key] = valueEditor(key, value[key]);
    const field = make("div", "answer-field"); field.append(make("div", "answer-label", fieldName(key)), editors[key].node); root.appendChild(field);
  }
  // Start from the original, so hidden fields keep their value and place.
  return {node: root, read: () => Object.fromEntries(Object.keys(value).map((key) => [key, editors[key] ? editors[key].read() : value[key]]))};
}
