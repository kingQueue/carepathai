"""Generator for 20 realistic fictional hospital policies and clinical guidelines

for Hope Valley Health System (HVHS).
Used by CarePath AI agentic RAG workflows, discharge packet generation, and policy verification.
"""

import json
from pathlib import Path

DOCS_DIR = Path("data/documents")
DOCS_DIR.mkdir(parents=True, exist_ok=True)

DOCUMENTS = [
    {
        "id": "POL-DISCH-001",
        "title": "Inpatient Discharge Planning & Readiness Assessment Policy",
        "category": "Operations & Care Coordination",
        "citation_key": "HVHS-DISCH-2025.1",
        "file_name": "POL-DISCH-001_inpatient_discharge_planning.md",
        "summary": "Mandatory multidisciplinary criteria for inpatient discharge readiness, 24-hour advance discharge notice, caregiver engagement, and clinical stability indicators.",
        "keywords": ["discharge criteria", "readiness assessment", "multidisciplinary rounds", "caregiver", "AMA", "transportation", "follow-up"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-DISCH-001  
**Title:** Inpatient Discharge Planning & Clinical Readiness Assessment Policy  
**Effective Date:** January 15, 2025 | **Next Review:** January 15, 2026 | **Version:** 4.2  
**Department:** Nursing Leadership, Care Coordination, Hospital Medicine  
**Citation Reference:** [HVHS-DISCH-2025.1 §3.2]

---

## 1. Purpose & Administrative Scope
Discharge planning begins at the time of acute hospital admission. The objective of this policy is to establish standardized, evidence-based criteria ensuring that patients are discharged only when medically stable, safe post-acute disposition is verified, essential medications and medical equipment are confirmed, and required follow-up care is scheduled.

## 2. Multidisciplinary Discharge Readiness Criteria
Prior to releasing any inpatient, the attending physician or hospitalist must verify and document each of the following:

### 2.1 Clinical Stability Standards
* **Vital Signs:** Patient must maintain physiological stability for at least 12 consecutive hours prior to discharge (Systolic BP 90–160 mmHg, Heart Rate 50–100 bpm, Respiratory Rate 12–20 breaths/min, Temperature < 100.4°F / 38.0°C).
* **Oxygenation:** Resting SpO2 ≥ 92% on room air, or at documented baseline if prescribed chronic home oxygen therapy.
* **Oral Intake & Elimination:** Tolerating oral liquids and prescribed diet; adequate oral intake to maintain hydration; verified return of bowel and bladder function.
* **Pain Management:** Pain level managed adequately with oral analgesics for at least 12 hours prior to planned departure.

### 2.2 Transition of Care Coordination
* **Follow-up Appointments:** All needed primary care or specialty follow-up visits must be confirmed with date, time, clinician name, and clinic phone number printed in the discharge packet.
* **High-Risk Scheduling Window:** Patients with heart failure, acute coronary syndrome, newly diagnosed diabetes, or severe COPD must have an outpatient appointment scheduled within **7 calendar days** of discharge.
* **Caregiver Identification:** Primary caregiver or responsible family member must be identified in the electronic medical record and must participate in the discharge briefing unless the patient possesses documented decision-making capacity and explicitly declines.

## 3. Mandatory Discharge Packet Components
The finalized discharge packet provided to the patient must contain:
1. **Clinical Summary:** Reason for hospitalization, key procedures performed, and principal discharge diagnoses in plain language (6th–8th grade reading level).
2. **Reconciled Medication List:** Complete list of active medications, dosages, routes, schedules, indications, newly added medications highlighted, and a clear list of **discontinued medications** with explicit warnings not to take them.
3. **Red Flag Warning Signs:** Condition-specific emergency symptoms requiring immediate return to the Emergency Department or call to 911.
4. **Follow-Up Schedule:** Outpatient appointments and pending diagnostic lab/imaging orders.
5. **Activity & Diet Restrictions:** Explicit weight lifting limits, driving restrictions, wound care, and dietary guidelines.

## 4. Discharge Against Medical Advice (AMA) Protocol
When a patient with decision-making capacity chooses to leave against clinical advice, the clinical team must:
* Complete the formal HVHS AMA Risk Counseling Form.
* Offer a standard reconciled discharge medication prescription and a harm-reduction follow-up appointment within 48 hours.
* Document decision-making capacity assessment in the progress note.

## 5. Escalation & Approvals
No inpatient may be physically discharged without signed authorization from the attending physician of record and formal nurse-to-patient discharge instruction sign-off.
"""
    },
    {
        "id": "POL-FALL-002",
        "title": "Hospital-Wide Inpatient Fall Risk Assessment & Post-Discharge Mobility Safety Policy",
        "category": "Patient Safety & Nursing",
        "citation_key": "HVHS-FALL-2024.3",
        "file_name": "POL-FALL-002_fall_risk_and_mobility_safety.md",
        "summary": "Morse Fall Scale assessment protocol, post-discharge fall prevention counseling, assistive device prescriptions, and home environmental risk reduction.",
        "keywords": ["fall risk", "Morse scale", "assistive device", "mobility", "physical therapy", "home safety", "walker"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-FALL-002  
**Title:** Hospital-Wide Inpatient Fall Risk Assessment & Post-Discharge Mobility Safety  
**Effective Date:** November 1, 2024 | **Next Review:** November 1, 2026 | **Version:** 3.1  
**Department:** Patient Safety, Nursing Services, Physical Therapy & Rehabilitation  
**Citation Reference:** [HVHS-FALL-2024.3 §4.1]

---

## 1. Purpose
To minimize accidental falls and fall-related injuries during inpatient admission and throughout the immediate 30-day post-acute recovery period through universal screening, risk stratification, targeted mobility interventions, and home safety counseling.

## 2. Inpatient Morse Fall Scale (MFS) Stratification
All adult inpatients must undergo MFS assessment upon admission, at shift change (every 12 hours), after any medication change involving sedatives or psychotropics, and within 4 hours prior to discharge.

| MFS Score Range | Risk Level | Inpatient Interventions | Discharge Requirements |
| :--- | :--- | :--- | :--- |
| **0 – 24** | Low Risk | Standard bed safety, call light in reach, non-skid footwear. | Standard home safety mobility sheet. |
| **25 – 50** | Moderate Risk | Yellow alert armband, gait belt assist, toilet schedule. | PT evaluation for assistive device (cane/walker); review home lighting/rugs. |
| **≥ 51** | High Risk | Bed alarm active, 1:1 assist during transfers, PT consult. | Mandatory Physical Therapy discharge clearance; confirmed home assistive device; Home Health PT order. |

## 3. High-Risk Medication Fall Precautions
When a patient is prescribed one or more fall-potentiating medications (sedative-hypnotics, benzodiazepines, antipsychotics, loop diuretics, vasodilators, or opioids):
* The discharge packet must include explicit warnings regarding orthostatic hypotension and balance impairment.
* Patients must be instructed to pause for 30–60 seconds in a seated position on the bed edge before standing.
* Loop diuretics (e.g., Furosemide, Torsemide) should be scheduled for morning administration rather than evening to avoid nocturnal ambulation in the dark.

## 4. Post-Discharge Assistive Device Coordination
1. **Device Verification:** Prior to hospital discharge, the physical therapist or occupational therapist must verify that the patient or caregiver possesses the prescribed mobility aid (standard walker, wheeled rolling walker, quad cane, or wheelchair).
2. **Fitting & Teach-Back:** The patient must demonstrate safe ambulation and transfer technique using the specific device prior to discharge order execution.
3. **Home Environment Checklist:** The care coordinator must provide the HVHS Home Hazard Checklist (removal of loose throw rugs, shower grab bar placement, unobstructed pathways, nightlights in hallways and bathrooms).

## 5. Reporting & Post-Fall Protocol
Any patient fall occurring during hospitalization requires immediate physician physical evaluation, neurological assessment, root cause analysis within 24 hours, and incident documentation in the Safety Event Reporting System.
"""
    },
    {
        "id": "POL-MEDREC-003",
        "title": "Transition of Care Medication Reconciliation & High-Alert Drug Protocol",
        "category": "Pharmacy & Medication Safety",
        "citation_key": "HVHS-MEDREC-2025.2",
        "file_name": "POL-MEDREC-003_medication_reconciliation.md",
        "summary": "Three-stage medication reconciliation process, resolution of conflicting therapies, allergy cross-reactivity screening, and high-alert drug counseling.",
        "keywords": ["medication reconciliation", "medrec", "drug interaction", "allergy cross-reactivity", "duplicate therapy", "pharmacist review", "high alert"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-MEDREC-003  
**Title:** Inpatient & Transition of Care Medication Reconciliation Protocol  
**Effective Date:** February 1, 2025 | **Next Review:** February 1, 2026 | **Version:** 5.0  
**Department:** Pharmacy Services, Medical Staff Executive Committee, Nursing  
**Citation Reference:** [HVHS-MEDREC-2025.2 §2.4]

---

## 1. Policy Mandate
Unintended medication discrepancies at hospital discharge are a leading cause of adverse drug events and 30-day readmissions. A complete, pharmacist-verified medication reconciliation must be executed for 100% of admitted patients at three designated transitions:
1. **Admission:** Best Possible Medication History (BPMH) recorded within 12 hours.
2. **Internal Transfer:** Transfer between ICU, telemetry, step-down, and medical-surgical units.
3. **Discharge:** Final discharge medication reconciliation comparing pre-admission regimens against acute inpatient orders.

## 2. Discharge Medication Reconciliation Workflow
Prior to generating the patient's discharge instructions, the discharging clinician and clinical pharmacist must perform the following four-step verification:

### Step 1: Duplicate Therapy & Conflict Screening
* **Identification:** Screen for unintended therapeutic duplication (e.g., patient taking two distinct ACE inhibitors such as Lisinopril 10mg and Lisinopril 20mg concurrently, or concurrent Apixaban and Warfarin).
* **Resolution:** Every duplicate or conflicting order must be formally discontinued or consolidated into a single active prescription with an explicit dosage and frequency.

### Step 2: Medication Allergy & Cross-Reactivity Intercepts
* **Mandatory Rule:** Inpatient prescriber must verify documented allergies in the EHR prior to signing discharge prescriptions.
* **Beta-Lactam Cross-Reactivity:** For patients with severe Type I Penicillin allergy (anaphylaxis, angioedema, respiratory distress), penicillins, ampicillin, amoxicillin, and first-generation cephalosporins are strictly contraindicated unless desensitization is conducted in an ICU setting.
* **System Action:** If an active prescription conflicts with a documented allergy, the electronic order will trigger a hard-stop block requiring pharmacy override or prescription change.

### Step 3: Discontinued Medications & Clear Deprescribing Instructions
* The discharge paperwork must maintain a dedicated section titled **"Medications You Must STOP Taking"**.
* Every discontinued medication must list the drug name, the exact date of cessation, and a brief plain-language clinical rationale (e.g., *"Metformin stopped on 11/27 due to kidney function changes; do not take bottles remaining at home"*).

### Step 4: High-Alert Medication Counseling
For patients discharged on high-alert medications (oral anticoagulants, insulins, high-dose opioids, injectable biologics, or antiarrhythmics), a clinical pharmacist or registered nurse must conduct face-to-face teach-back education:
* Demonstration of proper administration and dose measurement.
* Specific recognition of adverse drug reactions and toxicity symptoms.
* Scheduled laboratory monitoring (e.g., INR for Warfarin within 48–72 hours).

## 3. Post-Discharge Pharmacy Verification
For high-risk patients (≥ 8 active discharge medications or LACE score ≥ 10), the hospital pharmacy transitions-of-care team will conduct a telephonic medication check-in call within 48 to 72 hours of discharge.
"""
    },
    {
        "id": "CLIN-DIAB-004",
        "title": "Clinical Practice Guidance: Inpatient to Outpatient Glycemic Management & Diabetes Follow-Up",
        "category": "Endocrinology & Clinical Guidelines",
        "citation_key": "HVHS-DIAB-2024.4",
        "file_name": "CLIN-DIAB-004_diabetes_glycemic_management.md",
        "summary": "Evidence-based clinical guidelines for transitioning diabetic patients from inpatient insulin infusions to outpatient oral and subcutaneous regimens, hypoglycemia education, and renal dosing.",
        "keywords": ["diabetes", "insulin", "hypoglycemia", "metformin", "eGFR", "glucose monitoring", "endocrinology"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** CLIN-DIAB-004  
**Title:** Inpatient to Outpatient Glycemic Management & Diabetes Follow-Up Guidance  
**Effective Date:** October 15, 2024 | **Next Review:** October 15, 2026 | **Version:** 3.0  
**Department:** Division of Endocrinology, Department of Medicine, Diabetes Education  
**Citation Reference:** [HVHS-DIAB-2024.4 §5.3]

---

## 1. Clinical Overview & Scope
This guidance applies to all hospitalized adult patients with Type 1 Diabetes Mellitus, Type 2 Diabetes Mellitus, or secondary steroid-induced hyperglycemia. The goal is safe transition from acute hospital insulin management to stable home therapy without precipitating severe hypoglycemia (blood glucose < 70 mg/dL) or hyperglycemic crises (DKA / HHS).

## 2. Discharge Regimen Selection Guidelines

### 2.1 Metformin Resumption & Renal Thresholds
Metformin remains first-line oral therapy for Type 2 Diabetes, but is contraindicated in progressive renal impairment due to the risk of lactic acidosis:
* **eGFR ≥ 45 mL/min/1.73m²:** Full dosage permitted (up to 2000 mg/day).
* **eGFR 30 – 44 mL/min/1.73m²:** Maximum dose 1000 mg/day; monitor eGFR quarterly.
* **eGFR < 30 mL/min/1.73m²:** **Strictly contraindicated.** Discontinue Metformin immediately and transition to insulin or a renal-safe DPP-4 inhibitor.

### 2.2 SGLT2 Inhibitor Safety (Empagliflozin, Dapagliflozin)
* Must be held for at least 3 days prior to elective surgery and withheld during acute sepsis or hypovolemic shock to prevent euglycemic diabetic ketoacidosis (euDKA).
* May be resumed at discharge only if hemodynamically stable, eating regular meals, and eGFR ≥ 20–25 mL/min/1.73m².

### 2.3 Insulin Dosing at Discharge
* If inpatient glycemic control was adequate on basal-bolus therapy, calculate total daily dose (TDD) and reduce discharge basal insulin by **20% to 25%** to mitigate hypoglycemia risk as acute illness stress resolves and oral caloric intake normalizes at home.
* Provide written insulin titration instructions with clear morning and bedtime schedules.

## 3. Hypoglycemia Rule of 15 Education
Every patient discharged on insulin or sulfonylureas (Glipizide, Glimepiride) must be educated on the **"Rule of 15"**:
1. If blood sugar < 70 mg/dL or experiencing shakiness, sweating, dizziness, or tachycardia:
2. Consume **15 grams of fast-acting carbohydrate** (4 oz fruit juice, 1/2 can regular soda, 4 glucose tablets).
3. Wait **15 minutes** and recheck fingerstick glucose.
4. If still < 70 mg/dL, repeat with another 15 grams of carbohydrate.
5. If blood sugar fails to recover after two cycles or patient becomes unresponsive, call 911 and administer emergency glucagon if prescribed.

## 4. Required Outpatient Follow-Up Schedule
* **New Insulin Users or Recent Acute Hyperglycemia:** Outpatient visit with Endocrinology or Primary Care Provider within **7 calendar days**.
* **Stable Oral Regimen:** Routine follow-up within **14 to 30 days**.
* **Certified Diabetes Care and Education Specialist (CDCES):** Referral ordered at discharge for glucometer training, dietary counseling, and sharps disposal instructions.
"""
    },
    {
        "id": "CLIN-CARD-005",
        "title": "Clinical Practice Guidance: Acute Decompensated Heart Failure & Post-Infarction Follow-Up Care",
        "category": "Cardiology & Clinical Guidelines",
        "citation_key": "HVHS-CARD-2025.1",
        "file_name": "CLIN-CARD-005_heart_failure_cardiac_followup.md",
        "summary": "Mandatory heart failure discharge bundle, guideline-directed medical therapy (GDMT), daily dry-weight monitoring instructions, sodium and fluid restrictions, and 7-day cardiology follow-up.",
        "keywords": ["heart failure", "cardiac follow-up", "GDMT", "daily weights", "fluid restriction", "NT-proBNP", "ejection fraction"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** CLIN-CARD-005  
**Title:** Acute Decompensated Heart Failure & Post-Infarction Follow-Up Guidance  
**Effective Date:** January 1, 2025 | **Next Review:** January 1, 2026 | **Version:** 4.0  
**Department:** Heart & Vascular Institute, Cardiology, Inpatient Care Management  
**Citation Reference:** [HVHS-CARD-2025.1 §6.2]

---

## 1. Clinical Overview
Heart failure represents the single highest 30-day readmission diagnosis across acute care facilities. All patients admitted for Acute Decompensated Heart Failure (ADHF) or acute myocardial infarction (AMI) must receive standardized Guideline-Directed Medical Therapy (GDMT) and complete the Hope Valley Heart Failure Discharge Bundle prior to departure.

## 2. Heart Failure Discharge Bundle Components

### 2.1 GDMT Optimization Prior to Discharge
Patients with Heart Failure with Reduced Ejection Fraction (HFrEF, LVEF ≤ 40%) must be initiated on or titrated toward target doses of the **"Four Pillars"** of GDMT, unless documented contraindications exist:
1. **ARNI / ACEi / ARB:** Sacubitril/Valsartan preferred; if transitioning from an ACEi (e.g. Lisinopril), mandatory **36-hour washout period** to avoid angioedema.
2. **Evidence-Based Beta-Blocker:** Carvedilol, Metoprolol Succinate, or Bisoprolol (initiated once euvolemic).
3. **Mineralocorticoid Receptor Antagonist (MRA):** Spironolactone or Eplerenone (verify serum potassium < 5.0 mEq/L and eGFR > 30 mL/min).
4. **SGLT2 Inhibitor:** Dapagliflozin 10 mg daily or Empagliflozin 10 mg daily.

### 2.2 Patient Self-Monitoring & Daily Weights
The patient packet must specify the **Daily Weight Protocol**:
* Weigh every morning immediately after waking and first urination, prior to breakfast, wearing identical clothing on a digital scale.
* Record weights in the Hope Valley HF Daily Log.
* **Red Flag Threshold:** Call the Heart Failure Clinic immediately if weight increases by **> 2 to 3 pounds in 24 hours** or **> 5 pounds in one week**, or if experiencing increased shortness of breath while lying flat (orthopnea) or worsening ankle edema.

### 2.3 Dietary Sodium & Fluid Restriction Rules
* **Sodium Restriction:** Strict dietary intake of **< 2,000 mg of sodium daily**. Instruct patient to avoid processed foods, canned soups, cured meats, and table salt.
* **Fluid Restriction:** Patients with persistent hyponatremia (serum Na < 130 mEq/L) or severe volume overload must adhere to **1,500 mL to 2,000 mL (1.5–2.0 liters) total fluid per day** from all sources.

## 3. Mandatory Outpatient Follow-Up Timeline
* **High-Risk Post-Discharge Window:** A confirmed face-to-face or virtual cardiology or specialized HF clinic appointment must be scheduled within **7 calendar days** of discharge.
* **Lab Monitoring:** Renal panel (BUN, Creatinine, eGFR) and electrolytes (Potassium) must be drawn within 7 to 10 days post-discharge following diuretic or GDMT dose adjustments.
* **Cardiac Rehabilitation Referral:** All eligible post-infarction and stable heart failure patients must receive an outpatient cardiac rehabilitation referral order prior to discharge.
"""
    },
    {
        "id": "POL-TRANS-006",
        "title": "Patient Transportation Assistance & Non-Emergency Medical Transport (NEMT) Policy",
        "category": "Social Work & Patient Logistics",
        "citation_key": "HVHS-TRANS-2024.2",
        "file_name": "POL-TRANS-006_transportation_assistance_nemt.md",
        "summary": "Identification of transportation-insecure patients, rideshare voucher authorization, wheelchair van scheduling, non-emergency medical transport (NEMT), and Medicaid transit coordination.",
        "keywords": ["transportation", "NEMT", "rideshare voucher", "wheelchair van", "Medicaid transportation", "social work", "barriers to care"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-TRANS-006  
**Title:** Patient Transportation Assistance & Non-Emergency Medical Transport Policy  
**Effective Date:** August 1, 2024 | **Next Review:** August 1, 2026 | **Version:** 2.2  
**Department:** Social Work, Case Management, Patient Logistics, Community Health  
**Citation Reference:** [HVHS-TRANS-2024.2 §3.1]

---

## 1. Purpose & Policy Statement
Lack of reliable transportation is a major social determinant of health directly correlating with missed follow-up appointments and preventable emergency room visits. Hope Valley Health System ensures that no medically cleared patient is retained in an acute bed solely due to lack of departure transit, and that vulnerable patients have confirmed transportation to post-discharge medical appointments.

## 2. Inpatient Transportation Screening
The bedside nurse or case manager must assess transportation status on admission using the standard intake questionnaire:
> *"Do you have reliable transportation home upon discharge, and will you have a way to travel to your scheduled doctor's appointments?"*

If the patient indicates transportation insecurity, an automated referral to Inpatient Social Work is triggered within the EHR.

## 3. Transportation Modality Eligibility & Ordering Protocols

### 3.1 Tier 1: Hope Valley Rideshare Transit Vouchers
* **Eligibility:** Ambulatory patients with cognitive capacity to navigate rideshare arrival who lack private vehicle access, family transport, or public transit fare.
* **Scope:** Direct one-way transit from hospital discharge lounge to verified home address or immediate post-acute pharmacy stop.
* **Authorization:** Approved by Hospital Social Worker, Charge Nurse, or Administrative Nursing Supervisor. Maximum radius: 35 miles.

### 3.2 Tier 2: Wheelchair Accessible Van (WAV) Service
* **Eligibility:** Patients unable to transfer safely into a standard passenger sedan, requiring non-folding wheelchair transport, or lacking caregiver physical assistance at destination.
* **Notice Window:** Dispatch must be requested via Case Management at least **4 hours in advance** of anticipated discharge time.

### 3.3 Tier 3: Stretcher Non-Emergency Medical Transport (NEMT)
* **Eligibility:** Bed-bound patients, patients unable to maintain a 45-degree seated posture for transit duration, or patients requiring continuous IV infusions during transit.
* **Requirements:** Physician order specifying medical necessity for stretcher transport; transfer summary packet and emergency medical escort as clinically indicated.

### 3.4 Tier 4: Medicaid & State Transportation Brokerage
* **Coordination:** For patients enrolled in Medicaid or Medicare Advantage with covered NEMT benefits, Case Management must coordinate with the state transportation broker at least **24 to 48 hours prior** to discharge to book return transit and future follow-up appointment trips.

## 4. Documentation & Accountability
All vouchers, dispatch confirmation numbers, driver arrival times, and passenger safety handoffs must be logged in the EHR Social Work Transportation Navigator note.
"""
    },
    {
        "id": "POL-LANG-007",
        "title": "Limited English Proficiency (LEP) & Medical Interpreter Services Standard Operating Procedure",
        "category": "Patient Rights & Language Access",
        "citation_key": "HVHS-LEP-2025.1",
        "file_name": "POL-LANG-007_interpreter_services_lep.md",
        "summary": "Mandatory provision of qualified medical interpretation for Limited English Proficiency and Deaf/Hard-of-Hearing patients, prohibition of family translators, and translated discharge documentation.",
        "keywords": ["interpreter", "LEP", "language access", "VRI", "medical translation", "Deaf", "ASL", "Title VI"],
        "content": """# Hope Valley Health System — Standard Operating Procedure

**Document ID:** POL-LANG-007  
**Title:** Limited English Proficiency (LEP) & Medical Interpreter Services SOP  
**Effective Date:** January 1, 2025 | **Next Review:** January 1, 2027 | **Version:** 4.1  
**Department:** Office of Diversity, Equity & Inclusion, Patient Experience, Nursing  
**Citation Reference:** [HVHS-LEP-2025.1 §1.8]

---

## 1. Regulatory Authority & Policy Mandate
In compliance with Title VI of the Civil Rights Act of 1964 and Section 1557 of the Affordable Care Act, Hope Valley Health System provides free, qualified medical language interpretation and translation services 24 hours a day, 7 days a week, to all patients and their authorized decision-makers who have Limited English Proficiency (LEP) or are Deaf / Hard-of-Hearing (DHH).

## 2. Strict Prohibition on Informal Interpreters
* **Family Members & Friends:** Clinical staff are **strictly prohibited** from utilizing family members, adult companions, or friends to interpret clinical assessments, surgical consents, medication counseling, or discharge instructions.
* **Minor Children:** Under **no circumstances** may a minor child (under age 18) be used to interpret medical information, except in life-threatening emergencies pending professional interpreter connection.
* **Bilingual Staff:** Only bilingual employees who have completed the certified HVHS Dual-Role Medical Interpreter Competency Exam may interpret medical encounters.

## 3. Interpreter Service Modalities

### 3.1 Video Remote Interpreting (VRI)
* Available on all mobile hospital tablets in over 40 spoken languages and American Sign Language (ASL).
* Preferred for detailed bedside discharge education, medication reconciliation review, and multi-disciplinary discussions.

### 3.2 Over-the-Phone Interpreting (OPI)
* Dedicated dual-handset phones available in all patient rooms providing immediate audio connection to over 200 languages.
* Utilized when VRI bandwidth is compromised or for brief operational updates.

### 3.3 On-Site In-Person Interpreters
* Prioritized for complex end-of-life family conferences, organ donation discussions, initial cancer diagnoses, and behavioral health holds.
* Booked through the Language Services Desk with minimum 24-hour advance notice when scheduled.

## 4. Discharge Packet Translation Requirements
1. **Plain-Language Summary:** Vital discharge instructions, medication schedules, and red flag warnings must be provided in the patient's preferred written language for the top 5 regional non-English languages (Spanish, Vietnamese, Arabic, Mandarin, Russian).
2. **Teach-Back Documentation:** The discharging nurse must document in the medical record:
   * The name and unique ID number of the certified medical interpreter.
   * The mode of interpretation used (VRI, OPI, or On-site).
   * Patient confirmation of understanding via interpreter-mediated teach-back.
"""
    },
    {
        "id": "POL-ANTICOAG-008",
        "title": "Anticoagulation Stewardship & Transition of Care Protocol",
        "category": "Pharmacy & Anticoagulation Safety",
        "citation_key": "HVHS-ANTICOAG-2024.3",
        "file_name": "POL-ANTICOAG-008_anticoagulation_stewardship.md",
        "summary": "Safe discharge management for Warfarin, DOACs, and LMWH bridging; laboratory monitoring; bleeding emergency red flags; and drug-drug interaction safeguards.",
        "keywords": ["anticoagulation", "warfarin", "DOAC", "apixaban", "rivaroxaban", "INR", "bleeding risk", "LMWH"],
        "content": """# Hope Valley Health System — Clinical Protocol

**Document ID:** POL-ANTICOAG-008  
**Title:** Anticoagulation Stewardship & Transition of Care Protocol  
**Effective Date:** September 1, 2024 | **Next Review:** September 1, 2026 | **Version:** 3.3  
**Department:** Anticoagulation Management Service, Department of Pharmacy, Hematology  
**Citation Reference:** [HVHS-ANTICOAG-2024.3 §4.2]

---

## 1. Clinical Scope
Anticoagulants are classified as High-Alert Medications associated with high rates of preventable emergency visits. This protocol governs the safe discharge planning for all inpatients prescribed oral direct anticoagulants (DOACs: Apixaban, Rivaroxaban, Dabigatran, Edoxaban), Vitamin K antagonists (Warfarin), or Low-Molecular-Weight Heparin (LMWH).

## 2. Pre-Discharge Anticoagulation Safety Checklist

### 2.1 Direct Oral Anticoagulants (DOACs)
* **Renal Function Check:** Mandatory serum creatinine and eGFR calculation within 24 hours of discharge.
  * *Apixaban:* Reduce to 2.5 mg BID if patient meets ≥ 2 of: Age ≥ 80, Body Weight ≤ 60 kg, Serum Creatinine ≥ 1.5 mg/dL.
  * *Rivaroxaban:* Reduce from 20 mg daily to 15 mg daily if CrCl is 15–50 mL/min; take strictly with evening meal.
* **Drug Interaction Screening:** Ensure patient is not prescribed concurrent strong dual P-gp and CYP3A4 inhibitors/inducers without hematology consultation.

### 2.2 Warfarin (Coumadin) Management
* **Target INR Verification:** Document therapeutic target range (typically 2.0–3.0; 2.5–3.5 for mechanical mitral valves).
* **Mandatory INR Lab Order:** A confirmed outpatient INR lab order must be scheduled within **48 to 72 hours** of discharge.
* **Anticoagulation Clinic Referral:** Direct referral to the HVHS Outpatient Anticoagulation Clinic sent prior to departure.

### 2.3 Strict Avoidance of Over-the-Counter NSAIDs & Antiplatelets
* Explicit written warning in patient instructions: **"DO NOT take Aspirin, Ibuprofen (Advil, Motrin), Naproxen (Aleve), or other NSAIDs"** unless explicitly co-prescribed by cardiology for acute coronary syndrome.
* Recommend Acetaminophen (Tylenol, maximum 2,000 mg/day) for mild analgesia.

## 3. Bleeding Warning Signs (Red Flags)
Instruct patient and caregiver to seek emergency medical care immediately for:
* Blood in urine (pink, red, or dark brown).
* Red or black tarry stools.
* Unusual bruising, persistent nosebleeds (> 15 minutes), or coughing up blood.
* Sudden severe headache, dizziness, or loss of balance following any minor head trauma.
"""
    },
    {
        "id": "POL-NEPH-009",
        "title": "Chronic Kidney Disease (CKD) Transition of Care & Medication Safety Protocol",
        "category": "Nephrology & Medication Safety",
        "citation_key": "HVHS-NEPH-2024.1",
        "file_name": "POL-NEPH-009_ckd_renal_medication_safety.md",
        "summary": "Renal dosing guidelines for discharge medications, nephrotoxic drug avoidance, dietary phosphorus and potassium management, and nephrology outpatient coordination.",
        "keywords": ["CKD", "renal dosing", "nephrology", "eGFR", "creatinine", "NSAID avoidance", "hyperkalemia"],
        "content": """# Hope Valley Health System — Clinical Protocol

**Document ID:** POL-NEPH-009  
**Title:** Chronic Kidney Disease Transition of Care & Renally Cleared Medication Safety  
**Effective Date:** July 1, 2024 | **Next Review:** July 1, 2026 | **Version:** 2.1  
**Department:** Division of Nephrology, Department of Pharmacy, Internal Medicine  
**Citation Reference:** [HVHS-NEPH-2024.1 §2.3]

---

## 1. Purpose & Clinical Mandate
To prevent acute-on-chronic kidney injury and drug toxicity in patients with compromised renal function (CKD Stages 3–5, eGFR < 60 mL/min/1.73m²) upon transition from inpatient hospital care to the home setting.

## 2. Mandatory Renally Cleared Medication Adjustments
Before signing discharge orders, the prescriber and pharmacist must calculate CrCl using the Cockcroft-Gault equation based on current stable serum creatinine:

| Medication Class | eGFR / CrCl Threshold | Mandatory Clinical Action |
| :--- | :--- | :--- |
| **Metformin** | eGFR < 30 mL/min | **Discontinue immediately.** Do not discharge on Metformin. |
| **NSAIDs (Ibuprofen, Naproxen, Ketorolac)** | eGFR < 60 mL/min | **Strict contraindication.** Remove from active medications. |
| **ACEi / ARB (Lisinopril, Losartan)** | Serum K > 5.2 mEq/L or eGFR decline > 30% | Hold or dose reduce; recheck electrolytes in 7 days. |
| **Direct Oral Anticoagulants (DOACs)** | CrCl < 50 mL/min | Adjust dosage per renal package insert; avoid Dabigatran if CrCl < 30. |
| **Gabapentin / Pregabalin** | eGFR < 60 mL/min | Reduce frequency and dosage to prevent severe neurotoxicity/sedation. |

## 3. Dietary Electrolyte & Fluid Recommendations
* **Potassium Restriction:** For patients with CKD Stage 4–5 or baseline potassium > 5.0 mEq/L, instruct on low-potassium diet (< 2,000–3,000 mg/day). Avoid high-potassium foods (bananas, oranges, potatoes, tomatoes, salt substitutes).
* **Phosphorus Restriction:** Limit dairy, dark colas, processed convenience foods, and fast foods. Prescribe phosphate binders if indicated to be taken with meals.

## 4. Nephrology Follow-Up Timelines
* **CKD Stage 4–5 (eGFR < 30 mL/min) or Acute Kidney Injury Recovery:** Outpatient Nephrology appointment within **7 to 14 calendar days**.
* **CKD Stage 3 (eGFR 30–59 mL/min):** Primary care or nephrology follow-up within **30 calendar days** with repeat BMP.
"""
    },
    {
        "id": "CLIN-COPD-010",
        "title": "Chronic Obstructive Pulmonary Disease (COPD) Discharge Bundle & Inhaler Teaching",
        "category": "Pulmonology & Respiratory Care",
        "citation_key": "HVHS-COPD-2025.1",
        "file_name": "CLIN-COPD-010_copd_discharge_bundle.md",
        "summary": "COPD acute exacerbation discharge protocol, inhaler teach-back verification, oral corticosteroid tapers, home oxygen qualification criteria, and pulmonary rehabilitation referral.",
        "keywords": ["COPD", "inhaler technique", "home oxygen", "steroid taper", "pulmonology", "smoking cessation", "SpO2"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** CLIN-COPD-010  
**Title:** COPD Discharge Bundle & Inhaler Teaching Protocol  
**Effective Date:** February 15, 2025 | **Next Review:** February 15, 2026 | **Version:** 3.2  
**Department:** Division of Pulmonary Medicine, Respiratory Care Services, Nursing  
**Citation Reference:** [HVHS-COPD-2025.1 §5.1]

---

## 1. Overview & Clinical Scope
Acute exacerbation of COPD (AECOPD) carries significant 30-day readmission and mortality rates. This bundle must be executed for all patients admitted with an acute exacerbation prior to discharge.

## 2. Inhaler Delivery & Teach-Back Verification
Improper inhaler technique is documented in up to 70% of COPD hospital readmissions.
* **Demonstration Requirement:** A licensed respiratory therapist or trained nurse must observe the patient perform successful self-administration of every prescribed discharge inhaler (MDI with spacer, DPI, or SMI) using the teach-back method.
* **Spacers / Holding Chambers:** All metered-dose inhalers (MDIs) must be prescribed with an approved valved holding chamber spacer.

## 3. Medication Stewardship Post-Exacerbation
* **Oral Corticosteroids:** Standard duration is **5 days total** (Prednisone 40 mg daily). Prolonged tapering schedules (> 14 days) are discouraged unless documented adrenal insufficiency or persistent severe bronchospasm exists.
* **Antibiotics:** Inpatients treated for purulent sputum or increased volume must complete a 5-day course of targeted oral antibiotics (Azithromycin, Doxycycline, or Cefdinir).

## 4. Home Oxygen Qualification Standards
Prior to discharge, patients requiring supplemental oxygen must undergo formal arterial blood gas (ABG) or continuous pulse oximetry resting qualification:
* **Group I Criteria:** Resting arterial PO2 ≤ 55 mmHg or room-air SpO2 ≤ 88%.
* **Delivery Confirmation:** Durable Medical Equipment (DME) oxygen concentrator and portable tanks must be delivered and verified at the patient's residence prior to hospital discharge.

## 5. Follow-Up & Action Plan
* **COPD Action Plan:** Every patient receives a laminated Green-Yellow-Red COPD Zone Action Plan.
* **Outpatient Visit:** Pulmonology or Primary Care appointment within **14 calendar days**.
* **Pulmonary Rehabilitation:** Order placed for outpatient pulmonary rehabilitation starting 4 weeks post-discharge.
"""
    },
    {
        "id": "CLIN-STROKE-011",
        "title": "Acute Ischemic Stroke & TIA Discharge Care Pathway",
        "category": "Neurology & Stroke Center",
        "citation_key": "HVHS-STROKE-2024.4",
        "file_name": "CLIN-STROKE-011_stroke_tia_discharge_pathway.md",
        "summary": "Secondary stroke prevention bundle, antiplatelet and anticoagulant strategies, dysphagia and aspiration precautions, blood pressure control targets, and FAST symptom education.",
        "keywords": ["stroke", "TIA", "neurology", "dysphagia", "antiplatelet", "statin", "FAST", "speech therapy"],
        "content": """# Hope Valley Health System — Clinical Pathway

**Document ID:** CLIN-STROKE-011  
**Title:** Acute Ischemic Stroke & TIA Discharge Care Pathway  
**Effective Date:** December 1, 2024 | **Next Review:** December 1, 2026 | **Version:** 4.2  
**Department:** Comprehensive Stroke Center, Department of Neurology, Rehabilitation  
**Citation Reference:** [HVHS-STROKE-2024.4 §3.5]

---

## 1. Purpose & Comprehensive Stroke Center Standards
To ensure comprehensive secondary prevention, aspiration safety, and outpatient functional rehabilitation for patients discharged following an acute ischemic stroke or transient ischemic attack (TIA).

## 2. Secondary Prevention Pharmacotherapy Bundle
Prior to discharge, the following secondary prevention therapies must be prescribed unless clinically contraindicated:
1. **Antiplatelet Therapy:**
   * Non-cardioembolic stroke: Aspirin 81 mg daily, Clopidogrel 75 mg daily, or Aspirin/Extended-Release Dipyridamole.
   * High-risk TIA (ABCD2 ≥ 4) or minor stroke (NIHSS ≤ 3): Dual Antiplatelet Therapy (DAPT) with Aspirin 81 mg + Clopidogrel 75 mg for **21 days**, followed by single antiplatelet monotherapy.
2. **High-Intensity Statin:** Atorvastatin 80 mg daily (or 40 mg if intolerant) or Rosuvastatin 40 mg daily, regardless of baseline LDL, with target LDL < 70 mg/dL.
3. **Blood Pressure Targets:** Maintain long-term target BP < 130/80 mmHg; initiate antihypertensive therapy prior to discharge once beyond the acute 48-hour permissive hypertension window.

## 3. Dysphagia & Swallowing Safety Precautions
* **Formal Swallow Evaluation:** No patient may be discharged without documentation of a passing nurse swallow screen or formal Speech-Language Pathologist (SLP) evaluation.
* **Diet Consistency:** Prescribe exact diet texture (e.g., Pureed, Mechanical Soft, Regular) and liquid thickness (e.g., Thin, Nectar-thick, Honey-thick) in discharge instructions.
* **Aspiration Precautions:** Patient must sit upright at 90 degrees during all meals and remain upright for at least 30 minutes following ingestion.

## 4. Patient & Family Stroke Education (FAST Signs)
Discharge documentation must include the **B.E. F.A.S.T.** warning signs:
* **B**alance loss | **E**yes / vision changes | **F**ace drooping | **A**rm weakness | **S**peech difficulty | **T**ime to call 911 immediately.
* Driving restriction: Mandatory non-driving period of at least 30 days pending neurology or state DMV medical clearance.
"""
    },
    {
        "id": "POL-SURG-012",
        "title": "Post-Operative Wound Care & Surgical Site Infection Prevention Guidance",
        "category": "Surgical Services & Infection Control",
        "citation_key": "HVHS-SURG-2025.1",
        "file_name": "POL-SURG-012_postop_wound_care_ssi.md",
        "summary": "Post-operative incision management, showering vs immersion guidelines, drain care documentation, surgical site infection (SSI) warning signs, and lifting restrictions.",
        "keywords": ["post-operative", "wound care", "surgical site infection", "SSI", "incisional care", "staples", "sutures"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** POL-SURG-012  
**Title:** Post-Operative Wound Care & Surgical Site Infection Prevention Guidance  
**Effective Date:** February 1, 2025 | **Next Review:** February 1, 2027 | **Version:** 3.0  
**Department:** Department of Surgery, Infection Prevention & Control, Outpatient Clinics  
**Citation Reference:** [HVHS-SURG-2025.1 §4.4]

---

## 1. Overview
Surgical site infections (SSIs) represent a major preventable post-acute complication. This guideline standardizes patient-facing incisional care instructions, hygiene protocols, and early infection detection across all surgical specialties.

## 2. Incision Care & Hygiene Rules
* **First 48 Hours:** Keep surgical dressing clean, dry, and intact as placed in the operating room. Do not remove or change unless active bleeding or strike-through occurs.
* **Showering Instructions:**
  * Patients may shower after 48 hours post-op if incisions are closed with subcuticular sutures and surgical glue (Dermabond), unless contraindicated by the surgeon.
  * Allow warm water and mild unscented soap to run gently over the incision; do not scrub or rub vigorously.
  * Pat dry gently with a fresh clean towel.
* **Water Submersion Prohibition:** Strict prohibition against taking tub baths, swimming in pools, soaking in hot tubs, or ocean swimming for at least **4 weeks** post-surgery or until full re-epithelialization is confirmed.

## 3. Surgical Drains (Jackson-Pratt, Hemovac)
If a patient is discharged with closed-suction surgical drains:
* Provide written drain log sheet and teach caregiver how to strip tubing, empty bulb, measure drainage in cc/mL, and re-establish negative pressure suction.
* Instruct patient to call clinic if drainage changes from serosanguinous to cloudy/purulent or exceeds 100 mL in 8 hours.

## 4. Surgical Site Infection (SSI) Warning Signs
Instruct patients to contact the surgical clinic immediately or proceed to the Emergency Department for:
* Spreading erythema extending > 1 cm beyond incision margins.
* Purulent (thick yellow/green) drainage or foul odor from wound.
* Oral temperature ≥ 100.4°F (38.0°C) or severe shaking chills.
* Acute worsening pain not controlled by prescribed analgesics.
* Incisional dehiscence or opening of wound edges.

## 5. Physical Activity & Lifting Limits
Standard post-laparotomy and hernia restriction: **Do not lift any object weighing over 10 pounds (4.5 kg)** for 4 to 6 weeks.
"""
    },
    {
        "id": "POL-WOUND-013",
        "title": "Pressure Injury Prevention & Complex Wound Care Management Protocol",
        "category": "Wound Ostomy Continence & Nursing",
        "citation_key": "HVHS-WOUND-2024.2",
        "file_name": "POL-WOUND-013_pressure_injury_complex_wound.md",
        "summary": "Stage II-IV pressure injury care, negative pressure wound therapy (wound VAC) transition to home health, barrier creams, offloading equipment, and nutritional support.",
        "keywords": ["pressure injury", "wound VAC", "wound ostomy", "WOCN", "home health nursing", "offloading", "collagen"],
        "content": """# Hope Valley Health System — Clinical Protocol

**Document ID:** POL-WOUND-013  
**Title:** Pressure Injury Prevention & Complex Wound Care Management Protocol  
**Effective Date:** June 1, 2024 | **Next Review:** June 1, 2026 | **Version:** 2.4  
**Department:** Wound Ostomy Continence Nursing (WOCN), Department of Rehabilitation  
**Citation Reference:** [HVHS-WOUND-2024.2 §3.1]

---

## 1. Clinical Scope
Applies to all patients with Stage II, III, IV, unstageable, or deep-tissue pressure injuries, as well as complex dehisced surgical wounds requiring advanced dressing changes, enzymatic debridement, or negative pressure wound therapy.

## 2. Inpatient to Home Care Transition Requirements
Prior to hospital departure, all patients with complex wounds must have:
1. **WOCN Consultation:** Formal evaluation and staging documented in the health record within 24 hours of planned discharge.
2. **Specific Dressing Orders:** Explicit orders detailing primary contact layer, secondary absorbent dressing, frequency of changes, and periwound skin barrier application. Generic orders like *"wound care daily"* are prohibited.
3. **Home Health Nursing Referral:** Signed physician order for home health registered nurse visits 2 to 3 times weekly for wound assessment and dressing changes.
4. **Supply Provision:** Direct dispensing of a 72-hour emergency dressing supply provided directly to the patient at discharge.

## 3. Negative Pressure Wound Therapy (NPWT / Wound VAC)
* **Equipment Transition:** Coordination with outpatient DME vendor at least **48 hours in advance** to ensure VAC unit, canisters, and foam dressing kits are delivered to home on day of discharge.
* **Emergency Protocol:** If the wound VAC unit loses seal or loses power for > 2 hours, instruct patient/caregiver to remove the VAC dressing, pack the wound with sterile saline-moistened gauze, cover with dry dressing, and contact home health or WOCN clinic immediately.

## 4. Offloading & Nutritional Support
* **Offloading Devices:** Pressure-relieving mattress overlay or specialized foam wheelchair cushion ordered for home use.
* **Nutritional Prescription:** High-protein oral nutrition supplements (providing 1.25–1.5 g protein/kg body weight daily) and multivitamin with zinc and vitamin C to promote tissue granulation.
"""
    },
    {
        "id": "POL-PAIN-014",
        "title": "Post-Discharge Acute Pain Management & Opioid Stewardship Clinical Guideline",
        "category": "Pain Medicine & Pharmacy Stewardship",
        "citation_key": "HVHS-PAIN-2025.1",
        "file_name": "POL-PAIN-014_opioid_stewardship_acute_pain.md",
        "summary": "Multimodal non-opioid analgesia guidelines, short-acting opioid duration limits (3-5 days), mandatory Naloxone co-prescribing rules, safe storage, and medication disposal.",
        "keywords": ["pain management", "opioid stewardship", "naloxone", "acetaminophen", "controlled substances", "overdose prevention"],
        "content": """# Hope Valley Health System — Clinical Guideline

**Document ID:** POL-PAIN-014  
**Title:** Post-Discharge Acute Pain Management & Opioid Stewardship Guideline  
**Effective Date:** January 1, 2025 | **Next Review:** January 1, 2026 | **Version:** 4.1  
**Department:** Division of Pain Medicine, Department of Pharmacy, Department of Surgery  
**Citation Reference:** [HVHS-PAIN-2025.1 §2.7]

---

## 1. Administrative Mandate & Principles
Hope Valley Health System is committed to effective, compassionate acute pain management while preventing long-term opioid dependence, misuse, and fatal overdoses through rigorous multimodal analgesia and responsible prescribing limits.

## 2. Multimodal Analgesic Foundation (Non-Opioid First)
All patients with acute post-operative or musculoskeletal pain should receive scheduled non-opioid medications as baseline therapy unless contraindicated:
* **Acetaminophen (Tylenol):** 650 mg to 1,000 mg orally every 6 to 8 hours (maximum 3,000 mg/24 hours; max 2,000 mg/24 hours in hepatic impairment).
* **Topical Therapy:** Lidocaine 4% or 5% transdermal patches applied 12 hours on, 12 hours off for localized incisional or rib cage pain.
* **Non-Pharmacologic:** Cold cryotherapy packs applied 20 minutes on, 20 minutes off.

## 3. Opioid Prescribing Limits for Acute Discharge
When short-acting oral opioids (Oxycodone, Hydrocodone, Tramadol, Hydromorphone) are deemed medically necessary:
* **Duration Limit:** Maximum **3 to 5 days supply** (typically 12 to 20 tablets maximum) for acute surgical or medical pain.
* **PRN Dosing Only:** Opioids must never be scheduled around-the-clock for acute discharge; ordered strictly for breakthrough pain (e.g., *"1 tablet every 4 to 6 hours as needed for severe pain score ≥ 7"*).
* **State Prescription Drug Monitoring Program (PDMP):** Prescribers must check and document PDMP review prior to signing opioid discharge prescriptions.

## 4. Mandatory Naloxone (Narcan) Co-Prescribing Criteria
An intranasal Naloxone spray (4 mg) prescription must be co-prescribed whenever:
* Total daily opioid dose exceeds **50 Morphine Milligram Equivalents (MME)/day**.
* Concurrent prescription of benzodiazepine, muscle relaxant, or sedating psychotropic medication exists.
* Patient has documented history of substance use disorder, sleep apnea, COPD, or chronic renal failure.

## 5. Safe Storage & Disposal Instructions
* Instruct patients to keep opioids in a locked cabinet away from children and visitors.
* Provide Deterra drug deactivation pouch or instructions on local pharmacy drop-box return locations upon pain resolution.
"""
    },
    {
        "id": "POL-DURMED-015",
        "title": "Durable Medical Equipment (DME) Acquisition & Home Health Coordination Policy",
        "category": "Case Management & Care Coordination",
        "citation_key": "HVHS-DME-2024.3",
        "file_name": "POL-DURMED-015_dme_home_health_coordination.md",
        "summary": "Medical necessity documentation rules for DME (hospital beds, oxygen, CPAP, mobility aids), Medicare face-to-face evaluation standards, and home health agency handoffs.",
        "keywords": ["DME", "home health", "medical necessity", "hospital bed", "wheelchair", "case management", "face-to-face"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-DURMED-015  
**Title:** Durable Medical Equipment Acquisition & Home Health Coordination Policy  
**Effective Date:** September 15, 2024 | **Next Review:** September 15, 2026 | **Version:** 3.1  
**Department:** Case Management, Social Work, Outpatient Utilization Review  
**Citation Reference:** [HVHS-DME-2024.3 §1.5]

---

## 1. Purpose
To establish clear operating procedures for certifying medical necessity, ordering, and confirming delivery of Durable Medical Equipment (DME) and Home Health Care services prior to inpatient discharge.

## 2. Face-to-Face Evaluation & Physician Documentation
Under CMS regulations, DME items and home health services require documented face-to-face evaluation by the attending physician within the hospital admission:
* **Homebound Status Certification:** For home health nursing or physical therapy, the clinical progress note must clearly state why leaving home requires considerable and taxing effort (e.g., severe dyspnea on minimal exertion, cognitive deficits, dependence on wheelchair transfers).
* **DME Medical Necessity Documentation:** Generic statements (e.g., *"patient needs hospital bed"*) will cause claim rejection. Progress notes must document functional deficit:
  * *Hospital Bed:* Patient requires frequent head-of-bed elevation > 30 degrees to alleviate aspiration risk or heart failure orthopnea not achievable with standard pillows.
  * *Commodo / Shower Chair:* Patient is non-weight-bearing or unable to access standard home bathroom facilities.

## 3. DME Order Initiation Timelines
To prevent discharge delays, case managers must initiate DME requests according to the following minimum lead times:
* **Standard Mobility Aids (Canes, Walkers):** 4 to 8 hours prior to discharge.
* **Home Oxygen Therapy:** 12 to 24 hours prior to discharge (requires certified ABG or nocturnal oximetry report).
* **Semi-Electric Hospital Beds & Patient Lifts (Hoyer):** **24 to 48 hours prior to discharge**; caregiver must confirm clearance in the home residence.
* **Continuous Passive Motion (CPM) & Wound VACs:** 24 hours prior to discharge.

## 4. Delivery & Handoff Verification
A patient requiring critical DME (home oxygen, hospital bed, or suction) **cannot be physically discharged** until the DME vendor provides verbal or electronic confirmation that equipment has arrived at the residence and power/setup is verified.
"""
    },
    {
        "id": "POL-HIGHREADM-016",
        "title": "High-Risk Readmission Identification & 48-Hour Post-Discharge Outreach Protocol",
        "category": "Quality & Population Health",
        "citation_key": "HVHS-READM-2025.2",
        "file_name": "POL-HIGHREADM-016_high_risk_readmission_outreach.md",
        "summary": "Predictive readmission risk scoring (LACE+ score), mandatory transitions-of-care pharmacist outreach within 48-72 hours, home health first-visit rules, and urgent clinic access.",
        "keywords": ["readmission risk", "LACE score", "outreach", "transition of care", "telephonic check-in", "post-discharge follow-up"],
        "content": """# Hope Valley Health System — Quality Standard Operating Procedure

**Document ID:** POL-HIGHREADM-016  
**Title:** High-Risk Readmission Identification & 48-Hour Post-Discharge Outreach Protocol  
**Effective Date:** February 1, 2025 | **Next Review:** February 1, 2026 | **Version:** 4.0  
**Department:** Population Health, Care Coordination, Transitions of Care Pharmacy  
**Citation Reference:** [HVHS-READM-2025.2 §4.3]

---

## 1. Objectives & Overview
Reducing 30-day all-cause hospital readmissions is essential to patient outcomes and institutional quality metrics. This protocol outlines automated risk stratification, enhanced bedside transition bundles, and mandatory structured outreach calls within 48 to 72 hours of discharge.

## 2. Inpatient LACE+ Risk Stratification
The EHR automatically calculates a real-time **LACE+ Score** (Length of stay, Acuity of admission, Comorbidities, Emergency department visits in prior 6 months) for every admitted inpatient:

| LACE+ Score | Risk Category | Operational Intervention Requirements |
| :--- | :--- | :--- |
| **< 28** | Low Risk | Standard discharge instructions, primary care follow-up within 14–30 days. |
| **28 – 54** | Moderate Risk | Nurse transitions call within 5 days; follow-up appointment within 7–14 days. |
| **≥ 55** | **High Risk** | **Mandatory High-Risk Bundle:** Pharmacist med reconciliation at bedside, home health start of care within 24–48 hours, telephonic outreach within 48–72 hours, 7-day provider visit. |

## 3. High-Risk Bundle Execution Protocol

### 3.1 Bedside Discharge Medication Delivery ("Meds-to-Beds")
For high-risk patients, all discharge medications must be physically delivered to the bedside by the outpatient pharmacy prior to departure to ensure zero unfilled prescriptions.

### 3.2 48–72 Hour Post-Discharge Outreach Call
A dedicated Transitions-of-Care Registered Nurse or Clinical Pharmacist must conduct a structured telephonic check-in within **48 to 72 hours** covering:
1. Confirmation that all discharge medications were picked up and are being taken as prescribed.
2. Verification of understanding regarding discontinued pre-admission medications.
3. Review of condition-specific red flag symptoms (e.g. daily weights for heart failure, dyspnea, wound drainage).
4. Confirmation of scheduled outpatient appointment date, time, and transportation plan.

### 3.3 Urgent Clinic Escalation
If the outreach coordinator identifies medication gaps, clinical worsening, or missing home care visits, they must schedule the patient into an urgent same-day/next-day Transition Clinic slot or coordinate immediate home health triage.
"""
    },
    {
        "id": "POL-DIET-017",
        "title": "Clinical Nutrition & Post-Discharge Dietary Restrictions Management Protocol",
        "category": "Clinical Nutrition & Dietary Services",
        "citation_key": "HVHS-DIET-2024.1",
        "file_name": "POL-DIET-017_clinical_nutrition_dietary_restrictions.md",
        "summary": "Standardized discharge dietary guidance for cardiac, renal, diabetic, and dysphagia diets; hydration restrictions; and registered dietitian referral criteria.",
        "keywords": ["dietary restrictions", "cardiac diet", "renal diet", "carbohydrate consistent", "dietitian", "nutrition", "low sodium"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** POL-DIET-017  
**Title:** Clinical Nutrition & Post-Discharge Dietary Restrictions Management Protocol  
**Effective Date:** May 1, 2024 | **Next Review:** May 1, 2026 | **Version:** 2.2  
**Department:** Department of Clinical Nutrition, Dietary Services, Internal Medicine  
**Citation Reference:** [HVHS-DIET-2024.1 §3.2]

---

## 1. Clinical Scope & Policy Statement
Nutrition is a fundamental component of disease recovery and chronic illness stabilization. All hospital discharge instructions must clearly specify the patient's medically prescribed diet, fluid parameters, and food-drug interaction precautions.

## 2. Standardized Therapeutic Diet Definitions

### 2.1 Heart-Healthy / Low-Sodium Diet (Cardiac)
* **Sodium Ceiling:** Strictly **< 2,000 mg of sodium daily** (< 1,500 mg daily for refractory heart failure or severe cirrhosis).
* **Key Recommendations:** Avoid cured deli meats, canned broths, frozen prepared dinners, salted snacks, and condiments like soy sauce. Replace table salt with fresh herbs, garlic, and citrus.

### 2.2 Consistent-Carbohydrate Diet (Diabetic)
* **Goal:** Prevent post-prandial glycemic spikes and dangerous hypoglycemic troughs.
* **Carbohydrate Targets:** 45 to 60 grams of complex carbohydrates per meal for men; 30 to 45 grams per meal for women.
* **Key Recommendations:** Emphasize non-starchy vegetables, lean proteins, high-fiber legumes, and whole grains. Avoid sugar-sweetened beverages and concentrated fruit juices.

### 2.3 Renal Diet (CKD & End-Stage Renal Disease)
* **Sodium:** < 2,000 mg/day.
* **Potassium Restriction (if indicated):** 2,000 to 2,500 mg/day. Limit high-potassium produce (oranges, melons, avocados, spinach).
* **Phosphorus Restriction:** 800 to 1,000 mg/day. Limit cheese, organ meats, dark colas, and food products with added phosphate preservatives.

### 2.4 Dysphagia Texture-Modified Diets (IDDSI Framework)
* Prescribed strictly in accordance with Speech-Language Pathology recommendations:
  * *Foods:* Pureed (Level 4), Minced & Moist (Level 5), Soft & Bite-Sized (Level 6).
  * *Liquids:* Slightly Thick (Level 1), Mildly Thick / Nectar (Level 2), Moderately Thick / Honey (Level 3).

## 3. Registered Dietitian Nutritionist (RDN) Referral Triggers
Inpatients with BMI < 18.5, unexplained weight loss > 10% in 6 months, newly diagnosed diabetes, or Stage 4–5 CKD must receive an outpatient RDN referral order upon discharge.
"""
    },
    {
        "id": "POL-PSYCH-018",
        "title": "Behavioral Health & Post-Discharge Crisis Safety Planning Guidance",
        "category": "Behavioral Health & Psychiatry",
        "citation_key": "HVHS-PSYCH-2025.1",
        "file_name": "POL-PSYCH-018_behavioral_health_crisis_safety.md",
        "summary": "Discharge procedures for psychiatric admissions and medical patients with secondary mental health diagnoses; suicide risk screening (C-SSRS); collaborative safety plans; and crisis resources.",
        "keywords": ["behavioral health", "safety plan", "crisis hotline", "988", "C-SSRS", "suicide risk", "psychiatry"],
        "content": """# Hope Valley Health System — Clinical Guidance Document

**Document ID:** POL-PSYCH-018  
**Title:** Behavioral Health & Post-Discharge Crisis Safety Planning Guidance  
**Effective Date:** January 15, 2025 | **Next Review:** January 15, 2026 | **Version:** 3.1  
**Department:** Department of Psychiatry, Behavioral Health Services, Social Work  
**Citation Reference:** [HVHS-PSYCH-2025.1 §5.2]

---

## 1. Overview & Policy Statement
Transition from an acute setting to the community is a critical period of elevated vulnerability for patients with primary psychiatric disorders or co-occurring medical and behavioral health conditions. This policy mandates standardized suicide risk screening, collaborative safety planning, lethal means counseling, and confirmed outpatient behavioral health appointments prior to discharge.

## 2. Universal Pre-Discharge Suicide Risk Screening
* **Screening Tool:** The Columbia-Suicide Severity Rating Scale (C-SSRS) Discharge Screener must be administered within **24 hours prior to discharge** for all patients with a primary behavioral health admission, substance use disorder, or documented depression screen.
* **Positive Screen Protocol:** If the patient screens positive for active suicidal ideation with method, intent, or plan (C-SSRS Level 4 or 5), discharge is placed on immediate hold pending formal psychiatric re-evaluation.

## 3. The Patient Safety Plan (Stanley-Brown Model)
Every patient identified with moderate or elevated behavioral health risk must collaborate with their social worker or clinician to co-create a personalized, written **Stanley-Brown Safety Plan** containing:
1. **Personal Warning Signs:** Triggers, thoughts, or moods signaling a developing crisis (e.g., sleeplessness, irritability, withdrawal).
2. **Internal Coping Strategies:** Calming activities done independently without contacting another person (e.g., breathing exercises, listening to music, walking).
3. **Social Contacts & Settings:** Healthy individuals and positive social settings providing natural distraction.
4. **Family & Friends for Assistance:** Designated supportive individuals who can be contacted during a crisis.
5. **Professional Contacts & Crisis Resources:**
   * **National Suicide & Crisis Lifeline:** **Call or text 988** (available 24/7/365, free and confidential).
   * **Crisis Text Line:** Text **HOME to 741741**.
   * **Hope Valley 24/7 Psychiatric Triage Hotline:** (555) 019-9000.
6. **Lethal Means Safety:** Documentation that family members or caregivers have secured all prescription medications, sharp objects, and locked firearms outside the home.

## 4. Outpatient Scheduling Standards
Under HVHS quality standards, high-risk behavioral health patients must have a confirmed outpatient psychotherapy or psychiatric appointment scheduled within **7 calendar days** of discharge.
"""
    },
    {
        "id": "POL-ADVDIR-019",
        "title": "Advance Directives, POLST, and Code Status Documentation Protocol",
        "category": "Ethics, Legal & Palliative Care",
        "citation_key": "HVHS-ETHICS-2024.2",
        "file_name": "POL-ADVDIR-019_advance_directives_code_status.md",
        "summary": "Hospital policy governing patient advance directives, healthcare proxy / surrogate designation, Physician Orders for Life-Sustaining Treatment (POLST), and discharge code status reconciliation.",
        "keywords": ["advance directives", "POLST", "code status", "DNR", "healthcare proxy", "palliative care", "medical ethics"],
        "content": """# Hope Valley Health System — Policy & Procedure Manual

**Document ID:** POL-ADVDIR-019  
**Title:** Advance Directives, POLST, and Code Status Documentation Protocol  
**Effective Date:** July 1, 2024 | **Next Review:** July 1, 2026 | **Version:** 2.3  
**Department:** Medical Ethics Committee, Office of General Counsel, Palliative Care  
**Citation Reference:** [HVHS-ETHICS-2024.2 §1.4]

---

## 1. Purpose & Autonomy Principle
In accordance with the Patient Self-Determination Act and state health law, Hope Valley Health System affirms the fundamental right of every patient to direct their healthcare decisions, designate a surrogate decision-maker, and delineate treatment limitations including cardiopulmonary resuscitation (CPR) and mechanical ventilation.

## 2. Inpatient Intake & Document Verification
Upon admission, all adult patients must be asked:
> *"Do you have an Advance Health Care Directive, Living Will, or Durable Power of Attorney for Healthcare?"*

* **Copy Retrieval:** If yes, the hospital team must request a physical or digital copy to be validated, scanned, and uploaded to the dedicated EHR "Advance Directives" tab within 24 hours.
* **Absence of Document:** If the patient does not possess an advance directive, informational brochures and state-approved statutory forms must be offered by Patient Navigation or Social Work.

## 3. Inpatient Code Status Definitions & Concordance
Code status must be explicitly confirmed with the patient or surrogate and documented by an attending physician order:
* **Full Code:** Resuscitation, chest compressions, electrical defibrillation, advanced airway intubation, and mechanical ventilation in cardiac/respiratory arrest.
* **DNR (Do Not Resuscitate):** In cardiac arrest, no CPR or defibrillation. All standard medical treatments, antibiotics, fluids, and symptom management continue while patient has a pulse.
* **DNI (Do Not Intubate):** In respiratory failure, non-invasive oxygen and medications are provided, but endotracheal intubation is withheld.
* **Comfort Measures Only (CMO):** Transition to palliative and end-of-life care focusing entirely on pain relief, dyspnea alleviation, and emotional support.

## 4. Discharge Reconciliation & Outpatient POLST Orders
* **Inpatient vs Outpatient Validity:** An inpatient DNR order expires automatically upon physical discharge from the acute hospital.
* **POLST / MOLST Completion:** If a patient with advanced chronic illness or frailty desires DNR status at home, the discharging physician must execute an official state **POLST form** (Physician Orders for Life-Sustaining Treatment), signed by the physician and patient/surrogate.
* **Hand-Off:** The bright yellow original POLST form must be handed to the patient/caregiver to be kept in a prominent home location (e.g., refrigerator door) where emergency medical service (EMS) personnel can inspect it.
"""
    },
    {
        "id": "POL-PEDS-020",
        "title": "Pediatric Inpatient Discharge Planning & Caregiver Instructions Protocol",
        "category": "Pediatrics & Family Medicine",
        "citation_key": "HVHS-PEDS-2025.1",
        "file_name": "POL-PEDS-020_pediatric_discharge_instructions.md",
        "summary": "Pediatric-specific discharge requirements, weight-based liquid medication measurement verification, oral dosing syringe instruction, caregiver teach-back, and primary pediatrician follow-up.",
        "keywords": ["pediatric", "weight based dosing", "oral syringe", "caregiver", "pediatrician follow-up", "liquid medication", "fever guidance"],
        "content": """# Hope Valley Health System — Clinical Protocol

**Document ID:** POL-PEDS-020  
**Title:** Pediatric Inpatient Discharge Planning & Caregiver Instructions Protocol  
**Effective Date:** February 1, 2025 | **Next Review:** February 1, 2027 | **Version:** 3.1  
**Department:** Department of Pediatrics, Pediatric Emergency Medicine, Pharmacy  
**Citation Reference:** [HVHS-PEDS-2025.1 §3.3]

---

## 1. Overview & Clinical Scope
Pediatric discharge instructions require specialized safeguards due to high risk for caregiver dosing errors with liquid medications, weight-based calculations, and age-specific vital sign thresholds. This protocol applies to all pediatric inpatients from birth through age 17.

## 2. Pediatric Medication Safety & Dispensing Rules

### 2.1 Weight-Based Liquid Medication Specifications
* **Metric Units Only:** All pediatric liquid medications must be prescribed and labeled exclusively in **milliliters (mL)**. Prescriptions stating teaspoons (tsp), tablespoons (tbsp), or ounces are strictly forbidden.
* **Oral Measuring Devices:** The hospital pharmacy must provide an appropriately calibrated oral dosing syringe (with clear mL gradation lines) and bottle adapter cap with every discharged liquid medication.
* **Caregiver Teach-Back:** The bedside nurse must observe the primary caregiver draw up the exact prescribed dose in the syringe and demonstrate correct administration prior to discharge.

### 2.2 Dual-Caregiver Anti-Duplication Safeguards
Instruct parents to establish a shared written log (or smartphone note) for all PRN antipyretics (Acetaminophen and Ibuprofen):
* Record time, drug, and dose of every administration.
* **Acetaminophen:** 10 to 15 mg/kg every 4 to 6 hours as needed (maximum 5 doses in 24 hours).
* **Ibuprofen (infants ≥ 6 months old):** 5 to 10 mg/kg every 6 to 8 hours as needed with milk or food.

## 3. Infant & Child Warning Signs (When to Call Immediately)
Instruct caregivers to seek urgent pediatric evaluation or call 911 for:
* **Fever:** Any fever in infants under 2 months of age (temperature ≥ 100.4°F / 38.0°C rectally) is an immediate medical emergency.
* **Respiratory Distress:** Rapid breathing, chest flaring/retractions (skin pulling in between ribs or below breastbone), grunting, or blue discoloration around lips.
* **Dehydration:** Fewer than 3 wet diapers in 24 hours, lack of tears when crying, sunken soft spot (fontanelle), or extreme lethargy/inability to wake.

## 4. Primary Pediatrician Follow-Up Window
* **Standard Pediatric Discharge:** Confirmed outpatient follow-up appointment with primary pediatrician within **48 to 72 hours** of discharge.
* **Neonates / High-Risk Infants:** Appointment within **24 to 48 hours** with weight check.
"""
    }
]


def generate():
    catalog = []
    for doc in DOCUMENTS:
        file_path = DOCS_DIR / doc["file_name"]
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(doc["content"].strip() + "\n")
        
        catalog.append({
            "id": doc["id"],
            "title": doc["title"],
            "category": doc["category"],
            "citation_key": doc["citation_key"],
            "file_name": doc["file_name"],
            "file_path": str(file_path.as_posix()),
            "summary": doc["summary"],
            "keywords": doc["keywords"],
        })

    catalog_path = DOCS_DIR / "catalog.json"
    with open(catalog_path, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)

    print(f"Generated {len(DOCUMENTS)} hospital documents in {DOCS_DIR.resolve()}")
    print(f"Catalog generated at {catalog_path.resolve()}")


if __name__ == "__main__":
    generate()
