## CarePath AI — an enterprise healthcare operations copilot 

Who is the user? - hospital patient care teams
What task consumes their time? - assembling patient care discharge packets
What systems do they already use? Manual searching of pdfs and internal documentation
Which mistakes would be dangerous? Not looking at medication conflicts, giving wrong advice for lifestyle
What must always require human approval? The final packet must be approved before use
What does success look like? A finished discharge packet for the patient
What is expressly out of scope? Giving medical advice or using open source intelligence thats not in the RAG process
Initial targets:
Reduce preparation time from 25 minutes to under 2 minutes.
At least 90% retrieval recall on the evaluation set.
Every policy claim must include a citation.
Zero silent tool failures.
95th-percentile latency below 15 seconds locally.
Average model cost below $0.02 per completed workflow.
No final plan without human approval.

Value proposition:
Challenge: explain in two minutes why this is valuable to a hospital administrator without mentioning “agents,” “vectors,” or “LLMs.”

Hospital administrators juggle various roles that cause bottlenecks in their ability to provide efficient customer service thus slowing down their ability to expedite the releasing of patients. This inevitably causes hospital rooms to remain full of already seen patients waiting to be released. The end result is a lack of available beds for incoming patients and an overwhelmed exhausted staff who can't keep up with the influx of patients.

## Project details 

we will be working with synthetic FHIR-shaped resources (simulated, non-real healthcare records structured like HL7 Fast Healthcare Interoperability Resources (FHIR) for development, testing, and prototyping without exposing real patient data) to train and test our agentic flow.

the FHIR data will consist of these objects:

-Patient
-Condition
-MedicationRequest
-AllergyIntolerance
-Observation
-Appointment

